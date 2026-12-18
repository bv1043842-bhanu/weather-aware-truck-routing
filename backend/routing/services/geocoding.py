from dataclasses import dataclass

from .exceptions import ExternalServiceError, InputValidationError
from .http import get_json

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


@dataclass(frozen=True)
class Location:
    name: str
    latitude: float
    longitude: float
    country: str | None
    admin1: str | None


class GeocodingService:
    def __init__(self):
        self.request_count = 0

    def search(self, query: str, *, count: int = 5) -> list[Location]:
        if not isinstance(query, str) or not query.strip():
            raise InputValidationError("A non-empty location query is required.")
        if not isinstance(count, int) or not 1 <= count <= 100:
            raise InputValidationError("Count must be an integer between 1 and 100.")

        self.request_count += 1
        payload = get_json(
            GEOCODING_URL,
            params={"name": query.strip(), "count": count, "language": "en", "format": "json"},
            provider="Open-Meteo geocoding",
        )
        if not isinstance(payload, dict):
            raise ExternalServiceError("Open-Meteo geocoding returned an unexpected response.")
        results = payload.get("results", [])
        if not isinstance(results, list):
            raise ExternalServiceError("Open-Meteo geocoding returned malformed results.")

        try:
            return [
                Location(
                    name=result["name"],
                    latitude=float(result["latitude"]),
                    longitude=float(result["longitude"]),
                    country=result.get("country"),
                    admin1=result.get("admin1"),
                )
                for result in results
            ]
        except (KeyError, TypeError, ValueError) as error:
            raise ExternalServiceError("Open-Meteo geocoding returned malformed location data.") from error
