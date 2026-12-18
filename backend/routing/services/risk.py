"""Deterministic weather-risk classification and route recommendation rules.

Boundary convention: lower bounds are inclusive. Rainfall exactly 1.00 in/hr
and snowfall exactly 3.00 in/hr remain SEVERE because NO_TRAVEL is specified
only for values greater than those upper bounds.
"""

from enum import IntEnum

from .geometry import MILES_TO_METERS


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


RISK_CATEGORY_NAMES = {
    RiskLevel.LOW: "low_miles",
    RiskLevel.MODERATE: "moderate_miles",
    RiskLevel.HIGH: "high_miles",
    RiskLevel.SEVERE: "severe_miles",
    RiskLevel.NO_TRAVEL: "no_travel_miles",
}
RISK_BOUNDARY_CONVENTION = (
    "Lower threshold bounds are inclusive. Rain at exactly 1.00 in/hr and snow at exactly "
    "3.00 in/hr are SEVERE; NO_TRAVEL begins only above those values."
)
SEGMENT_RISK_ASSUMPTION = (
    "Each segment uses the higher risk of its adjacent checkpoints as a conservative approximation."
)


class WeatherRiskService:
    def classify_checkpoint(self, checkpoint: dict, load_weight_lbs: float) -> None:
        weather = checkpoint.get("weather")
        if checkpoint.get("availability_status") != "available" or not isinstance(weather, dict):
            self._set_unknown_checkpoint_risk(checkpoint, "Weather data is unavailable.")
            return

        try:
            wind = float(weather["wind_mph"])
            rain = float(weather["rain_inches_per_hour"])
            snow = float(weather["snowfall_inches_per_hour"])
            if min(wind, rain, snow) < 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            self._set_unknown_checkpoint_risk(checkpoint, "Weather data is incomplete or invalid.")
            return

        wind_risk = self.wind_risk(wind)
        rain_risk = self.rain_risk(rain)
        snow_risk = self.snow_risk(snow)
        load_adjustment = self.load_adjustment(wind, load_weight_lbs)
        components = [wind_risk, rain_risk, snow_risk]
        if load_adjustment["risk_score"] is not None:
            components.append(load_adjustment)
        maximum = max(component["risk_score"] for component in components)
        reasons = [component["reason"] for component in components if component["risk_score"] == maximum]

        checkpoint.update(
            {
                "risk_level": RiskLevel(maximum).name,
                "risk_score": maximum,
                "risk_reasons": reasons,
                "wind_risk": wind_risk,
                "rain_risk": rain_risk,
                "snow_risk": snow_risk,
                "load_adjustment": load_adjustment,
            }
        )

    @staticmethod
    def wind_risk(wind_mph: float) -> dict:
        if wind_mph < 25:
            level = RiskLevel.LOW
        elif wind_mph < 35:
            level = RiskLevel.MODERATE
        elif wind_mph < 45:
            level = RiskLevel.HIGH
        elif wind_mph < 55:
            level = RiskLevel.SEVERE
        else:
            level = RiskLevel.NO_TRAVEL
        return _risk_payload(level, f"Wind {wind_mph:g} mph is {level.name.replace('_', ' ').lower()} risk.")

    @staticmethod
    def rain_risk(rain_inches_per_hour: float) -> dict:
        if rain_inches_per_hour < 0.10:
            level = RiskLevel.LOW
        elif rain_inches_per_hour < 0.25:
            level = RiskLevel.MODERATE
        elif rain_inches_per_hour < 0.50:
            level = RiskLevel.HIGH
        elif rain_inches_per_hour <= 1.00:
            level = RiskLevel.SEVERE
        else:
            level = RiskLevel.NO_TRAVEL
        return _risk_payload(
            level,
            f"Rain {rain_inches_per_hour:g} in/hr is {level.name.replace('_', ' ').lower()} risk.",
        )

    @staticmethod
    def snow_risk(snowfall_inches_per_hour: float) -> dict:
        if snowfall_inches_per_hour < 0.5:
            level = RiskLevel.LOW
        elif snowfall_inches_per_hour < 1.0:
            level = RiskLevel.MODERATE
        elif snowfall_inches_per_hour < 2.0:
            level = RiskLevel.HIGH
        elif snowfall_inches_per_hour <= 3.0:
            level = RiskLevel.SEVERE
        else:
            level = RiskLevel.NO_TRAVEL
        return _risk_payload(
            level,
            f"Snowfall {snowfall_inches_per_hour:g} in/hr is {level.name.replace('_', ' ').lower()} risk.",
        )

    @staticmethod
    def load_adjustment(wind_mph: float, load_weight_lbs: float) -> dict:
        if 45 <= wind_mph < 55 and load_weight_lbs > 30_000:
            return {
                "applied": True,
                **_risk_payload(
                    RiskLevel.NO_TRAVEL,
                    f"Wind {wind_mph:g} mph with load {load_weight_lbs:g} lbs exceeds the 30,000-lb no-travel rule.",
                ),
            }
        if 35 <= wind_mph < 45 and load_weight_lbs > 40_000:
            return {
                "applied": True,
                **_risk_payload(
                    RiskLevel.SEVERE,
                    f"Wind {wind_mph:g} mph with load {load_weight_lbs:g} lbs exceeds the 40,000-lb severe rule.",
                ),
            }
        return {"applied": False, "risk_level": None, "risk_score": None, "reason": None}

    @staticmethod
    def _set_unknown_checkpoint_risk(checkpoint: dict, reason: str) -> None:
        checkpoint.update(
            {
                "risk_level": None,
                "risk_score": None,
                "risk_reasons": [reason],
                "wind_risk": None,
                "rain_risk": None,
                "snow_risk": None,
                "load_adjustment": None,
            }
        )


