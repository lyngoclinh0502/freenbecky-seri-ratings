"""Bounded public GETs. Denials never trigger browser access."""

import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException

BLOCK = r"just a moment|verify (?:that )?you are human|request is being verified|one moment, please|access denied|captcha challenge|complete (?:the )?captcha|cf-chl-|/challenge-platform/"
UA = "FreenBeckyRatingBoard/1.4 (read-only daily rating check)"


class Failure(ValueError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def delay(value):
    if value is None:
        return 0
    if value.isdigit():
        return int(value) if len(value) <= 8 else float("inf")
    try:
        return max(
            0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        )
    except (ValueError, TypeError, OverflowError):
        return float("inf")


def download(url, meta, deadline):
    """Perform exactly one GET. Only the cross-platform scheduler may retry."""
    opener = urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    cap = 32 * 1024**2 if url.endswith(".gz") else 5 * 1024**2
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise Failure("budget")
    try:
        with opener.open(
            request, timeout=min(30 if url.endswith(".gz") else 12, remaining)
        ) as r:
            meta["http"] = r.status
            if r.status != 200 or r.url != url or r.headers.get("cf-mitigated"):
                raise Failure("access")
            raw = r.read(cap + 1)
            if len(raw) > cap:
                raise Failure("oversize")
            if r.headers.get("Last-Modified"):
                try:
                    meta["last_modified"] = parsedate_to_datetime(
                        r.headers["Last-Modified"]
                    ).isoformat()
                except (TypeError, ValueError, OverflowError):
                    pass
            meta["downloaded"] = datetime.now(UTC).isoformat()
            return raw
    except urllib.error.HTTPError as e:
        meta["http"] = e.code
        with e:
            denied = e.headers.get("cf-mitigated") or re.search(
                BLOCK + "|captcha", e.read(8192).decode(errors="ignore"), re.IGNORECASE
            )
        if denied or e.code in (401, 403, 451):
            raise Failure("access") from None
        if e.code not in (429, 500, 502, 503, 504):
            raise Failure("http") from None
        wait = delay(e.headers.get("Retry-After"))
        # 31 means the requested wait exceeds the allowed maximum. Stop this host.
        meta["retry_after"] = min(31, wait)
        raise Failure("rate_limit" if e.code == 429 else "server") from None
    except (OSError, HTTPException) as e:
        if isinstance(
            getattr(e, "reason", e), ssl.SSLError
        ) or "Tunnel connection failed: 403" in str(e):
            raise Failure("access") from None
        meta["detail"] = type(getattr(e, "reason", e)).__name__
        raise Failure("network") from None
