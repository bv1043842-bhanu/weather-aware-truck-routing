from datetime import datetime, timedelta, timezone

from .checkpoints import generate_checkpoints
from .exceptions import ExternalServiceError, InputValidationError
from .geocoding import GeocodingService, Location
from .routing import RouteGeneration, RoutingService
from .risk import (
    RISK_BOUNDARY_CONVENTION,
    SEGMENT_RISK_ASSUMPTION,
    RouteRecommendationService,
    RouteRiskService,
)
from .validation import validate_positive_number
from .weather import WeatherForecastService

MAX_FORECAST_DAYS = 16


class RouteAnalysisService:
    """Coordinates geocoding, routing, checkpoint ETAs, and forecast matching."""

    def __init__(
        self,
        *,
        geocoding_service: GeocodingService | None = None,
        routing_service: RoutingService | None = None,
        weather_service: WeatherForecastService | None = None,
        now_function=None,
    ):
        self.geocoding_service = geocoding_service or GeocodingService()
        self.routing_service = routing_service or RoutingService()
        self.weather_service = weather_service or WeatherForecastService()
        self.now_function = now_function or (lambda: datetime.now(timezone.utc))

    def analyze(
        self,
        *,
        origin: object,
        destination: object,
        departure_time: object,
        load_weight_lbs: object,
        interval_miles: object,
    ) -> dict:
        origin_query = self._validate_location_text(origin, "Origin")
        destination_query = self._validate_location_text(destination, "Destination")
        departure_utc = self._parse_future_departure(departure_time)
        load_weight = validate_positive_number(load_weight_lbs, field_name="Load weight lbs", maximum=200_000)
        if isinstance(interval_miles, bool):
            raise InputValidationError("Interval miles must be one of: 10, 25, 50.")
        try:
            interval_miles = int(interval_miles)
        except (TypeError, ValueError) as error:
            raise InputValidationError("Interval miles must be one of: 10, 25, 50.") from error

        origin_location = self._resolve(origin_query, "origin")
        destination_location = self._resolve(destination_query, "destination")
        generation = self.routing_service.generate_alternatives(
            origin_location.latitude,
            origin_location.longitude,
            destination_location.latitude,
            destination_location.longitude,
        )
        routes = self._build_routes(generation, departure_utc, interval_miles)
        warnings = list(generation.warnings)
        warnings.append("Load weight affects weather risk. Commercial truck road restrictions are not enforced.")

        self._add_weather(routes, departure_utc, warnings)
        RouteRiskService().classify_routes(routes, load_weight)
        recommendation = RouteRecommendationService().recommend(routes)
        warnings.extend(recommendation["warnings"])
        return {
            "origin": self._location_payload(origin_location),
            "destination": self._location_payload(destination_location),
            "departure_time": self._isoformat(departure_utc),
            "load_weight_lbs": load_weight,
            "interval_miles": interval_miles,
            "routes": routes,
            "warnings": warnings,
            "risk_assumptions": [RISK_BOUNDARY_CONVENTION, SEGMENT_RISK_ASSUMPTION],
            "recommendation": recommendation,
            "external_request_count": sum(
                getattr(service, "request_count", 0)
                for service in (self.geocoding_service, self.routing_service, self.weather_service)
            ),
        }

    def _build_routes(self, generation: RouteGeneration, departure_utc: datetime, interval_miles: int) -> list[dict]:
        analyzed_routes: list[dict] = []
        for index, route in enumerate(generation.routes, start=1):
            plan = generate_checkpoints(route, interval_miles)
            arrival = departure_utc + timedelta(seconds=route.duration_seconds)
            analyzed_routes.append(
                {
                    "id": f"route-{index}",
                    "geometry": {"type": "LineString", "coordinates": route.geometry},
                    "distance_meters": route.distance_meters,
                    "distance_miles": route.distance_meters / 1_609.344,
                    "duration_seconds": route.duration_seconds,
                    "departure_time": self._isoformat(departure_utc),
                    "arrival_time": self._isoformat(arrival),
                    "warnings": plan.warnings.copy(),
                    "checkpoints": [
                        {
                            "coordinate": checkpoint.coordinate,
                            "cumulative_distance_meters": checkpoint.cumulative_distance_meters,
                            "segment_distance_meters": checkpoint.segment_distance_meters,
                            "eta": self._isoformat(
                                departure_utc + timedelta(seconds=checkpoint.elapsed_duration_seconds)
                            ),
                            "availability_status": "pending",
                            "weather": None,
                            "warnings": [],
                        }
                        for checkpoint in plan.checkpoints
                    ],
                }
            )
        return analyzed_routes

    def _add_weather(self, routes: list[dict], departure_utc: datetime, warnings: list[str]) -> None:
        checkpoints = [checkpoint for route in routes for checkpoint in route["checkpoints"]]
        if not checkpoints:
            return
        latest_eta = max(self._parse_utc(checkpoint["eta"]) for checkpoint in checkpoints)
        now_utc = self._current_time()
        forecast_days = (latest_eta.date() - now_utc.date()).days + 1
        if forecast_days < 1 or forecast_days > MAX_FORECAST_DAYS:
            reason = "outside Open-Meteo's 16-day forecast horizon"
            self._mark_weather_unavailable(checkpoints, reason)
            warnings.append(f"Weather is unavailable because the route arrival is {reason}.")
            return

        locations = [(checkpoint["coordinate"][1], checkpoint["coordinate"][0]) for checkpoint in checkpoints]
        try:
            partial_fetch = getattr(self.weather_service, "hourly_forecasts_partial", None)
            if callable(partial_fetch):
                fetch_result = partial_fetch(locations, forecast_days=forecast_days)
                forecasts = fetch_result.forecasts
                failed_keys = fetch_result.failures
            else:
                forecasts = self.weather_service.hourly_forecasts(locations, forecast_days=forecast_days)
                failed_keys = {}
        except ExternalServiceError as error:
            self._mark_weather_unavailable(checkpoints, "weather provider unavailable")
            warnings.append(f"Weather is unavailable: {error}")
            return

        if failed_keys:
            warnings.append(
                f"Weather is unavailable for {len(failed_keys)} checkpoint forecast location(s) after provider retries."
            )

        for checkpoint in checkpoints:
            latitude, longitude = checkpoint["coordinate"][1], checkpoint["coordinate"][0]
            key = self.weather_service.forecast_key(latitude, longitude, forecast_days)
            if key in failed_keys:
                self._mark_weather_unavailable([checkpoint], "weather provider unavailable after retries")
                continue
            forecast = forecasts.get(key)
            if forecast is None:
                self._mark_weather_unavailable([checkpoint], "forecast location missing")
                continue
            try:
                weather = self.weather_service.weather_at_arrival(forecast, self._parse_utc(checkpoint["eta"]))
            except ExternalServiceError:
                self._mark_weather_unavailable([checkpoint], "malformed forecast hour")
                continue
            if weather is None:
                self._mark_weather_unavailable([checkpoint], "forecast hour unavailable")
                continue
            checkpoint["availability_status"] = "available"
            checkpoint["weather"] = {
                "forecast_time": weather.time,
                "wind_mph": weather.wind_mph,
                "rain_inches_per_hour": weather.rain_inches_per_hour,
                "snowfall_inches_per_hour": weather.snowfall_inches_per_hour,
            }

    @staticmethod
    def _mark_weather_unavailable(checkpoints: list[dict], reason: str) -> None:
        for checkpoint in checkpoints:
            checkpoint["availability_status"] = "unavailable"
            checkpoint["weather"] = None
            checkpoint["warnings"].append(f"Weather unavailable: {reason}.")

    def _parse_future_departure(self, value: object) -> datetime:
        if not isinstance(value, str):
            raise InputValidationError("Departure time must be an ISO 8601 datetime with timezone.")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise InputValidationError("Departure time must be an ISO 8601 datetime with timezone.") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise InputValidationError("Departure time must include a timezone offset.")
        parsed_utc = parsed.astimezone(timezone.utc)
        if parsed_utc <= self._current_time():
            raise InputValidationError("Departure time must be in the future.")
        return parsed_utc

    def _current_time(self) -> datetime:
        current = self.now_function()
        if current.tzinfo is None or current.utcoffset() is None:
            raise RuntimeError("now_function must return a timezone-aware datetime.")
        return current.astimezone(timezone.utc)

    def _resolve(self, query: str, label: str) -> Location:
        locations = self.geocoding_service.search(query, count=1)
        if not locations:
            raise InputValidationError(f"The {label} location could not be found.")
        return locations[0]

    @staticmethod
    def _validate_location_text(value: object, label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise InputValidationError(f"{label} is required.")
        if len(value.strip()) > 200:
            raise InputValidationError(f"{label} is too long.")
        return value.strip()

    @staticmethod
    def _location_payload(location: Location) -> dict:
        return {
            "name": location.name,
            "coordinate": [location.longitude, location.latitude],
            "country": location.country,
            "admin1": location.admin1,
        }

    @staticmethod
    def _isoformat(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _parse_utc(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
