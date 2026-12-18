import json
from datetime import datetime, timedelta, timezone
from time import perf_counter

from django.core.management.base import BaseCommand, CommandError

from routing.services.analysis import RouteAnalysisService
from routing.services.exceptions import ServiceError


class Command(BaseCommand):
    help = "Run the bounded Phase 2 Chicago-to-New-York routing integration check."

    def handle(self, *args, **options):
        now = datetime.now(timezone.utc)
        departure = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        started = perf_counter()
        try:
            result = RouteAnalysisService().analyze(
                origin="Chicago, Illinois, USA",
                destination="New York, New York, USA",
                departure_time=departure.isoformat(),
                load_weight_lbs=35_000,
                interval_miles=25,
            )
        except ServiceError as error:
            raise CommandError(str(error)) from error
        elapsed_seconds = perf_counter() - started

        route_summaries = []
        for route in result["routes"]:
            sample = next(
                (checkpoint for checkpoint in route["checkpoints"] if checkpoint["availability_status"] == "available"),
                route["checkpoints"][0],
            )
            route_summaries.append(
                {
                    "id": route["id"],
                    "distance_meters": route["distance_meters"],
                    "duration_seconds": route["duration_seconds"],
                    "checkpoint_count": len(route["checkpoints"]),
                    "sample_eta": sample["eta"],
                    "sample_weather": sample["weather"],
                    "sample_weather_status": sample["availability_status"],
                    "risk_breakdown": {
                        "low_miles": route["low_miles"],
                        "moderate_miles": route["moderate_miles"],
                        "high_miles": route["high_miles"],
                        "severe_miles": route["severe_miles"],
                        "no_travel_miles": route["no_travel_miles"],
                        "unknown_miles": route["unknown_miles"],
                        "distance_weighted_average_risk": route["distance_weighted_average_risk"],
                        "maximum_risk": route["maximum_risk"],
                        "weather_coverage_percentage": route["weather_coverage_percentage"],
                        "recommendation_eligibility": route["recommendation_eligibility"],
                    },
                }
            )
        self.stdout.write(
            json.dumps(
                {
                    "departure_time": result["departure_time"],
                    "distinct_route_count": len(result["routes"]),
                    "routes": route_summaries,
                    "external_request_count": result["external_request_count"],
                    "response_time_seconds": round(elapsed_seconds, 3),
                    "recommendation": result["recommendation"],
                    "warnings": result["warnings"],
                },
                indent=2,
            )
        )
