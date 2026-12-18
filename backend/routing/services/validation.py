from .exceptions import InputValidationError


def validate_coordinates(latitude: float, longitude: float) -> tuple[float, float]:
    """Validate and normalize a latitude/longitude pair."""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError) as error:
        raise InputValidationError("Latitude and longitude must be numeric.") from error

    if not -90 <= latitude <= 90:
        raise InputValidationError("Latitude must be between -90 and 90.")
    if not -180 <= longitude <= 180:
        raise InputValidationError("Longitude must be between -180 and 180.")
    return latitude, longitude


def validate_positive_number(value: object, *, field_name: str, maximum: float | None = None) -> float:
    if isinstance(value, bool):
        raise InputValidationError(f"{field_name} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise InputValidationError(f"{field_name} must be a number.") from error
    if number <= 0 or (maximum is not None and number > maximum):
        limit = f" no greater than {maximum:g}" if maximum is not None else ""
        raise InputValidationError(f"{field_name} must be greater than zero{limit}.")
    return number
