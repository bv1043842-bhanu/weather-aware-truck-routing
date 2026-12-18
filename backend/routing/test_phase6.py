from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from routing.services.corridor import CorridorForecastService, MAX_GEOMETRY_POINTS_PER_ROUTE
from routing.services.exceptions import InputValidationError


class CorridorRequestLimitTests(SimpleTestCase):
    def test_rejects_excessive_client_geometry_before_provider_calls(self):
        service = CorridorForecastService()
        oversized = [[0, 0]] * (MAX_GEOMETRY_POINTS_PER_ROUTE + 1)

        with self.assertRaises(InputValidationError):
            service.forecast(
                routes=[{"geometry": {"type": "LineString", "coordinates": oversized}}],
                departure_time="2030-01-01T01:00:00+00:00",
                load_weight_lbs=35_000,
            )


class ApiThrottleTests(TestCase):
    def setUp(self):
        cache.clear()

    @patch("routing.views.RouteAnalysisService")
    def test_analysis_requests_are_throttled(self, mocked_service):
        mocked_service.return_value.analyze.return_value = {"routes": [], "warnings": []}
        payload = {
            "origin": "Chicago",
            "destination": "New York",
            "departure_time": "2030-01-01T01:00:00+00:00",
            "load_weight_lbs": 35_000,
            "interval_miles": 25,
        }

        responses = [
            self.client.post("/api/routes/analyze/", payload, content_type="application/json")
            for _ in range(11)
        ]

        self.assertTrue(all(response.status_code == 200 for response in responses[:10]))
        self.assertEqual(responses[10].status_code, 429)
