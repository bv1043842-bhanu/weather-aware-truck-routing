from dataclasses import dataclass, field
from math import cos, radians

from .exceptions import ExternalServiceError, InputValidationError
from .geometry import geometries_near_identical, has_excessive_backtracking, haversine_meters
from .http import get_json
from .validation import validate_coordinates

OSRM_DRIVING_URL = "https://router.project-osrm.org/route/v1/driving"
MAX_FALLBACK_WAYPOINT_REQUESTS = 4
MAX_DETOUR_RATIO = 1.5


@dataclass(frozen=True)
class Route:
    distance_meters: float
    duration_seconds: float
    geometry: list[list[float]]
    segment_durations_seconds: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class RouteGeneration:
    routes: list[Route]
    warnings: list[str]


class RoutingService:
    def __init__(self):
        self.request_count = 0

    def routes(
        self,
        origin_latitude: float,
        origin_longitude: float,
        destination_latitude: float,
        destination_longitude: float,
        *,
        alternatives: bool = True,
    ) -> list[Route]:
        origin_latitude, origin_longitude = validate_coordinates(origin_latitude, origin_longitude)
        destination_latitude, destination_longitude = validate_coordinates(
            destination_latitude, destination_longitude
        )
        return self._request_routes(
            [(origin_latitude, origin_longitude), (destination_latitude, destination_longitude)],
            alternatives=alternatives,
        )

    def generate_alternatives(
        self,
        origin_latitude: float,
        origin_longitude: float,
        destination_latitude: float,
        destination_longitude: float,
    ) -> RouteGeneration:
        origin_latitude, origin_longitude = validate_coordinates(origin_latitude, origin_longitude)
        destination_latitude, destination_longitude = validate_coordinates(
            destination_latitude, destination_longitude
        )
        origin = (origin_latitude, origin_longitude)
        destination = (destination_latitude, destination_longitude)
        straight_line_distance = haversine_meters(
            [origin_longitude, origin_latitude], [destination_longitude, destination_latitude]
        )
        if straight_line_distance < 100:
            raise InputValidationError("Origin and destination must be different locations.")

        primary_routes = self._distinct_routes(self._request_routes([origin, destination], alternatives=True))
        baseline_distance = min(route.distance_meters for route in primary_routes)
        selected = [
            route for route in primary_routes if self._is_reasonable(route, baseline_distance)
        ]
        if not selected:
            raise ExternalServiceError("OSRM returned no reasonable routes for these locations.")
        warnings: list[str] = []

        for waypoint in self._fallback_waypoints(origin, destination, straight_line_distance):
            if len(selected) >= 3:
                break
            try:
                candidates = self._request_routes([origin, waypoint, destination], alternatives=False)
            except ExternalServiceError:
                warnings.append("An OSRM fallback waypoint did not yield a usable route.")
                continue
            for candidate in candidates:
                if self._is_reasonable(candidate, baseline_distance) and not self._is_duplicate(candidate, selected):
                    selected.append(candidate)
                    if len(selected) == 3:
                        break

        selected = sorted(selected, key=lambda route: (route.duration_seconds, route.distance_meters))[:3]
        if len(selected) < 3:
            warnings.append(
                f"OSRM returned only {len(selected)} meaningful distinct route(s); alternatives are not guaranteed."
            )
        return RouteGeneration(routes=selected, warnings=warnings)

    def _request_routes(self, points: list[tuple[float, float]], *, alternatives: bool) -> list[Route]:
        coordinates = ";".join(f"{longitude},{latitude}" for latitude, longitude in points)
        self.request_count += 1
        payload = get_json(
            f"{OSRM_DRIVING_URL}/{coordinates}",
            params={
                "alternatives": str(alternatives).lower(),
                "overview": "full",
                "geometries": "geojson",
                "steps": "false",
                "annotations": "duration",
            },
            provider="OSRM",
        )
        if not isinstance(payload, dict):
            raise ExternalServiceError("OSRM returned an unexpected response.")
        if payload.get("code") != "Ok":
            raise ExternalServiceError("OSRM could not find a route for these locations.")
        routes = payload.get("routes")
        if not isinstance(routes, list):
            raise ExternalServiceError("OSRM returned malformed routes.")

        parsed_routes: list[Route] = []
        try:
            for route in routes:
                geometry = route["geometry"]["coordinates"]
                if not isinstance(geometry, list) or len(geometry) < 2:
                    raise ValueError("Route geometry is incomplete.")
                segment_durations = []
                for leg in route.get("legs", []):
                    segment_durations.extend(float(value) for value in leg.get("annotation", {}).get("duration", []))
                parsed_routes.append(
                    Route(
                        distance_meters=float(route["distance"]),
                        duration_seconds=float(route["duration"]),
                        geometry=geometry,
                        segment_durations_seconds=segment_durations,
                    )
                )
        except (KeyError, TypeError, ValueError) as error:
            raise ExternalServiceError("OSRM returned malformed route data.") from error
        distinct_routes = self._distinct_routes(parsed_routes)
        if not distinct_routes:
            raise ExternalServiceError("OSRM returned no routes for these locations.")
        return distinct_routes

    @staticmethod
    def _distinct_routes(routes: list[Route]) -> list[Route]:
        distinct: list[Route] = []
        for route in routes:
            if not any(geometries_near_identical(route.geometry, existing.geometry) for existing in distinct):
                distinct.append(route)
        return distinct

    @staticmethod
    def _is_duplicate(candidate: Route, existing_routes: list[Route]) -> bool:
        return any(geometries_near_identical(candidate.geometry, existing.geometry) for existing in existing_routes)

    @staticmethod
    def _is_reasonable(candidate: Route, baseline_distance: float) -> bool:
        return (
            candidate.distance_meters <= baseline_distance * MAX_DETOUR_RATIO
            and not has_excessive_backtracking(candidate.geometry)
        )

    @staticmethod
    def _fallback_waypoints(
        origin: tuple[float, float], destination: tuple[float, float], straight_line_distance: float
    ) -> list[tuple[float, float]]:
        """Generate no more than four lateral, bounded via points for OSRM requests."""
        origin_latitude, origin_longitude = origin
        destination_latitude, destination_longitude = destination
        midpoint_latitude = (origin_latitude + destination_latitude) / 2
        midpoint_longitude = (origin_longitude + destination_longitude) / 2
        meters_per_longitude_degree = 111_320 * cos(radians(midpoint_latitude))
        east_west = (destination_longitude - origin_longitude) * meters_per_longitude_degree
        north_south = (destination_latitude - origin_latitude) * 110_574
        length = (east_west**2 + north_south**2) ** 0.5
        if length == 0 or meters_per_longitude_degree == 0:
            return []
        offset = min(max(straight_line_distance * 0.10, 50_000), 160_000)
        normal_east, normal_north = -north_south / length, east_west / length

        waypoints: list[tuple[float, float]] = []
        for fraction, direction in ((0.5, 1), (0.5, -1), (0.35, 1), (0.65, -1)):
            center_latitude = origin_latitude + (destination_latitude - origin_latitude) * fraction
            center_longitude = origin_longitude + (destination_longitude - origin_longitude) * fraction
            latitude = center_latitude + direction * normal_north * offset / 110_574
            longitude = center_longitude + direction * normal_east * offset / meters_per_longitude_degree
            if -90 < latitude < 90 and -180 < longitude < 180:
                waypoints.append((latitude, longitude))
        return waypoints[:MAX_FALLBACK_WAYPOINT_REQUESTS]
