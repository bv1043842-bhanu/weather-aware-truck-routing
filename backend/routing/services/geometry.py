from bisect import bisect_right
from math import asin, cos, hypot, radians, sin

EARTH_RADIUS_METERS = 6_371_008.8
MILES_TO_METERS = 1_609.344


def haversine_meters(first: list[float], second: list[float]) -> float:
    """Distance between [longitude, latitude] coordinates."""
    longitude_delta = radians(second[0] - first[0])
    latitude_delta = radians(second[1] - first[1])
    first_latitude = radians(first[1])
    second_latitude = radians(second[1])
    value = (
        sin(latitude_delta / 2) ** 2
        + cos(first_latitude) * cos(second_latitude) * sin(longitude_delta / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METERS * asin(min(1, value**0.5))


def segment_distances_meters(coordinates: list[list[float]]) -> list[float]:
    return [haversine_meters(start, end) for start, end in zip(coordinates, coordinates[1:])]


def cumulative_distances_meters(coordinates: list[list[float]]) -> list[float]:
    cumulative = [0.0]
    for distance in segment_distances_meters(coordinates):
        cumulative.append(cumulative[-1] + distance)
    return cumulative


def coordinate_at_distance(
    coordinates: list[list[float]], cumulative_distances: list[float], distance_meters: float
) -> tuple[list[float], int, float]:
    """Interpolate a point on route geometry and return its segment/fraction."""
    if distance_meters <= 0:
        return list(coordinates[0]), 0, 0.0
    total_distance = cumulative_distances[-1]
    if distance_meters >= total_distance:
        return list(coordinates[-1]), len(coordinates) - 2, 1.0

    segment_index = max(0, bisect_right(cumulative_distances, distance_meters) - 1)
    while segment_index < len(coordinates) - 1:
        segment_length = cumulative_distances[segment_index + 1] - cumulative_distances[segment_index]
        if segment_length > 0:
            fraction = (distance_meters - cumulative_distances[segment_index]) / segment_length
            start, end = coordinates[segment_index], coordinates[segment_index + 1]
            return [
                start[0] + (end[0] - start[0]) * fraction,
                start[1] + (end[1] - start[1]) * fraction,
            ], segment_index, fraction
        segment_index += 1
    return list(coordinates[-1]), len(coordinates) - 2, 1.0


def resample_coordinates(coordinates: list[list[float]], sample_count: int = 25) -> list[list[float]]:
    cumulative = cumulative_distances_meters(coordinates)
    total_distance = cumulative[-1]
    if total_distance == 0:
        return [list(coordinates[0])]
    return [
        coordinate_at_distance(coordinates, cumulative, total_distance * index / (sample_count - 1))[0]
        for index in range(sample_count)
    ]


def geometries_near_identical(first: list[list[float]], second: list[list[float]]) -> bool:
    """Treat paths with effectively the same corridor as duplicate alternatives."""
    first_samples = resample_coordinates(first)
    second_samples = resample_coordinates(second)
    if len(first_samples) != len(second_samples):
        return False
    differences = [haversine_meters(left, right) for left, right in zip(first_samples, second_samples)]
    return sum(differences) / len(differences) < 2_000 and max(differences) < 8_000


def has_excessive_backtracking(coordinates: list[list[float]]) -> bool:
    """Reject paths that reverse materially along the origin-to-destination axis."""
    if len(coordinates) < 3:
        return False
    origin, destination = coordinates[0], coordinates[-1]
    reference_latitude = radians((origin[1] + destination[1]) / 2)
    scale_x = 111_320 * cos(reference_latitude)
    scale_y = 110_574
    destination_x = (destination[0] - origin[0]) * scale_x
    destination_y = (destination[1] - origin[1]) * scale_y
    denominator = destination_x**2 + destination_y**2
    if denominator == 0:
        return True

    maximum_progress = 0.0
    tolerance_meters = max(10_000, hypot(destination_x, destination_y) * 0.03)
    for longitude, latitude in coordinates:
        point_x = (longitude - origin[0]) * scale_x
        point_y = (latitude - origin[1]) * scale_y
        progress_meters = (point_x * destination_x + point_y * destination_y) / denominator * hypot(
            destination_x, destination_y
        )
        if maximum_progress - progress_meters > tolerance_meters:
            return True
        maximum_progress = max(maximum_progress, progress_meters)
    return False
