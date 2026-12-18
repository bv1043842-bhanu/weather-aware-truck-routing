from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil, cos, radians

from .exceptions import ExternalServiceError, InputValidationError
from .geometry import coordinate_at_distance, cumulative_distances_meters, haversine_meters
from .risk import WeatherRiskService
from .validation import validate_coordinates, validate_positive_number
from .weather import WeatherForecastService

FORECAST_HOURS = 48
MAX_CORRIDOR_ROUTES = 3
# The frontend submits compacted source geometry (at most 120 points). Keeping
# this cap low prevents expensive user-supplied corridor interpolation.
MAX_GEOMETRY_POINTS_PER_ROUTE = 500
MAX_SAMPLING_POINTS = 48
MAX_CENTERLINE_POINTS_PER_ROUTE = 12
SAMPLING_SPACING_METERS = 120_000
LATERAL_OFFSET_METERS = 25_000
DEDUPLICATION_DISTANCE_METERS = 20_000
MAX_FORECAST_DAYS = 16


@dataclass(frozen=True)
class SamplingPoint:
    id: str
    coordinate: list[float]


class CorridorForecastService:
    """Builds a bounded, load-aware 0–48 hour forecast along submitted routes."""

    def __init__(self, *, weather_service: WeatherForecastService | None = None, now_function=None):
        self.weather_service = weather_service or WeatherForecastService()
        self.now_function = now_function or (lambda: datetime.now(timezone.utc))

    def forecast(self, *, routes: object, departure_time: object, load_weight_lbs: object) -> dict:
        departure_utc = self._parse_departure(departure_time)
        load_weight = validate_positive_number(load_weight_lbs, field_name="Load weight lbs", maximum=200_000)
        geometries = self._validate_geometries(routes)
        points = generate_sampling_points(geometries)
        forecast_days = self._required_forecast_days(departure_utc)
        warnings: list[str] = [
            "Corridor weather is sampled and estimated at one selected time; route recommendations remain based on truck arrival times."
        ]
        if forecast_days is None:
            warnings.append("The selected 48-hour window is outside Open-Meteo's 16-day forecast horizon.")
            return self._unavailable_response(points, departure_utc, warnings)

        try:
            locations = [(point.coordinate[1], point.coordinate[0]) for point in points]
            partial_fetch = getattr(self.weather_service, "hourly_forecasts_partial", None)
            if callable(partial_fetch):
                fetch_result = partial_fetch(locations, forecast_days=forecast_days)
                forecasts = fetch_result.forecasts
                failed_keys = fetch_result.failures
            else:
                forecasts = self.weather_service.hourly_forecasts(locations, forecast_days=forecast_days)
                failed_keys = {}
        except ExternalServiceError as error:
            warnings.append(f"Corridor weather is unavailable: {error}")
            return self._unavailable_response(points, departure_utc, warnings)

        if failed_keys:
            warnings.append(
                f"Weather is unavailable for {len(failed_keys)} corridor sample location(s) after provider retries."
            )

        risk_service = WeatherRiskService()
        frames = []
        for hour_offset in range(FORECAST_HOURS + 1):
            frame_time = departure_utc + timedelta(hours=hour_offset)
            values = []
            available_count = 0
            for point in points:
                key = self.weather_service.forecast_key(point.coordinate[1], point.coordinate[0], forecast_days)
                if key in failed_keys:
                    values.append(_unavailable_point_value(point.id))
                    continue
                forecast = forecasts.get(key)
                weather = self.weather_service.weather_at_arrival(forecast, frame_time) if forecast else None
                if weather is None:
                    values.append(_unavailable_point_value(point.id))
                    continue
                checkpoint = {
                    "availability_status": "available",
                    "weather": {
                        "wind_mph": weather.wind_mph,
                        "rain_inches_per_hour": weather.rain_inches_per_hour,
                        "snowfall_inches_per_hour": weather.snowfall_inches_per_hour,
                    },
                }
                risk_service.classify_checkpoint(checkpoint, load_weight)
                available_count += 1
                values.append(
                    {
                        "id": point.id,
                        "available": True,
                        "wind_mph": weather.wind_mph,
                        "rain_inches_per_hour": weather.rain_inches_per_hour,
                        "snowfall_inches_per_hour": weather.snowfall_inches_per_hour,
                        "risk_level": checkpoint["risk_level"],
                        "risk_score": checkpoint["risk_score"],
                    }
                )
            frames.append(
                {
                    "hour_offset": hour_offset,
                    "time": _isoformat(frame_time),
                    "available_point_count": available_count,
                    "points": values,
                }
            )
        return {
            "departure_time": _isoformat(departure_utc),
            "sampling_points": [{"id": point.id, "coordinate": point.coordinate} for point in points],
            "frames": frames,
            "warnings": warnings,
            "external_request_count": self.weather_service.request_count,
        }

    def _unavailable_response(self, points: list[SamplingPoint], departure_utc: datetime, warnings: list[str]) -> dict:
        return {
            "departure_time": _isoformat(departure_utc),
            "sampling_points": [{"id": point.id, "coordinate": point.coordinate} for point in points],
            "frames": [
                {
                    "hour_offset": hour_offset,
                    "time": _isoformat(departure_utc + timedelta(hours=hour_offset)),
                    "available_point_count": 0,
                    "points": [_unavailable_point_value(point.id) for point in points],
                }
                for hour_offset in range(FORECAST_HOURS + 1)
            ],
            "warnings": warnings,
            "external_request_count": self.weather_service.request_count,
        }

    def _parse_departure(self, value: object) -> datetime:
        if not isinstance(value, str):
            raise InputValidationError("Departure time must be an ISO 8601 datetime with timezone.")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise InputValidationError("Departure time must be an ISO 8601 datetime with timezone.") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise InputValidationError("Departure time must include a timezone offset.")
        departure_utc = parsed.astimezone(timezone.utc)
        if departure_utc <= self._current_time():
            raise InputValidationError("Departure time must be in the future.")
        return departure_utc

    def _required_forecast_days(self, departure_utc: datetime) -> int | None:
        latest = departure_utc + timedelta(hours=FORECAST_HOURS)
        days = (latest.date() - self._current_time().date()).days + 1
        return days if 1 <= days <= MAX_FORECAST_DAYS else None

    def _current_time(self) -> datetime:
        current = self.now_function()
        if current.tzinfo is None or current.utcoffset() is None:
            raise RuntimeError("now_function must return a timezone-aware datetime.")
        return current.astimezone(timezone.utc)

    @staticmethod
    def _validate_geometries(routes: object) -> list[list[list[float]]]:
        if not isinstance(routes, list) or not 1 <= len(routes) <= MAX_CORRIDOR_ROUTES:
            raise InputValidationError(f"Routes must contain between 1 and {MAX_CORRIDOR_ROUTES} route geometries.")
        geometries: list[list[list[float]]] = []
        for route in routes:
            geometry = route.get("geometry") if isinstance(route, dict) else None
            coordinates = geometry.get("coordinates") if isinstance(geometry, dict) and geometry.get("type") == "LineString" else None
            if not isinstance(coordinates, list) or not 2 <= len(coordinates) <= MAX_GEOMETRY_POINTS_PER_ROUTE:
                raise InputValidationError("Each route must provide a bounded LineString geometry.")
            normalized = []
            for coordinate in coordinates:
                if not isinstance(coordinate, list) or len(coordinate) < 2:
                    raise InputValidationError("Route geometry coordinates must contain longitude and latitude.")
                latitude, longitude = validate_coordinates(coordinate[1], coordinate[0])
                normalized.append([longitude, latitude])
            geometries.append(normalized)
        return geometries


