from datetime import datetime, timezone

from django.test import SimpleTestCase, TestCase
from unittest.mock import patch

from routing.services.analysis import RouteAnalysisService
from routing.services.geocoding import Location
from routing.services.risk import RiskLevel, RouteRecommendationService, RouteRiskService, WeatherRiskService
from routing.services.routing import Route, RouteGeneration


def weather(wind=10, rain=0, snow=0):
    return {
        "wind_mph": wind,
        "rain_inches_per_hour": rain,
        "snowfall_inches_per_hour": snow,
    }


def checkpoint(segment_distance_meters, *, values=None, available=True):
    return {
        "segment_distance_meters": segment_distance_meters,
        "availability_status": "available" if available else "unavailable",
        "weather": values if available else None,
        "warnings": [],
    }


class WeatherRiskThresholdTests(SimpleTestCase):
    def test_every_wind_threshold(self):
        cases = [
            (24.99, RiskLevel.LOW),
            (25, RiskLevel.MODERATE),
            (34.99, RiskLevel.MODERATE),
            (35, RiskLevel.HIGH),
            (44.99, RiskLevel.HIGH),
            (45, RiskLevel.SEVERE),
            (54.99, RiskLevel.SEVERE),
            (55, RiskLevel.NO_TRAVEL),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(WeatherRiskService.wind_risk(value)["risk_score"], expected)

    def test_every_rain_threshold_and_decimal_boundaries(self):
        cases = [
            (0.0999, RiskLevel.LOW),
            (0.10, RiskLevel.MODERATE),
            (0.2499, RiskLevel.MODERATE),
            (0.25, RiskLevel.HIGH),
            (0.4999, RiskLevel.HIGH),
            (0.50, RiskLevel.SEVERE),
            (1.00, RiskLevel.SEVERE),
            (1.0001, RiskLevel.NO_TRAVEL),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(WeatherRiskService.rain_risk(value)["risk_score"], expected)

    def test_every_snow_threshold_and_decimal_boundaries(self):
        cases = [
            (0.4999, RiskLevel.LOW),
            (0.5, RiskLevel.MODERATE),
            (0.9999, RiskLevel.MODERATE),
            (1.0, RiskLevel.HIGH),
            (1.9999, RiskLevel.HIGH),
            (2.0, RiskLevel.SEVERE),
            (3.0, RiskLevel.SEVERE),
            (3.0001, RiskLevel.NO_TRAVEL),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(WeatherRiskService.snow_risk(value)["risk_score"], expected)

    def test_exact_load_boundaries_and_adjustments(self):
        service = WeatherRiskService()
        self.assertFalse(service.load_adjustment(45, 30_000)["applied"])
        self.assertEqual(service.load_adjustment(45, 30_001)["risk_score"], RiskLevel.NO_TRAVEL)
        self.assertFalse(service.load_adjustment(35, 40_000)["applied"])
        self.assertEqual(service.load_adjustment(35, 40_001)["risk_score"], RiskLevel.SEVERE)

        any_load = checkpoint(0, values=weather(wind=55))
        service.classify_checkpoint(any_load, 1)
        self.assertEqual(any_load["risk_level"], "NO_TRAVEL")
        self.assertFalse(any_load["load_adjustment"]["applied"])

    def test_combined_weather_uses_maximum_and_never_downgrades(self):
        point = checkpoint(0, values=weather(wind=40, rain=0.50, snow=3.1))
        WeatherRiskService().classify_checkpoint(point, 45_000)

        self.assertEqual(point["wind_risk"]["risk_level"], "HIGH")
        self.assertEqual(point["rain_risk"]["risk_level"], "SEVERE")
        self.assertEqual(point["snow_risk"]["risk_level"], "NO_TRAVEL")
        self.assertEqual(point["load_adjustment"]["risk_level"], "SEVERE")
        self.assertEqual(point["risk_level"], "NO_TRAVEL")
        self.assertTrue(point["risk_reasons"])


class RouteRiskAggregationTests(SimpleTestCase):
    def test_partial_segment_miles_sum_without_double_counting_and_weight_average(self):
        mile = 1_609.344
        route = {
            "id": "route-1",
            "distance_meters": 15 * mile,
            "warnings": [],
            "checkpoints": [
                checkpoint(0, values=weather()),
                checkpoint(10 * mile, values=weather(wind=25)),
                checkpoint(5 * mile, values=weather(wind=35)),
            ],
        }
        RouteRiskService().classify_routes([route], 35_000)

        self.assertAlmostEqual(route["low_miles"], 0)
        self.assertAlmostEqual(route["moderate_miles"], 10)
        self.assertAlmostEqual(route["high_miles"], 5)
        self.assertAlmostEqual(route["unknown_miles"], 0)
        self.assertAlmostEqual(
            sum(route[key] for key in ("low_miles", "moderate_miles", "high_miles", "severe_miles", "no_travel_miles", "unknown_miles")),
            15,
        )
        self.assertAlmostEqual(route["distance_weighted_average_risk"], (10 + 10) / 15)
        self.assertEqual(route["segment_risks"][0]["risk_level"], "MODERATE")
        self.assertEqual(route["segment_risks"][1]["risk_level"], "HIGH")

    def test_missing_weather_marks_segment_unknown_and_excludes_route(self):
        mile = 1_609.344
        route = {
            "id": "route-1",
            "distance_meters": 15 * mile,
            "warnings": [],
            "checkpoints": [
                checkpoint(0, values=weather()),
                checkpoint(10 * mile, values=weather()),
                checkpoint(5 * mile, available=False),
            ],
        }
        RouteRiskService().classify_routes([route], 35_000)

        self.assertAlmostEqual(route["low_miles"], 10)
        self.assertAlmostEqual(route["unknown_miles"], 5)
        self.assertAlmostEqual(route["weather_coverage_percentage"], 100 * 10 / 15)
        self.assertIsNone(route["distance_weighted_average_risk"])
        self.assertFalse(route["recommendation_eligibility"]["eligible"])


def eligible_route(route_id, *, severe=0, high=0, average=0, duration=1):
    return {
        "id": route_id,
        "severe_miles": severe,
        "high_miles": high,
        "distance_weighted_average_risk": average,
        "duration_seconds": duration,
        "no_travel_miles": 0,
        "unknown_miles": 0,
        "recommendation_eligibility": {"eligible": True, "reason": "Eligible."},
    }


class RecommendationTests(SimpleTestCase):
    def test_priority_and_tie_breaking_are_lexicographic(self):
        routes = [
            eligible_route("route-a", severe=1, high=0, average=0, duration=1),
            eligible_route("route-b", severe=0, high=6, average=0, duration=1),
            eligible_route("route-c", severe=0, high=5, average=2, duration=1_000),
            eligible_route("route-d", severe=0, high=5, average=1, duration=2_000),
            eligible_route("route-e", severe=0, high=5, average=1, duration=1_000),
        ]

        result = RouteRecommendationService().recommend(routes)

        self.assertEqual(result["recommended_route_id"], "route-e")
        self.assertEqual([item["route_id"] for item in result["ranking"][:5]], ["route-e", "route-d", "route-c", "route-b", "route-a"])

    def test_recommendation_reason_names_the_deciding_criterion(self):
        result = RouteRecommendationService().recommend(
            [
                eligible_route("route-1", severe=0, high=0, average=0, duration=1_000),
                eligible_route("route-2", severe=0, high=0, average=0, duration=2_000),
            ]
        )

        self.assertEqual(
            result["recommendation_reason"],
            "Route 1 is recommended because all routes have equal weather risk and it has the shortest travel time.",
        )

    def test_all_no_travel_routes_suggest_delay(self):
        routes = [
            {
                **eligible_route("route-a"),
                "no_travel_miles": 1,
                "recommendation_eligibility": {"eligible": False, "reason": "NO_TRAVEL."},
            },
            {
                **eligible_route("route-b"),
                "no_travel_miles": 2,
                "recommendation_eligibility": {"eligible": False, "reason": "NO_TRAVEL."},
            },
        ]

        result = RouteRecommendationService().recommend(routes)

        self.assertEqual(result["status"], "no_recommendation")
        self.assertIsNone(result["recommended_route_id"])
        self.assertIn("Delay departure", result["recommendation_reason"])

    def test_incomplete_weather_returns_no_recommendation(self):
        route = {
            **eligible_route("route-a"),
            "unknown_miles": 1,
            "recommendation_eligibility": {"eligible": False, "reason": "Incomplete weather."},
        }

        result = RouteRecommendationService().recommend([route])

        self.assertEqual(result["status"], "no_recommendation")
        self.assertIn("insufficient", result["recommendation_reason"])


class AnalysisRiskIntegrationTests(SimpleTestCase):
    def test_analysis_response_includes_risk_and_recommendation(self):
        service = RouteAnalysisService(
            geocoding_service=_Geocoding(),
            routing_service=_Routing(),
            weather_service=_Weather(),
            now_function=lambda: datetime(2031, 1, 1, tzinfo=timezone.utc),
        )

        result = service.analyze(
            origin="Origin",
            destination="Destination",
            departure_time="2031-01-01T01:00:00+00:00",
            load_weight_lbs=35_000,
            interval_miles=25,
        )

        route = result["routes"][0]
        self.assertIn("risk_level", route["checkpoints"][0])
        self.assertIn("segment_risks", route)
        self.assertIn("weather_coverage_percentage", route)
        self.assertEqual(result["recommendation"]["recommended_route_id"], "route-1")
        self.assertEqual(len(result["risk_assumptions"]), 2)
        self.assertIn(
            "Load weight affects weather risk. Commercial truck road restrictions are not enforced.",
            result["warnings"],
        )


class ApiRiskIntegrationTests(TestCase):
    @patch("routing.views.RouteAnalysisService")
    def test_api_preserves_risk_response_fields(self, mocked_service):
        mocked_service.return_value.analyze.return_value = {
            "routes": [
                {
                    "id": "route-1",
                    "checkpoints": [{"risk_level": "LOW", "risk_score": 0}],
                    "segment_risks": [],
                    "weather_coverage_percentage": 100,
                }
            ],
            "recommendation": {"status": "recommended", "recommended_route_id": "route-1"},
            "risk_assumptions": ["boundary", "segment"],
        }

        response = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": "Chicago",
                "destination": "New York",
                "departure_time": "2031-01-01T01:00:00+00:00",
                "load_weight_lbs": 35_000,
                "interval_miles": 25,
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["routes"][0]["checkpoints"][0]["risk_level"], "LOW")
        self.assertEqual(response.json()["recommendation"]["recommended_route_id"], "route-1")


class _Geocoding:
    request_count = 2

    def search(self, query, *, count):
        return [Location(query, 0, 0 if query == "Origin" else 1, None, None)]


class _Routing:
    request_count = 1

    def generate_alternatives(self, *args):
        return RouteGeneration(routes=[Route(80_467.2, 3_600, [[0, 0], [1, 0]], [3_600])], warnings=[])


class _Weather:
    request_count = 1

    @staticmethod
    def forecast_key(latitude, longitude, forecast_days):
        return round(latitude, 5), round(longitude, 5), forecast_days

    def hourly_forecasts(self, locations, *, forecast_days):
        return {
            self.forecast_key(latitude, longitude, forecast_days): _Forecast
            for latitude, longitude in locations
        }

    @staticmethod
    def weather_at_arrival(forecast, arrival):
        return _WeatherRecord


class _Forecast:
    pass


class _WeatherRecord:
    time = "2031-01-01T01:00"
    wind_mph = 10
    rain_inches_per_hour = 0
    snowfall_inches_per_hour = 0
