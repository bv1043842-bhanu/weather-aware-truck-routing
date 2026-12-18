from dataclasses import dataclass

from .exceptions import InputValidationError
from .geometry import MILES_TO_METERS, coordinate_at_distance, cumulative_distances_meters
from .routing import Route

ALLOWED_INTERVAL_MILES = frozenset({10, 25, 50})


@dataclass(frozen=True)
class Checkpoint:
    coordinate: list[float]
    cumulative_distance_meters: float
    segment_distance_meters: float
    elapsed_duration_seconds: float


@dataclass(frozen=True)
class CheckpointPlan:
    checkpoints: list[Checkpoint]
    warnings: list[str]


def generate_checkpoints(route: Route, interval_miles: int) -> CheckpointPlan:
    if isinstance(interval_miles, bool) or interval_miles not in ALLOWED_INTERVAL_MILES:
        allowed = ", ".join(str(value) for value in sorted(ALLOWED_INTERVAL_MILES))
        raise InputValidationError(f"Interval miles must be one of: {allowed}.")
    if len(route.geometry) < 2 or route.distance_meters <= 0 or route.duration_seconds < 0:
        raise InputValidationError("Route geometry, distance, and duration must be valid.")

    geometry_distances = cumulative_distances_meters(route.geometry)
    geometry_total = geometry_distances[-1]
    if geometry_total <= 0:
        raise InputValidationError("Route geometry has no measurable length.")
    duration_by_segment, warning = _segment_durations(route, geometry_distances)
    cumulative_duration = [0.0]
    for duration in duration_by_segment:
        cumulative_duration.append(cumulative_duration[-1] + duration)

    interval_meters = interval_miles * MILES_TO_METERS
    geometry_targets = [0.0]
    next_target = interval_meters
    while next_target < geometry_total:
        geometry_targets.append(next_target)
        next_target += interval_meters
    if geometry_targets[-1] != geometry_total:
        geometry_targets.append(geometry_total)

    checkpoints: list[Checkpoint] = []
    prior_cumulative_distance = 0.0
    for index, geometry_distance in enumerate(geometry_targets):
        coordinate, segment_index, fraction = coordinate_at_distance(
            route.geometry, geometry_distances, geometry_distance
        )
        elapsed = cumulative_duration[segment_index] + duration_by_segment[segment_index] * fraction
        if index == len(geometry_targets) - 1:
            elapsed = route.duration_seconds
        cumulative_distance = route.distance_meters * geometry_distance / geometry_total
        if index == len(geometry_targets) - 1:
            cumulative_distance = route.distance_meters
        checkpoints.append(
            Checkpoint(
                coordinate=coordinate,
                cumulative_distance_meters=cumulative_distance,
                segment_distance_meters=cumulative_distance - prior_cumulative_distance,
                elapsed_duration_seconds=elapsed,
            )
        )
        prior_cumulative_distance = cumulative_distance
    return CheckpointPlan(checkpoints=checkpoints, warnings=[warning] if warning else [])


def _segment_durations(route: Route, geometry_distances: list[float]) -> tuple[list[float], str | None]:
    segment_count = len(geometry_distances) - 1
    durations = route.segment_durations_seconds
    if len(durations) == segment_count and sum(durations) > 0:
        scale = route.duration_seconds / sum(durations)
        return [duration * scale for duration in durations], None

    geometry_lengths = [end - start for start, end in zip(geometry_distances, geometry_distances[1:])]
    total_length = sum(geometry_lengths)
    return (
        [route.duration_seconds * length / total_length for length in geometry_lengths],
        "OSRM segment-duration annotations were unavailable; checkpoint ETAs were distance-proportioned.",
    )
