from collections.abc import Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
from time import sleep

import requests
from django.conf import settings
from requests import Response
from requests.exceptions import RequestException

from .exceptions import ExternalServiceError

logger = logging.getLogger(__name__)
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 15.0


def _retry_after_seconds(response: Response | None) -> float | None:
    if response is None:
        return None
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            return None


def _status_code(error: RequestException) -> int | None:
    response = getattr(error, "response", None)
    return response.status_code if response is not None else None


def get_json(
    url: str,
    *,
    params: Mapping[str, object],
    provider: str,
    retries: int = 0,
    backoff_seconds: float = 0.25,
) -> dict | list:
    """Fetch a JSON response with a configured timeout and safe errors."""
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ValueError("retries must be a non-negative integer.")
    for attempt in range(retries + 1):
        response = None
        try:
            response = requests.get(
                url,
                params=params,
                timeout=settings.EXTERNAL_API_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except ValueError as error:
            logger.warning("%s returned invalid JSON", provider)
            raise ExternalServiceError(f"{provider} is unavailable or returned invalid data.") from error
        except RequestException as error:
            status_code = _status_code(error)
            retry_after = _retry_after_seconds(getattr(error, "response", None))
            transient = status_code in RETRYABLE_STATUS_CODES or status_code is None
            can_retry = transient and attempt < retries and (retry_after is None or retry_after <= MAX_RETRY_AFTER_SECONDS)
            if can_retry:
                delay = max(backoff_seconds * (2**attempt), retry_after or 0.0)
                logger.warning(
                    "%s request failed (status=%s, attempt=%s/%s); retrying in %.2fs",
                    provider,
                    status_code,
                    attempt + 1,
                    retries + 1,
                    delay,
                )
                sleep(delay)
                continue
            logger.warning(
                "%s request failed (status=%s, attempts=%s, retry_after=%s)",
                provider,
                status_code,
                attempt + 1,
                retry_after,
            )
            raise ExternalServiceError(
                f"{provider} is unavailable or returned invalid data.",
                status_code=status_code,
                retry_after_seconds=retry_after,
                transient=transient,
            ) from error
        break

    if not isinstance(payload, (dict, list)):
        raise ExternalServiceError(f"{provider} returned an unexpected response.")
    return payload