class RouteRiskService:
    def classify_routes(self, routes: list[dict], load_weight_lbs: float) -> None:
        risk_service = WeatherRiskService()
        for route in routes:
            for checkpoint in route["checkpoints"]:
                risk_service.classify_checkpoint(checkpoint, load_weight_lbs)
            self._classify_route(route)

    def _classify_route(self, route: dict) -> None:
        category_meters = {category: 0.0 for category in RISK_CATEGORY_NAMES.values()}
        category_meters["unknown_miles"] = 0.0
        weighted_risk_sum = 0.0
        known_meters = 0.0
        checkpoint_scores = [
            checkpoint["risk_score"] for checkpoint in route["checkpoints"] if checkpoint.get("risk_score") is not None
        ]
        maximum_score: int | None = max(checkpoint_scores) if checkpoint_scores else None
        segment_risks: list[dict] = []
        checkpoints = route["checkpoints"]

        for index in range(1, len(checkpoints)):
            start, end = checkpoints[index - 1], checkpoints[index]
            distance_meters = float(end["segment_distance_meters"])
            start_score, end_score = start.get("risk_score"), end.get("risk_score")
            if start_score is None or end_score is None:
                category_meters["unknown_miles"] += distance_meters
                segment_risks.append(
                    {
                        "start_checkpoint_index": index - 1,
                        "end_checkpoint_index": index,
                        "distance_meters": distance_meters,
                        "risk_level": None,
                        "risk_score": None,
                        "risk_reasons": ["Weather risk is unknown at one or both adjacent checkpoints."],
                    }
                )
                continue

            score = max(start_score, end_score)
            level = RiskLevel(score)
            category_meters[RISK_CATEGORY_NAMES[level]] += distance_meters
            known_meters += distance_meters
            weighted_risk_sum += score * distance_meters
            maximum_score = score if maximum_score is None else max(maximum_score, score)
            reasons = _unique_reasons(start, end, score)
            segment_risks.append(
                {
                    "start_checkpoint_index": index - 1,
                    "end_checkpoint_index": index,
                    "distance_meters": distance_meters,
                    "risk_level": level.name,
                    "risk_score": score,
                    "risk_reasons": reasons,
                }
            )

        total_meters = float(route["distance_meters"])
        accounted_meters = sum(category_meters.values())
        if abs(total_meters - accounted_meters) > 1e-6:
            category_meters["unknown_miles"] += total_meters - accounted_meters
        coverage_percent = 100 * known_meters / total_meters if total_meters else 0.0
        complete_coverage = abs(coverage_percent - 100) < 1e-9
        no_travel_meters = category_meters["no_travel_miles"]
        contains_no_travel = any(
            checkpoint.get("risk_score") == RiskLevel.NO_TRAVEL for checkpoint in route["checkpoints"]
        )
        if not complete_coverage:
            eligibility = {
                "eligible": False,
                "reason": "Incomplete weather coverage prevents automatic recommendation.",
            }
            route["warnings"].append(eligibility["reason"])
        elif contains_no_travel:
            eligibility = {
                "eligible": False,
                "reason": "Route contains NO_TRAVEL weather conditions.",
            }
            route["warnings"].append(eligibility["reason"])
        else:
            eligibility = {"eligible": True, "reason": "Complete weather coverage with no NO_TRAVEL segments."}

        route.update(
            {
                "segment_risks": segment_risks,
                **{category: value / MILES_TO_METERS for category, value in category_meters.items()},
                "distance_weighted_average_risk": (
                    weighted_risk_sum / total_meters if complete_coverage else None
                ),
                "known_distance_weighted_average_risk": (
                    weighted_risk_sum / known_meters if known_meters else None
                ),
                "maximum_risk": RiskLevel(maximum_score).name if maximum_score is not None else None,
                "maximum_risk_score": maximum_score,
                "weather_coverage_percentage": coverage_percent,
                "recommendation_eligibility": eligibility,
            }
        )


