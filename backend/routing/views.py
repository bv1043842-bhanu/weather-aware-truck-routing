from rest_framework.response import Response
from rest_framework import status
from rest_framework.views import APIView

from .services.analysis import RouteAnalysisService
from .services.corridor import CorridorForecastService
from .services.exceptions import ExternalServiceError, InputValidationError
from .throttles import CorridorForecastThrottle, RouteAnalysisThrottle


class HealthCheckView(APIView):
    """Simple process health check with no external dependencies."""

    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response({"status": "ok"})


class RouteAnalysisView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [RouteAnalysisThrottle]

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "A JSON object is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            analysis = RouteAnalysisService().analyze(
                origin=request.data.get("origin"),
                destination=request.data.get("destination"),
                departure_time=request.data.get("departure_time"),
                load_weight_lbs=request.data.get("load_weight_lbs"),
                interval_miles=request.data.get("interval_miles"),
            )
        except InputValidationError as error:
            return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except ExternalServiceError as error:
            return Response({"detail": str(error)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(analysis, status=status.HTTP_200_OK)


class CorridorForecastView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [CorridorForecastThrottle]

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "A JSON object is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            forecast = CorridorForecastService().forecast(
                routes=request.data.get("routes"),
                departure_time=request.data.get("departure_time"),
                load_weight_lbs=request.data.get("load_weight_lbs"),
            )
        except InputValidationError as error:
            return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except ExternalServiceError as error:
            return Response({"detail": str(error)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(forecast, status=status.HTTP_200_OK)
