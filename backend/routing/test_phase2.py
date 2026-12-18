from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from routing.services.analysis import RouteAnalysisService
from routing.services.checkpoints import generate_checkpoints
from routing.services.exceptions import ExternalServiceError, InputValidationError
from routing.services.geocoding import Location
from routing.services.routing import Route, RouteGeneration, RoutingService
from routing.services.weather import HourlyForecast, HourlyWeather, WeatherForecastService


def route_payload(distance, duration, coordinates):
    return {
        "code": "Ok",
        "routes": [
            {
                "distance": distance,
                "duration": duration,
                "geometry": {"coordinates": coordinates},
                "legs": [{"annotation": {"duration": [duration / (len(coordinates) - 1)] * (len(coordinates) - 1)}}],
            }
        ],
    }


class RouteGenerationTests(SimpleTestCase):
    @patch("routing.services.routing.get_json")
    def test_fallback_adds_distinct_routes_and_filters_near_duplicates(self, mocked_get_json):
        origin = [[0, 0], [1, 0], [2, 0]]
        near_duplicate = [[0, 0], [1, 0.001], [2, 0]]
        north = [[0, 0], [1, 0.2], [2, 0]]
        south = [[0, 0], [1, -0.25], [2, 0]]
        mocked_get_json.side_effect = [
            {"code": "Ok", "routes": [route_payload(222_000, 10_000, origin)["routes"][0], route_payload(222_100, 10_100, near_duplicate)["routes"][0]]},
            route_payload(230_000, 10_500, north),
            route_payload(235_000, 10_800, south),
        ]

        result = RoutingService().generate_alternatives(0, 0, 0, 2)

        self.assertEqual(len(result.routes), 3)
        self.assertEqual(mocked_get_json.call_count, 3)
        self.assertFalse(any("only" in warning for warning in result.warnings))

    @patch("routing.services.routing.get_json")
    def test_unreasonable_fallbacks_leave_available_routes_with_warning(self, mocked_get_json):
        base = [[0, 0], [1, 0], [2, 0]]
        detour = [[0, 0], [1, 1], [2, 0]]
        mocked_get_json.side_effect = [route_payload(222_000, 10_000, base)] + [
            route_payload(400_000, 20_000, detour)
        ] * 4

        result = RoutingService().generate_alternatives(0, 0, 0, 2)

        self.assertEqual(len(result.routes), 1)
        self.assertTrue(any("only 1" in warning for warning in result.warnings))
        self.assertEqual(mocked_get_json.call_count, 5)

    @patch("routing.services.routing.get_json")
    def test_backtracking_fallback_is_rejected(self, mocked_get_json):
        base = [[0, 0], [1, 0], [2, 0]]
        backtracking = [[0, 0], [1.8, 0], [0.5, 0], [2, 0]]
        mocked_get_json.side_effect = [route_payload(222_000, 10_000, base)] + [
            route_payload(230_000, 11_000, backtracking)
        ] * 4

        result = RoutingService().generate_alternatives(0, 0, 0, 2)

        self.assertEqual(len(result.routes), 1)


class CheckpointGenerationTests(SimpleTestCase):
    def setUp(self):
        self.route = Route(
            distance_meters=111_195,
            duration_seconds=7_200,
            geometry=[[0, 0], [1, 0]],
            segment_durations_seconds=[7_200],
        )

    def test_supported_intervals_follow_geometry_and_end_exactly_once(self):
        expected_counts = {10: 8, 25: 4, 50: 3}
        for interval, expected_count in expected_counts.items():
            with self.subTest(interval=interval):
                plan = generate_checkpoints(self.route, interval)
                self.assertEqual(len(plan.checkpoints), expected_count)
                self.assertEqual(plan.checkpoints[0].coordinate, [0, 0])
                self.assertEqual(plan.checkpoints[-1].coordinate, [1, 0])
                self.assertAlmostEqual(plan.checkpoints[-1].cumulative_distance_meters, 111_195)
                self.assertAlmostEqual(
                    sum(checkpoint.segment_distance_meters for checkpoint in plan.checkpoints), 111_195
                )
                self.assertEqual(plan.checkpoints[-1].elapsed_duration_seconds, 7_200)

    def test_short_trip_and_partial_final_segment(self):
        short_route = Route(1_000, 300, [[0, 0], [0.01, 0]], [300])
        short_plan = generate_checkpoints(short_route, 10)
        partial_plan = generate_checkpoints(self.route, 25)

        self.assertEqual(len(short_plan.checkpoints), 2)
        self.assertLess(partial_plan.checkpoints[-1].segment_distance_meters, 25 * 1_609.344)

    def test_invalid_interval_is_rejected(self):
        with self.assertRaises(InputValidationError):
            generate_checkpoints(self.route, 20)


