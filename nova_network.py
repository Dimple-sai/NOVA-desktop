"""Bounded retries for opening model HTTP streams."""
import time
from urllib.error import HTTPError, URLError


def open_model_stream(request, opener, timeout=180, attempts=3, sleep=time.sleep):
    """Retry transient connection failures before any response tokens are read."""
    for attempt in range(attempts):
        try:
            return opener(request, timeout=timeout)
        except HTTPError as exc:
            if exc.code not in {429, 502, 503, 504} or attempt + 1 == attempts:
                raise
            exc.close()
        except (URLError, TimeoutError, ConnectionError):
            if attempt + 1 == attempts:
                raise
        sleep(min(2 ** attempt, 4))
    raise ValueError("attempts must be positive")
