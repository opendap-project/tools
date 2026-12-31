"""The channels' fetcher: HTTP GET and POST with a polite delay per host and a dated on-disk cache."""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from ..model import parse_qty


UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/129.0 Safari/537.36")
DEFAULT_CACHE = os.path.join(os.path.expanduser("~"), ".cache", "opendap", "sourcing")
SECRET_PARAMS = re.compile(r"(?i)(apikey|api_key|callInfo\.apiKey|login)=[^&]*")


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class FetchError(Exception):
    pass


class Fetcher:
    """HTTP GET/POST with a polite delay per host and a cache keyed by request.

    The cache keeps every body with the time it was fetched, so a matrix can be rebuilt offline
    from exactly the data it was computed from (--offline), and repeated runs within max_age do
    not hit the channels again."""

    # Seconds between two requests to one host. Digi-Key answers 429 to a faster pace.
    HOST_DELAY = {"www.digikey.com": 8.0}

    def __init__(self, cache_dir=DEFAULT_CACHE, offline=False, max_age_hours=24.0, delay=1.0,
                 timeout=40, retries=2, backoff_429=(60, 180)):
        self.cache_dir = cache_dir
        self.offline = offline
        self.max_age = max_age_hours * 3600.0
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self.backoff_429 = backoff_429
        self._last = {}
        self._limited = {}      # host -> consecutive requests that ended rate limited
        self.log = []

    def _key(self, method, url, data):
        h = hashlib.sha256(f"{method} {url} {data or ''}".encode()).hexdigest()[:24]
        return os.path.join(self.cache_dir, h[:2], h)

    def get(self, url, method="GET", data=None, headers=None):
        """Returns (body text, fetched ISO time, final URL)."""
        key = self._key(method, url, data)
        meta_path, body_path = key + ".json", key + ".body"
        if os.path.isfile(meta_path) and os.path.isfile(body_path):
            with open(meta_path) as f:
                meta = json.load(f)
            age = time.time() - meta.get("epoch", 0)
            if self.offline or age <= self.max_age:
                with open(body_path, encoding="utf-8") as f:
                    return f.read(), meta["fetched"], meta.get("final_url", url)
        if self.offline:
            safe = SECRET_PARAMS.sub(r"\1=…", url)
            raise FetchError(f"offline and not cached: {safe}")
        host = urllib.parse.urlparse(url).netloc
        safe = SECRET_PARAMS.sub(r"\1=…", url)
        if self._limited.get(host, 0) >= 2:
            # The host refused twice after backing off: stop asking it during this run.
            raise FetchError(f"{safe}: rate limited (HTTP 429), host not asked again this run")
        wait = self.HOST_DELAY.get(host, self.delay) - (time.time() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        hdrs = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"}
        hdrs.update(headers or {})
        body_bytes = data.encode() if isinstance(data, str) else data
        err = None
        text = None
        limited = False
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(url, data=body_bytes, method=method, headers=hdrs)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    text = r.read().decode("utf-8", "replace")
                    final = r.geturl()
                    limited = False
                    break
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}"
                limited = e.code == 429
                if e.code not in (429, 500, 502, 503, 504):
                    break
                if limited:
                    ra = parse_qty(e.headers.get("Retry-After")) if e.headers else None
                    if attempt < len(self.backoff_429):
                        time.sleep(ra or self.backoff_429[attempt])
                        continue
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                err = str(getattr(e, "reason", e))
            time.sleep(2.0 * (attempt + 1))
        self._last[host] = time.time()
        self._limited[host] = self._limited.get(host, 0) + 1 if limited else 0
        if text is None:
            self.log.append({"url": safe, "error": err})
            raise FetchError(f"{safe}: {err}")
        fetched = now_iso()
        os.makedirs(os.path.dirname(key), exist_ok=True)
        with open(body_path, "w", encoding="utf-8") as f:
            f.write(text)
        with open(meta_path, "w") as f:
            json.dump({"url": safe, "final_url": SECRET_PARAMS.sub(r"\1=…", final),
                       "fetched": fetched, "epoch": time.time()}, f)
        self.log.append({"url": safe, "fetched": fetched})
        return text, fetched, final
