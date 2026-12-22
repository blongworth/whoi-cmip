"""One ``requests`` session setup, with retry, for every HTTP client here.

``session()`` retries connection errors and 429/5xx responses on GET and
HEAD, backing off exponentially and honoring ``Retry-After`` (capped). A
read timeout before the response is retried once only: some servers (THREDDS
subsetting) take minutes to answer, and each retry starts the work again.
Other HTTP errors are returned at once (callers ``raise_for_status()``). A
response that fails while its body is streaming is not retried here:
``download.download_one`` reports the file, and the next run resumes it from
the ``.part`` file.

ESGF searches (``esgf.RequestsFetcher``) keep their own retry loop, with
longer waits suited to the federation's index nodes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import requests

RETRY_STATUS = (429, 500, 502, 503, 504)


def session(
    user_agent: str,
    retries: int = 4,
    backoff: float = 2.0,
    backoff_max: float = 120.0,
    retry_after_max: float = 300.0,
) -> requests.Session:
    """A session that retries transient failures ``retries`` times: the
    first retry at once, then after ``backoff`` x 2^(n-1) seconds (2, 4, 8
    s by default; at most ``backoff_max``), or as long as the server's
    ``Retry-After`` asks (at most ``retry_after_max``)."""
    import requests
    from requests.adapters import HTTPAdapter, Retry

    retry = Retry(
        total=retries,
        connect=retries,
        read=min(retries, 1),
        status=retries,
        other=0,
        allowed_methods=frozenset({"GET", "HEAD"}),
        status_forcelist=RETRY_STATUS,
        backoff_factor=backoff,
        backoff_max=backoff_max,
        respect_retry_after_header=True,
        retry_after_max=retry_after_max,
        raise_on_status=False,
    )
    s = requests.Session()
    s.headers["User-Agent"] = user_agent
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s
