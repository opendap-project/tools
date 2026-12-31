"""The channels' fetcher: HTTP GET and POST with a polite delay per host and a dated on-disk cache.

It reads only what a host allows automated clients to read: before the first request to a host it reads
that host's robots.txt (RFC 9309), refuses every URL the rules disallow for this client (Refused, which the
channel reports as not read, never as zero stock) and spaces requests by the host's Crawl-delay when that
is longer than its own delay. A host that answers 401 or 403 has refused this client: the channel is
reported as not read and the host is not asked again during the run. It names itself honestly in its
User-Agent."""
import hashlib
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from ..model import parse_qty


AGENT = "opendap-sourcing"            # the product token robots.txt rules are matched against
UA = AGENT + "/1.0 (+https://github.com/opendap-project/tools/tree/main/parts)"
DEFAULT_CACHE = os.path.join(os.path.expanduser("~"), ".cache", "opendap", "sourcing")
SECRET_PARAMS = re.compile(r"(?i)(apikey|api_key|callInfo\.apiKey|login)=[^&]*")


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class FetchError(Exception):
    pass


class Refused(FetchError):
    """The host's robots.txt disallows the URL for this client: the page is not read."""


class Robots:
    """A robots.txt under RFC 9309: groups of user-agent lines with their rules, blank lines and comments
    ignored (Python's urllib.robotparser ends a group at a blank line and loses the rules after it); the
    group whose product token matches the client, else the "*" group; the longest matching rule wins, allow
    over disallow on a tie; "*" and a final "$" in a path pattern. Crawl-delay is read from the same group
    (not in the RFC, honoured when present). Wildcards are matched in linear time (no regex); at most
    MAX_BYTES of the file are read (RFC 9309 §2.5 asks for at least 500 KiB)."""

    MAX_BYTES = 512 * 1024

    def __init__(self, text):
        text = text[:self.MAX_BYTES]
        self.groups = []                  # [(agents, [(allow, pattern)], crawl_delay)]
        agents, rules, delay, in_rules = [], [], None, False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    self.groups.append((agents, rules, delay))
                    agents, rules, delay, in_rules = [], [], None, False
                agents.append(value.lower())
            elif key in ("allow", "disallow") and agents:
                in_rules = True
                if value:
                    rules.append((key == "allow", value))
            elif key == "crawl-delay" and agents:
                in_rules = True
                try:
                    d = float(value)
                except ValueError:
                    continue
                if math.isfinite(d) and d >= 0:
                    delay = d
        if agents:
            self.groups.append((agents, rules, delay))

    def _group(self, agent):
        agent = agent.lower()
        mine = [g for g in self.groups if agent in g[0]]
        star = [g for g in self.groups if "*" in g[0]]
        chosen = mine or star
        return ([r for g in chosen for r in g[1]], next((g[2] for g in chosen if g[2] is not None), None))

    @staticmethod
    def _matches(pattern, path):
        """Whether a path pattern matches from the start of the path: "*" any run of characters, a final
        "$" the end of the path. Linear in the pattern and path: each literal piece is found greedily."""
        anchored = pattern.endswith("$")
        parts = (pattern[:-1] if anchored else pattern).split("*")
        if not path.startswith(parts[0]):
            return False
        pos = len(parts[0])
        if len(parts) == 1:
            return not anchored or pos == len(path)
        for piece in parts[1:-1]:
            i = path.find(piece, pos)
            if i < 0:
                return False
            pos = i + len(piece)
        last = parts[-1]
        if anchored:
            return len(path) - len(last) >= pos and path.endswith(last)
        return path.find(last, pos) >= 0

    def can_fetch(self, agent, url):
        u = urllib.parse.urlparse(url)
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        rules, _ = self._group(agent)
        best = None                       # (length, allow)
        for allow, pattern in rules:
            if self._matches(pattern, path):
                cand = (len(pattern), allow)
                if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow):
                    best = cand
        return True if best is None else best[1]

    def crawl_delay(self, agent):
        return self._group(agent)[1]


class Fetcher:
    """HTTP GET/POST with a polite delay per host and a cache keyed by request.

    The cache keeps every body with the time it was fetched, so a matrix can be rebuilt offline
    from exactly the data it was computed from (--offline), and repeated runs within max_age do
    not hit the channels again."""

    # Seconds between two requests to one host. Digi-Key answers 429 to a faster pace.
    HOST_DELAY = {"www.digikey.com": 8.0}
    # A Crawl-delay above this is read as the host not wanting this client's pace: the host is not asked.
    MAX_CRAWL_DELAY = 60.0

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
        self._refused = {}      # host -> the refusal (HTTP 401/403) it answered this run
        self._robots = {}       # host -> Robots, or "all" / "none" when the file sets no rules
        self.log = []

    def _rules(self, scheme, host):
        """The host's robots.txt, read once per run (RFC 9309 §2.3.1: a 4xx answer means no rules; a 5xx
        answer or no answer means the host is treated as disallowing everything)."""
        if host not in self._robots:
            url = f"{scheme}://{host}/robots.txt"
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    self._robots[host] = Robots(r.read(Robots.MAX_BYTES).decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                self._robots[host] = "all" if 400 <= e.code < 500 else "none"
            except (urllib.error.URLError, TimeoutError, OSError):
                self._robots[host] = "none"
        return self._robots[host]

    def allowed(self, url):
        """(allowed, crawl delay in seconds or None) for one URL under its host's robots.txt."""
        u = urllib.parse.urlparse(url)
        rules = self._rules(u.scheme or "https", u.netloc)
        if rules == "all":
            return True, None
        if rules == "none":
            return False, None
        delay = rules.crawl_delay(AGENT)
        return rules.can_fetch(AGENT, url), (float(delay) if delay is not None else None)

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
        if host in self._refused:
            # The host refused automated access: it is not asked again during this run.
            raise Refused(f"{safe}: not read (refused, {self._refused[host]}, {now_iso()[:10]}); host not asked "
                          "again this run")
        if self._limited.get(host, 0) >= 2:
            # The host refused twice after backing off: stop asking it during this run.
            raise FetchError(f"{safe}: rate limited (HTTP 429), host not asked again this run")
        ok, crawl_delay = self.allowed(url)
        if ok and crawl_delay is not None and crawl_delay > self.MAX_CRAWL_DELAY:
            self.log.append({"url": safe, "error": "crawl delay over the limit"})
            raise Refused(f"{safe}: not read (robots.txt Crawl-delay {crawl_delay:g} s, over "
                          f"{self.MAX_CRAWL_DELAY:g} s, {now_iso()[:10]})")
        if not ok:
            self.log.append({"url": safe, "error": "refused by robots.txt"})
            raise Refused(f"{safe}: not read (refused by robots.txt, {now_iso()[:10]})")
        gap = max(self.HOST_DELAY.get(host, self.delay), crawl_delay or 0.0)
        wait = gap - (time.time() - self._last.get(host, 0))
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
            if err in ("HTTP 401", "HTTP 403"):
                self._refused[host] = err
                raise Refused(f"{safe}: not read (refused, {err}, {now_iso()[:10]})")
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
