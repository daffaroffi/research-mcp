

def parse_retry_after(value: str | None, default: float = 2.0) -> float:
    """Parse a Retry-After header: seconds or an HTTP-date; else ``default``."""
    if not value:
        return default
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        when = parsedate_to_datetime(value)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError):
        return default
