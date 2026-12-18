from rest_framework.throttling import AnonRateThrottle


class RouteAnalysisThrottle(AnonRateThrottle):
    scope = "route_analysis"


class CorridorForecastThrottle(AnonRateThrottle):
    scope = "corridor_forecast"