class RouteRecommendationService:
    def recommend(self, routes: list[dict]) -> dict:
        eligible = [route for route in routes if route["recommendation_eligibility"]["eligible"]]
        ranked_eligible = sorted(
            eligible,
            key=lambda route: (
                route["severe_miles"],
                route["high_miles"],
                route["distance_weighted_average_risk"],
                route["duration_seconds"],
            ),
        )
        ranking = [
            {
                "route_id": route["id"],
                "rank": index,
                "eligible": True,
                "reason": route["recommendation_eligibility"]["reason"],
            }
            for index, route in enumerate(ranked_eligible, start=1)
        ]
        ranking.extend(
            {
                "route_id": route["id"],
                "rank": None,
                "eligible": False,
                "reason": route["recommendation_eligibility"]["reason"],
            }
            for route in routes
            if not route["recommendation_eligibility"]["eligible"]
        )
        if ranked_eligible:
            route = ranked_eligible[0]
            return {
                "status": "recommended",
                "recommended_route_id": route["id"],
                "ranking": ranking,
                "recommendation_reason": _recommendation_reason(route, ranked_eligible),
                "warnings": [],
            }

        all_no_travel = bool(routes) and all(route["no_travel_miles"] > 0 for route in routes)
        if all_no_travel:
            reason = "All routes contain NO_TRAVEL conditions. Delay departure and reassess forecast data."
        elif any(route["unknown_miles"] > 0 for route in routes):
            reason = "Weather information is insufficient for an automatic recommendation."
        else:
            reason = "No route is eligible for an automatic recommendation."
        return {
            "status": "no_recommendation",
            "recommended_route_id": None,
            "ranking": ranking,
            "recommendation_reason": reason,
            "warnings": [reason],
        }


def _risk_payload(level: RiskLevel, reason: str) -> dict:
    return {"risk_level": level.name, "risk_score": int(level), "reason": reason}


def _unique_reasons(start: dict, end: dict, score: int) -> list[str]:
    reasons: list[str] = []
    for checkpoint in (start, end):
        if checkpoint.get("risk_score") == score:
            for reason in checkpoint.get("risk_reasons", []):
                if reason not in reasons:
                    reasons.append(reason)
    return reasons


def _recommendation_reason(route: dict, ranked_routes: list[dict]) -> str:
    """Explain the first criterion that separates the top eligible route."""
    label = _route_label(route["id"])
    if len(ranked_routes) == 1:
        return f"{label} is the only route eligible for automatic recommendation."
    runner_up = ranked_routes[1]
    if route["severe_miles"] < runner_up["severe_miles"]:
        return f"{label} is recommended because it has the fewest severe-risk miles."
    if route["high_miles"] < runner_up["high_miles"]:
        return f"{label} is recommended because eligible routes tie on severe miles and it has fewer high-risk miles."
    if route["distance_weighted_average_risk"] < runner_up["distance_weighted_average_risk"]:
        return (
            f"{label} is recommended because eligible routes tie on severe and high miles and it has the "
            "lowest distance-weighted weather risk."
        )
    if route["duration_seconds"] < runner_up["duration_seconds"]:
        return f"{label} is recommended because all routes have equal weather risk and it has the shortest travel time."
    return f"{label} is tied under all recommendation criteria and is listed first by provider route order."


def _route_label(route_id: str) -> str:
    if route_id.startswith("route-"):
        return f"Route {route_id.removeprefix('route-')}"
    return route_id
