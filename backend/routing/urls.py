from django.urls import path

from .views import CorridorForecastView, HealthCheckView, RouteAnalysisView

urlpatterns = [
    path("health/", HealthCheckView.as_view(), name="health"),
    path("routes/analyze/", RouteAnalysisView.as_view(), name="route-analyze"),
    path("routes/corridor-forecast/", CorridorForecastView.as_view(), name="corridor-forecast"),
]
