import json
from datetime import datetime, timedelta, timezone
from time import perf_counter

from django.core.management.base import BaseCommand, CommandError

from routing.services.analysis import RouteAnalysisService
from routing.services.corridor import CorridorForecastService
from routing.services.exceptions import ServiceError

MAX_GEOMETRY_POINTS = 120


def compact_geometry(geometry: dict) -> dict:
    coordinates = geometry["coordinates"]
    if len(coordinates) <= MAX_GEOMETRY_POINTS:
        return geometry
    return {
        **geometry,
        "coordinates": [
            coordinates[round(index * (len(coordinates) - 1) / (MAX_GEOMETRY_POINTS - 1))]
            for index in range(MAX_GEOMETRY_POINTS)
        ],
    }


class Command(BaseCommand):
    help = "Run the bounded live Phase 5 Chicago-to-New-York corridor forecast check."

    def handle(self, *args, **options):
        now = datetime.now(timezone.utc)
        departure = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        try:
            analysis = RouteAnalysisService().analyze(
                origin="Chicago, Illinois, USA",
                destination="New York, New York, USA",
                departure_time=departure.isoformat(),
                load_weight_lbs=35_000,
                interval_miles=25,
            )
            routes = [{"id": route["id"], "geometry": compact_geometry(route["geometry"])} for route in analysis["routes"]]
            started = perf_counter()
            forecast = CorridorForecastService().forecast(
                routes=routes,
                departure_time=analysis["departure_time"],
                load_weight_lbs=analysis["load_weight_lbs"],
            )
            elapsed = perf_counter() - started
        except ServiceError as error:
            raise CommandError(str(error)) from error

        payload_size = len(json.dumps(forecast, separators=(",", ":")).encode("utf-8"))
        self.stdout.write(
            json.dumps(
                {
                    "sampling_points": len(forecast["sampling_points"]),
                    "forecast_frames": len(forecast["frames"]),
                    "first_frame_available_points": forecast["frames"][0]["available_point_count"],
                    "external_request_count": forecast["external_request_count"],
                    "response_time_seconds": round(elapsed, 3),
                    "payload_bytes": payload_size,
                    "warnings": forecast["warnings"],
                },
                indent=2,
            )
        )
