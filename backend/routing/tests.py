from unittest.mock import Mock, patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from requests.exceptions import HTTPError, Timeout

from routing.services.exceptions import ExternalServiceError, InputValidationError
from routing.services.geocoding import GeocodingService
from routing.services.http import get_json
from routing.services.routing import RoutingService
from routing.services.weather import WeatherForecastService


class HealthCheckTests(TestCase):
    def test_health_endpoint_returns_ok(self):
        response = self.client.get("/api/health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_health_endpoint_allows_vite_development_origin(self):
        response = self.client.get("/api/health/", HTTP_ORIGIN="http://localhost:5173")

        self.assertEqual(response["access-control-allow-origin"], "http://localhost:5173")


class HttpServiceTests(SimpleTestCase):
    @patch("routing.services.http.requests.get")
    def test_get_json_applies_configured_timeout(self, mocked_get):
        response = Mock()
        response.json.return_value = {"ok": True}
        mocked_get.return_value = response

        result = get_json("https://provider.example/data", params={"q": "test"}, provider="Provider")

        self.assertEqual(result, {"ok": True})
        mocked_get.assert_called_once_with(
            "https://provider.example/data",
            params={"q": "test"},
            timeout=settings.EXTERNAL_API_TIMEOUT_SECONDS,
        )
        response.raise_for_status.assert_called_once_with()

    @patch("routing.services.http.requests.get", side_effect=Timeout)
    def test_get_json_wraps_request_errors(self, mocked_get):
        with self.assertRaises(ExternalServiceError):
            get_json("https://provider.example/data", params={}, provider="Provider")

    @patch("routing.services.http.sleep")
    @patch("routing.services.http.requests.get")
    def test_get_json_retries_429_using_retry_after(self, mocked_get, mocked_sleep):
        throttled = Mock(status_code=429, headers={"Retry-After": "0"})
        success = Mock()
        success.json.return_value = {"ok": True}
        mocked_get.side_effect = [HTTPError(response=throttled), success]

        result = get_json(
            "https://provider.example/data",
            params={},
            provider="Provider",
            retries=1,
            backoff_seconds=0.01,
        )

        self.assertEqual(result, {"ok": True})
        self.assertEqual(mocked_get.call_count, 2)
        mocked_sleep.assert_called_once_with(0.01)


class GeocodingServiceTests(SimpleTestCase):
    @patch("routing.services.geocoding.get_json")
    def test_search_maps_provider_results(self, mocked_get_json):
        mocked_get_json.return_value = {
            "results": [
                {
                    "name": "Chicago",
                    "latitude": 41.8781,
                    "longitude": -87.6298,
                    "country": "United States",
                    "admin1": "Illinois",
                }
            ]
        }

        locations = GeocodingService().search(" Chicago ", count=1)

        self.assertEqual(locations[0].name, "Chicago")
        self.assertEqual(locations[0].latitude, 41.8781)
        mocked_get_json.assert_called_once()

    def test_search_rejects_empty_query(self):
        with self.assertRaises(InputValidationError):
            GeocodingService().search("   ")


class RoutingServiceTests(SimpleTestCase):
    @patch("routing.services.routing.get_json")
    def test_routes_returns_only_distinct_geometries(self, mocked_get_json):
        first = {"distance": 1000, "duration": 100, "geometry": {"coordinates": [[1, 2], [3, 4]]}}
        duplicate = {"distance": 1000, "duration": 100, "geometry": {"coordinates": [[1, 2], [3, 4]]}}
        second = {"distance": 1200, "duration": 120, "geometry": {"coordinates": [[1, 2], [5, 6]]}}
        mocked_get_json.return_value = {"code": "Ok", "routes": [first, duplicate, second]}

        routes = RoutingService().routes(41.8781, -87.6298, 40.7128, -74.0060)

        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[1].distance_meters, 1200)
        self.assertEqual(mocked_get_json.call_args.kwargs["params"]["alternatives"], "true")

    def test_routes_rejects_invalid_coordinate(self):
        with self.assertRaises(InputValidationError):
            RoutingService().routes(91, -87.6298, 40.7128, -74.0060)

    @patch("routing.services.routing.get_json", return_value={"code": "NoRoute"})
    def test_routes_wraps_provider_no_route_response(self, mocked_get_json):
        with self.assertRaises(ExternalServiceError):
            RoutingService().routes(41.8781, -87.6298, 40.7128, -74.0060)


class WeatherForecastServiceTests(SimpleTestCase):
    @patch("routing.services.weather.get_json")
    def test_hourly_forecast_normalizes_requested_units(self, mocked_get_json):
        mocked_get_json.return_value = {
            "hourly_units": {"wind_speed_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
            "hourly": {
                "time": ["2026-12-17T00:00", "2026-12-17T01:00"],
                "wind_speed_10m": [10.5, 11.2],
                "rain": [0.01, 0],
                "snowfall": [0, 0.02],
            },
        }

        forecast = WeatherForecastService().hourly_forecast(41.8781, -87.6298, forecast_days=1)

        self.assertEqual(forecast.records[0].wind_mph, 10.5)
        self.assertEqual(forecast.records[0].rain_inches_per_hour, 0.01)
        self.assertEqual(forecast.records[1].snowfall_inches_per_hour, 0.02)
        self.assertEqual(forecast.provider_units["wind_speed_10m"], "mp/h")
        params = mocked_get_json.call_args.kwargs["params"]
        self.assertEqual(params["wind_speed_unit"], "mph")
        self.assertEqual(params["precipitation_unit"], "inch")

    @patch("routing.services.weather.get_json")
    def test_hourly_forecast_rejects_unexpected_provider_units(self, mocked_get_json):
        mocked_get_json.return_value = {
            "hourly_units": {"wind_speed_10m": "km/h", "rain": "mm", "snowfall": "cm"},
            "hourly": {},
        }

        with self.assertRaises(ExternalServiceError):
            WeatherForecastService().hourly_forecast(41.8781, -87.6298)

    def test_hourly_forecast_rejects_invalid_forecast_days(self):
        with self.assertRaises(InputValidationError):
            WeatherForecastService().hourly_forecast(41.8781, -87.6298, forecast_days=17)
