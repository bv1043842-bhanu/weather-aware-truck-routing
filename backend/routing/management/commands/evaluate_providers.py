import json

from django.core.management.base import BaseCommand, CommandError

from routing.services.exceptions import ServiceError
from routing.services.routing import RoutingService
from routing.services.weather import WeatherForecastService

CHICAGO = (41.8781, -87.6298)
NEW_YORK = (40.7128, -74.0060)


class Command(BaseCommand):
    help = "Run live OSRM and Open-Meteo feasibility checks for Phase 1."

    def handle(self, *args, **options):
        try:
            routes = RoutingService().routes(*CHICAGO, *NEW_YORK, alternatives=True)
            forecast = WeatherForecastService().hourly_forecast(*CHICAGO, forecast_days=1)
        except ServiceError as error:
            raise CommandError(str(error)) from error

        self.stdout.write(
            json.dumps(
                {
                    "route_count": len(routes),
                    "routes": [
                        {
                            "distance_meters": route.distance_meters,
                            "duration_seconds": route.duration_seconds,
                            "geometry_points": len(route.geometry),
                        }
                        for route in routes
                    ],
                    "hourly_weather_records": len(forecast.records),
                    "provider_hourly_units": forecast.provider_units,
                    "normalized_weather_units": {
                        "wind_mph": "mph",
                        "rain_inches_per_hour": "inches/hour",
                        "snowfall_inches_per_hour": "inches/hour",
                    },
                    "weather_sample": (
                        {
                            "time": forecast.records[0].time,
                            "wind_mph": forecast.records[0].wind_mph,
                            "rain_inches_per_hour": forecast.records[0].rain_inches_per_hour,
                            "snowfall_inches_per_hour": forecast.records[0].snowfall_inches_per_hour,
                        }
                        if forecast.records
                        else None
                    ),
                },
                indent=2,
            )
        )