def generate_sampling_points(geometries: list[list[list[float]]]) -> list[SamplingPoint]:
    """Sample centerlines plus 25-km lateral offsets, deduplicated across alternatives."""
    candidates: list[list[float]] = []
    for coordinates in geometries:
        cumulative = cumulative_distances_meters(coordinates)
        total_distance = cumulative[-1]
        if total_distance <= 0:
            continue
        sample_count = min(
            MAX_CENTERLINE_POINTS_PER_ROUTE,
            max(3, ceil(total_distance / SAMPLING_SPACING_METERS) + 1),
        )
        for index in range(sample_count):
            target_distance = total_distance * index / (sample_count - 1)
            coordinate, segment_index, _ = coordinate_at_distance(coordinates, cumulative, target_distance)
            candidates.append(coordinate)
            for direction in (-1, 1):
                offset = _lateral_offset(coordinates, segment_index, coordinate, direction)
                if offset:
                    candidates.append(offset)

    points: list[SamplingPoint] = []
    for candidate in candidates:
        if len(points) >= MAX_SAMPLING_POINTS:
            break
        if any(haversine_meters(candidate, point.coordinate) < DEDUPLICATION_DISTANCE_METERS for point in points):
            continue
        points.append(SamplingPoint(id=f"sample-{len(points) + 1}", coordinate=candidate))
    if not points:
        raise InputValidationError("Route geometry has no measurable corridor.")
    return points


def _lateral_offset(coordinates: list[list[float]], segment_index: int, coordinate: list[float], direction: int) -> list[float] | None:
    start = coordinates[max(0, min(segment_index, len(coordinates) - 2))]
    end = coordinates[max(1, min(segment_index + 1, len(coordinates) - 1))]
    meters_per_longitude_degree = 111_320 * cos(radians(coordinate[1]))
    east_west = (end[0] - start[0]) * meters_per_longitude_degree
    north_south = (end[1] - start[1]) * 110_574
    length = (east_west**2 + north_south**2) ** 0.5
    if length == 0 or meters_per_longitude_degree == 0:
        return None
    normal_east, normal_north = -north_south / length, east_west / length
    latitude = coordinate[1] + direction * normal_north * LATERAL_OFFSET_METERS / 110_574
    longitude = coordinate[0] + direction * normal_east * LATERAL_OFFSET_METERS / meters_per_longitude_degree
    if not -90 < latitude < 90 or not -180 < longitude < 180:
        return None
    return [longitude, latitude]


def _unavailable_point_value(point_id: str) -> dict:
    return {
        "id": point_id,
        "available": False,
        "wind_mph": None,
        "rain_inches_per_hour": None,
        "snowfall_inches_per_hour": None,
        "risk_level": None,
        "risk_score": None,
    }


def _isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
