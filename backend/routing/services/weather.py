from dataclasses import dataclass
from datetime import datetime, timezone
import logging

from .exceptions import ExternalServiceError, InputValidationError
from .http import get_json
from .validation import validate_coordinates

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MAX_FORECAST_BATCH_SIZE = 50
FORECAST_RETRIES = 2
FORECAST_RETRY_BACKOFF_SECONDS = 0.25
ACCEPTED_HOURLY_UNITS = {
    "wind_speed_10m": {"mph", "mp/h"},
    "rain": {"inch"},
    "snowfall": {"inch"},
}
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HourlyWeather:
    time: str
    wind_mph: float
    rain_inches_per_hour: float
    snowfall_inches_per_hour: float


@dataclass(frozen=True)
class HourlyForecast:
    records: list[HourlyWeather]
    provider_units: dict[str, str]


@dataclass(frozen=True)
class ForecastFetchResult:
    forecasts: dict[tuple[float, float, int], HourlyForecast]
    failures: dict[tuple[float, float, int], ExternalServiceError]


class WeatherForecastService:
    def __init__(self):
        self._forecast_cache: dict[tuple[float, float, int], HourlyForecast] = {}
        self.request_count = 0

    def hourly_forecast(
        self, latitude: float, longitude: float, *, forecast_days: int = 2
    ) -> HourlyForecast:
        key = self.forecast_key(latitude, longitude, forecast_days)
        return self.hourly_forecasts([(latitude, longitude)], forecast_days=forecast_days)[key]

    def hourly_forecasts(
        self, locations: list[tuple[float, float]], *, forecast_days: int = 2
    ) -> dict[tuple[float, float, int], HourlyForecast]:
        result = self.hourly_forecasts_partial(locations, forecast_days=forecast_days)
        if result.failures:
            raise next(iter(result.failures.values()))
        return result.forecasts

    def hourly_forecasts_partial(
        self, locations: list[tuple[float, float]], *, forecast_days: int = 2
    ) -> ForecastFetchResult:
        if not locations:
            return ForecastFetchResult({}, {})
        if isinstance(forecast_days, bool) or not isinstance(forecast_days, int) or not 1 <= forecast_days <= 16:
            raise InputValidationError("Forecast days must be an integer between 1 and 16.")

        keys: list[tuple[float, float]] = []
        for latitude, longitude in locations:
            key = self.forecast_key(latitude, longitude, forecast_days)
            if key not in keys:
                keys.append(key)
        missing = [key for key in keys if key not in self._forecast_cache]
        failures: dict[tuple[float, float, int], ExternalServiceError] = {}
        for start in range(0, len(missing), MAX_FORECAST_BATCH_SIZE):
            batch = missing[start : start + MAX_FORECAST_BATCH_SIZE]
            self.request_count += 1
            try:
                payload = get_json(
                    FORECAST_URL,
                    params={
                        "latitude": ",".join(str(latitude) for latitude, _, _ in batch),
                        "longitude": ",".join(str(longitude) for _, longitude, _ in batch),
                        "hourly": "wind_speed_10m,rain,snowfall",
                        "wind_speed_unit": "mph",
                        "precipitation_unit": "inch",
                        "forecast_days": forecast_days,
                        "timezone": "UTC",
                    },
                    provider="Open-Meteo forecast",
                    retries=FORECAST_RETRIES,
                    backoff_seconds=FORECAST_RETRY_BACKOFF_SECONDS,
                )
            except ExternalServiceError as error:
                logger.warning(
                    "Open-Meteo forecast batch unavailable (locations=%s, status=%s)",
                    len(batch),
                    error.status_code,
                )
                failures.update({key: error for key in batch})
                continue
            responses = payload if isinstance(payload, list) else [payload]
            if len(responses) != len(batch):
                error = ExternalServiceError("Open-Meteo returned an incomplete batched forecast response.")
                logger.warning("Open-Meteo returned %s forecasts for %s locations", len(responses), len(batch))
                failures.update({key: error for key in batch})
                continue
            for key, response in zip(batch, responses, strict=True):
                if not isinstance(response, dict):
                    failures[key] = ExternalServiceError("Open-Meteo returned malformed batched forecast data.")
                    continue
                try:
                    self._forecast_cache[key] = self._parse_hourly_forecast(response)
                except ExternalServiceError as error:
                    failures[key] = error
        return ForecastFetchResult(
            forecasts={key: self._forecast_cache[key] for key in keys if key in self._forecast_cache},
            failures=failures,
        )

    @staticmethod
    def forecast_key(latitude: float, longitude: float, forecast_days: int) -> tuple[float, float, int]:
        latitude, longitude = validate_coordinates(latitude, longitude)
        return round(latitude, 5), round(longitude, 5), forecast_days

    @staticmethod
    def _parse_hourly_forecast(payload: dict) -> HourlyForecast:
        units = payload.get("hourly_units")
        hourly = payload.get("hourly")
        if not isinstance(units, dict) or not isinstance(hourly, dict):
            raise ExternalServiceError("Open-Meteo forecast returned malformed hourly data.")
        provider_units = {key: units.get(key) for key in ACCEPTED_HOURLY_UNITS}
        if any(
            provider_units[key] not in accepted_units
            for key, accepted_units in ACCEPTED_HOURLY_UNITS.items()
        ):
            raise ExternalServiceError("Open-Meteo returned unexpected hourly weather units.")

        try:
            values = zip(
                hourly["time"],
                hourly["wind_speed_10m"],
                hourly["rain"],
                hourly["snowfall"],
                strict=True,
            )
            # Open-Meteo rain/snowfall values are totals for each preceding hour,
            # so their inch values represent inches per hourly interval.
            return HourlyForecast(
                records=[
                    HourlyWeather(
                        time=time,
                        wind_mph=float(wind_mph),
                        rain_inches_per_hour=float(rain_inches),
                        snowfall_inches_per_hour=float(snow_inches),
                    )
                    for time, wind_mph, rain_inches, snow_inches in values
                ],
                provider_units=provider_units,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ExternalServiceError("Open-Meteo returned malformed hourly values.") from error

    @staticmethod
    def weather_at_arrival(forecast: HourlyForecast, arrival_time: datetime) -> HourlyWeather | None:
        """Return the nearest available UTC hourly value to an ETA."""
        if arrival_time.tzinfo is None or arrival_time.utcoffset() is None:
            raise InputValidationError("Arrival time must include a timezone.")
        target = arrival_time.astimezone(timezone.utc)
        nearest: tuple[float, HourlyWeather] | None = None
        for record in forecast.records:
            try:
                timestamp = datetime.fromisoformat(record.time).replace(tzinfo=timezone.utc)
            except ValueError as error:
                raise ExternalServiceError("Open-Meteo returned an invalid hourly timestamp.") from error
            difference = abs((timestamp - target).total_seconds())
            if nearest is None or difference < nearest[0]:
                nearest = (difference, record)
        if nearest is None or nearest[0] > 3_600:
            return None
        return nearest[1]