class WeatherServiceBatchTests(SimpleTestCase):
    @patch("routing.services.weather.get_json")
    def test_batching_and_cache_prevent_repeated_requests(self, mocked_get_json):
        payload = {
            "hourly_units": {"wind_speed_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
            "hourly": {
                "time": ["2030-01-01T01:00"],
                "wind_speed_10m": [12],
                "rain": [0.1],
                "snowfall": [0],
            },
        }
        mocked_get_json.return_value = [payload, payload]
        weather_service = WeatherForecastService()
        locations = [(41.0, -87.0), (42.0, -86.0), (41.0, -87.0)]

        first = weather_service.hourly_forecasts(locations, forecast_days=2)
        second = weather_service.hourly_forecasts(locations, forecast_days=2)

        self.assertEqual(len(first), 2)
        self.assertEqual(first, second)
        self.assertEqual(weather_service.request_count, 1)
        self.assertEqual(mocked_get_json.call_count, 1)
        self.assertEqual(mocked_get_json.call_args.kwargs["params"]["latitude"], "41.0,42.0")

    def test_forecast_matching_uses_nearest_hour_and_missing_is_none(self):
        forecast = HourlyForecast(
            records=[HourlyWeather("2030-01-01T01:00", 10, 0.1, 0)],
            provider_units={"wind_speed_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
        )
        arrival = datetime(2030, 1, 1, 1, 30, tzinfo=timezone.utc)
        missing = datetime(2030, 1, 1, 4, tzinfo=timezone.utc)

        self.assertEqual(WeatherForecastService.weather_at_arrival(forecast, arrival).wind_mph, 10)
        self.assertIsNone(WeatherForecastService.weather_at_arrival(forecast, missing))

    @patch("routing.services.weather.get_json")
    def test_partial_batches_preserve_cached_successes_when_a_later_batch_fails(self, mocked_get_json):
        payload = {
            "hourly_units": {"wind_speed_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
            "hourly": {
                "time": ["2030-01-01T01:00"],
                "wind_speed_10m": [12],
                "rain": [0.1],
                "snowfall": [0],
            },
        }
        mocked_get_json.side_effect = [[payload] * 50, ExternalServiceError("Open-Meteo unavailable", status_code=429)]
        locations = [(40 + index / 1_000, -87) for index in range(51)]

        result = WeatherForecastService().hourly_forecasts_partial(locations, forecast_days=2)

        self.assertEqual(len(result.forecasts), 50)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(mocked_get_json.call_count, 2)


class FakeGeocodingService:
    request_count = 2

    def search(self, query, *, count):
        locations = {
            "Origin": Location("Origin", 0, 0, None, None),
            "Destination": Location("Destination", 0, 1, None, None),
        }
        return [locations[query]]


class FakeRoutingService:
    request_count = 1

    def generate_alternatives(self, *args):
        return RouteGeneration(
            routes=[Route(111_195, 7_200, [[0, 0], [1, 0]], [7_200])],
            warnings=[],
        )


class MissingWeatherService:
    request_count = 1

    @staticmethod
    def forecast_key(latitude, longitude, forecast_days):
        return round(latitude, 5), round(longitude, 5), forecast_days

    def hourly_forecasts(self, locations, *, forecast_days):
        return {}

    @staticmethod
    def weather_at_arrival(forecast, arrival):
        return None


class AnalysisTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 1, 20, tzinfo=timezone.utc)
        self.service = RouteAnalysisService(
            geocoding_service=FakeGeocodingService(),
            routing_service=FakeRoutingService(),
            weather_service=MissingWeatherService(),
            now_function=lambda: self.now,
        )

    def test_eta_uses_utc_and_crosses_midnight_exactly(self):
        result = self.service.analyze(
            origin="Origin",
            destination="Destination",
            departure_time="2030-01-01T23:30:00+00:00",
            load_weight_lbs=35_000,
            interval_miles=25,
        )

        route = result["routes"][0]
        self.assertEqual(route["arrival_time"], "2030-01-02T01:30:00Z")
        self.assertEqual(route["checkpoints"][-1]["eta"], route["arrival_time"])
        self.assertTrue(all(checkpoint["availability_status"] == "unavailable" for checkpoint in route["checkpoints"]))
        self.assertIsNone(route["checkpoints"][0]["weather"])

    def test_invalid_inputs_are_rejected_before_provider_calls(self):
        with self.assertRaises(InputValidationError):
            self.service.analyze(
                origin="Origin",
                destination="Destination",
                departure_time="2030-01-01T23:30:00",
                load_weight_lbs=35_000,
                interval_miles=25,
            )


class RouteAnalysisApiTests(TestCase):
    @patch("routing.views.RouteAnalysisService")
    def test_api_returns_analysis_structure(self, mocked_service):
        mocked_service.return_value.analyze.return_value = {
            "routes": [{"id": "route-1", "geometry": {"type": "LineString", "coordinates": []}, "checkpoints": []}],
            "warnings": [],
            "external_request_count": 1,
        }

        response = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": "Chicago",
                "destination": "New York",
                "departure_time": "2030-01-01T00:00:00+00:00",
                "load_weight_lbs": 35_000,
                "interval_miles": 25,
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["routes"][0]["id"], "route-1")
        self.assertIn("external_request_count", response.json())

    @patch("routing.views.RouteAnalysisService")
    def test_api_converts_provider_failure_to_bad_gateway(self, mocked_service):
        mocked_service.return_value.analyze.side_effect = ExternalServiceError("OSRM is unavailable.")

        response = self.client.post("/api/routes/analyze/", {}, content_type="application/json")

        self.assertEqual(response.status_code, 502)

    def test_api_rejects_non_object_payload(self):
        response = self.client.post("/api/routes/analyze/", ["not", "an", "object"], content_type="application/json")

        self.assertEqual(response.status_code, 400)
