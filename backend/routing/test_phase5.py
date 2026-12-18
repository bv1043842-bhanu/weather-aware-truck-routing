from datetime import datetime, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from routing.services.corridor import CorridorForecastService, generate_sampling_points
from routing.services.exceptions import InputValidationError
from routing.services.geometry import haversine_meters
from routing.services.weather import HourlyForecast, HourlyWeather


def corridor_routes(*geometries):
    return [{"geometry": {"type": "LineString", "coordinates": geometry}} for geometry in geometries]


class FakeWeatherService:
    def __init__(self, *, missing_hour=None, wind=10):
        self.request_count = 0
        self.missing_hour = missing_hour
        self.wind = wind

    @staticmethod
    def forecast_key(latitude, longitude, forecast_days):
        return round(latitude, 5), round(longitude, 5), forecast_days

    def hourly_forecasts(self, locations, *, forecast_days):
        self.request_count += 1
        return {
            self.forecast_key(latitude, longitude, forecast_days): HourlyForecast([], {})
            for latitude, longitude in locations
        }

    def weather_at_arrival(self, forecast, arrival_time):
        if self.missing_hour is not None and arrival_time.hour == self.missing_hour:
            return None
        return HourlyWeather(
            time=arrival_time.strftime("%Y-%m-%dT%H:%M"),
            wind_mph=self.wind,
            rain_inches_per_hour=0.0,
            snowfall_inches_per_hour=0.0,
        )


class CorridorSamplingTests(SimpleTestCase):
    def test_sampling_includes_lateral_offsets_deduplicates_and_is_bounded(self):
        geometry = [[0, 0], [4, 0]]
        points = generate_sampling_points([geometry, geometry])

        self.assertGreater(len(points), 3)
        self.assertLessEqual(len(points), 48)
        self.assertTrue(any(abs(point.coordinate[1]) > 0.1 for point in points))
        for index, point in enumerate(points):
            self.assertTrue(
                all(haversine_meters(point.coordinate, other.coordinate) >= 20_000 for other in points[:index])
            )

    def test_invalid_geometry_is_rejected(self):
        service = CorridorForecastService(now_function=lambda: datetime(2030, 1, 1, tzinfo=timezone.utc))
        with self.assertRaises(InputValidationError):
            service.forecast(
                routes=[{"geometry": {"type": "Point", "coordinates": [0, 0]}}],
                departure_time="2030-01-01T01:00:00+00:00",
                load_weight_lbs=35_000,
            )


class CorridorForecastTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.routes = corridor_routes([[0, 0], [2, 0]])

    def test_returns_49_utc_frames_with_one_batched_forecast_request(self):
        weather = FakeWeatherService()
        service = CorridorForecastService(weather_service=weather, now_function=lambda: self.now)

        result = service.forecast(
            routes=self.routes,
            departure_time="2030-01-01T10:30:00+05:30",
            load_weight_lbs=35_000,
        )

        self.assertEqual(result["departure_time"], "2030-01-01T05:00:00Z")
        self.assertEqual(len(result["frames"]), 49)
        self.assertEqual(result["frames"][0]["hour_offset"], 0)
        self.assertEqual(result["frames"][-1]["hour_offset"], 48)
        self.assertEqual(result["frames"][-1]["time"], "2030-01-03T05:00:00Z")
        self.assertEqual(weather.request_count, 1)
        self.assertEqual(result["external_request_count"], 1)

    def test_missing_forecast_values_are_explicit_not_zero(self):
        weather = FakeWeatherService(missing_hour=6)
        service = CorridorForecastService(weather_service=weather, now_function=lambda: self.now)

        result = service.forecast(
            routes=self.routes,
            departure_time="2030-01-01T05:00:00+00:00",
            load_weight_lbs=35_000,
        )
        missing = result["frames"][1]

        self.assertEqual(missing["available_point_count"], 0)
        self.assertFalse(missing["points"][0]["available"])
        self.assertIsNone(missing["points"][0]["wind_mph"])
        self.assertIsNone(missing["points"][0]["risk_level"])

    def test_reuses_load_aware_risk_classification(self):
        weather = FakeWeatherService(wind=50)
        service = CorridorForecastService(weather_service=weather, now_function=lambda: self.now)

        result = service.forecast(
            routes=self.routes,
            departure_time="2030-01-01T05:00:00+00:00",
            load_weight_lbs=35_000,
        )

        self.assertEqual(result["frames"][0]["points"][0]["risk_level"], "NO_TRAVEL")
        self.assertEqual(result["frames"][0]["points"][0]["risk_score"], 4)

    def test_horizon_returns_explicit_unavailable_frames_without_request(self):
        weather = FakeWeatherService()
        service = CorridorForecastService(weather_service=weather, now_function=lambda: self.now)

        result = service.forecast(
            routes=self.routes,
            departure_time="2030-01-20T05:00:00+00:00",
            load_weight_lbs=35_000,
        )

        self.assertEqual(len(result["frames"]), 49)
        self.assertEqual(result["frames"][0]["available_point_count"], 0)
        self.assertEqual(weather.request_count, 0)


class CorridorForecastApiTests(TestCase):
    @patch("routing.views.CorridorForecastService")
    def test_api_returns_forecast_payload(self, mocked_service):
        mocked_service.return_value.forecast.return_value = {
            "sampling_points": [],
            "frames": [{"hour_offset": 0, "points": []}],
        }

        response = self.client.post(
            "/api/routes/corridor-forecast/",
            {"routes": [], "departure_time": "2030-01-01T01:00:00+00:00", "load_weight_lbs": 35_000},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("frames", response.json())

    def test_api_rejects_non_object_payload(self):
        response = self.client.post("/api/routes/corridor-forecast/", ["invalid"], content_type="application/json")

        self.assertEqual(response.status_code, 400)
