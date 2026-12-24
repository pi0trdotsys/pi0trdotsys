"""Small GitHub REST client shared by the README builders.

What it adds over a bare urlopen:
  * a request counter ("API requests: N" at the end of a run),
  * proper rate-limit detection (HTTP 403/429 with X-RateLimit-Remaining: 0, Retry-After or a "rate limit" body):
    the first hit stops all further requests of the run (RateLimited), instead of burning the rest of the budget,
  * a reserve: when X-RateLimit-Remaining drops below MIN_REMAINING the client stops as well, so the scheduled run
    and the other workflows of the repo (they share one GITHUB_TOKEN budget) are not starved,
  * a failure counter so a caller can tell "a flaky call" from "the API is mostly unavailable",
  * KeyedCache: slow-changing answers (workflow files, languages, my commits) kept in data/api-cache.json and keyed by the
    repo's pushed_at, so an unchanged repo costs no request at all.

Standard library only.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
MIN_REMAINING = 100  # stop sending requests below this many left in the window (shared by every run of the repo)
RETRY_AFTER_MAX = 20  # seconds: a short Retry-After is waited out once, a longer one ends the run
MAX_FAILURES = 3  # fewer failed calls than this are always tolerated
MAX_FAILURE_RATIO = 0.05  # ... and so is up to this share of all calls
CACHE_FILE = "data/api-cache.json"
MISS = object()


class RateLimited(Exception):
    """The API refuses (or is about to refuse) further requests: stop, do not retry."""


class ResourceLimited(Exception):
    """A rate-limit bucket other than core (search: 30 a minute) is exhausted. Only what depends on it is degraded, not the run."""


CORE_RESOURCES = {"core", "integration_installation"}  # what the budget reserve is measured against


def resource_of(path: str, headers=None) -> str:
    """The rate-limit bucket of an answer: X-RateLimit-Resource when present, else guessed from the path."""
    named = str((headers or {}).get("X-RateLimit-Resource", "")).strip().lower()
    if named:
        return "core" if named in CORE_RESOURCES else named
    if path.startswith("/search/"):
        return "search"
    return "graphql" if path.startswith("/graphql") else "core"


def is_rate_limit(code: int, headers, body: str = "") -> bool:
    """True when a 403/429 answer means rate limiting (primary or secondary), not a permission problem."""
    if code == 429:
        return True
    if code != 403:
        return False
    if str(headers.get("X-RateLimit-Remaining", "")).strip() == "0" or headers.get("Retry-After"):
        return True
    return "rate limit" in body.lower()


class Api:
    def __init__(self, token: str | None, sleep=time.sleep, clock=time.time, lite: bool = False, min_remaining: int = MIN_REMAINING):
        self.token = token
        self.sleep = sleep
        self.clock = clock
        self.lite = lite  # validation run: slow data comes from the cache only, never from the network
        self.min_remaining = min_remaining
        self.cache: dict[str, object] = {}
        self.requests = 0
        self.failures = 0
        self.remaining: int | None = None
        self.limited: str | None = None  # reason once the run must stop (core budget gone)
        self.resource_limited: dict[str, str] = {}  # other buckets (search ...) that ran dry: their reason
        self.resource_remaining: dict[str, int] = {}
        self.lock = threading.Lock()

    # -- plumbing ----------------------------------------------------------
    def _request(self, path: str, accept: str):
        req = urllib.request.Request(API + path, headers={"Accept": accept, "User-Agent": "profile-readme-builder"})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        return req

    def _open(self, path: str, accept: str = "application/vnd.github+json"):
        """The response body (bytes). Raises RateLimited, or the original urllib error for any other failure."""
        retried = False
        while True:
            resource = resource_of(path)
            with self.lock:
                if resource != "core" and resource in self.resource_limited:
                    raise ResourceLimited(self.resource_limited[resource])
                if self.limited:
                    raise RateLimited(self.limited)
                self.requests += 1
            try:
                with urllib.request.urlopen(self._request(path, accept), timeout=30) as resp:
                    self._note_remaining(resource_of(path, resp.headers), resp.headers.get("X-RateLimit-Remaining"))
                    return resp.read()
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")[:500]
                except Exception:  # noqa: BLE001 - the body is only a hint
                    pass
                if is_rate_limit(exc.code, exc.headers or {}, body):
                    resource = resource_of(path, exc.headers or {})
                    wait = _retry_after(exc.headers)
                    if wait is None and resource != "core":  # the search window is a minute: wait for its reset when that is short
                        wait = _until_reset(exc.headers, self.clock)
                    if not retried and wait is not None and wait <= RETRY_AFTER_MAX:
                        retried = True
                        self.sleep(wait)
                        continue
                    if resource != "core":  # search and friends: degrade what needs them, the core budget is fine
                        reason = f"{resource} rate limit reached on {path.split('?')[0]} (HTTP {exc.code})"
                        with self.lock:
                            self.resource_limited[resource] = reason
                        raise ResourceLimited(reason) from exc
                    reason = f"rate limited on {path.split('?')[0]} (HTTP {exc.code}, remaining {exc.headers.get('X-RateLimit-Remaining', '?') if exc.headers else '?'})"
                    with self.lock:
                        self.limited = reason
                    raise RateLimited(reason) from exc
                if exc.code != 404:  # "not found" is an answer, not a failure
                    with self.lock:
                        self.failures += 1
                raise
            except (urllib.error.URLError, TimeoutError, OSError):
                with self.lock:
                    self.failures += 1
                raise

    def _note_remaining(self, resource: str, value) -> None:
        try:
            remaining = int(value)
        except (TypeError, ValueError):
            return
        with self.lock:
            if resource != "core":  # a search answer says 29 of 30 a minute: that says nothing about the core budget
                self.resource_remaining[resource] = remaining
                if remaining <= 0:
                    self.resource_limited.setdefault(resource, f"{resource} rate limit used up")
                return
            self.remaining = remaining
            if remaining < self.min_remaining and not self.limited:
                self.limited = f"only {remaining} requests left in the rate-limit window (reserve {self.min_remaining})"

    # -- public API --------------------------------------------------------
    def get(self, path: str):
        if path in self.cache:
            return self.cache[path]
        self.cache[path] = json.loads(self._open(path))
        return self.cache[path]

    def get_raw(self, path: str) -> str | None:
        """File content via the contents API; None when the file does not exist (a normal answer here, so no warning)."""
        try:
            return self._open(path, "application/vnd.github.raw").decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                print(f"::warning::{path}: {exc}", file=sys.stderr)
            return None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"::warning::{path}: {exc}", file=sys.stderr)
            return None

    def try_get(self, path: str, default=None):
        try:
            return self.get(path)
        except RateLimited:
            raise
        except ResourceLimited as exc:  # search is dry: this one answer is missing, the caller sees default and api.resource_limited
            print(f"::warning::{path.split('?')[0]}: {exc}", file=sys.stderr)
            return default
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:  # one flaky call must not break the build
            print(f"::warning::{path}: {exc}", file=sys.stderr)
            return default

    def rate_limit_remaining(self) -> int | None:
        """Calls left in the window, or None when unknown. GET /rate_limit does not count against the limit (and is not counted here)."""
        try:
            with urllib.request.urlopen(self._request("/rate_limit", "application/vnd.github+json"), timeout=15) as resp:
                core = json.load(resp)["resources"]["core"]  # the core bucket only: search has its own limit (30 a minute)
            self.remaining = int(core["remaining"])
        except Exception as exc:  # noqa: BLE001 - an unknown budget must never stop a build
            print(f"::notice::rate limit unknown: {exc}", file=sys.stderr)
            return None
        return self.remaining

    def too_many_failures(self) -> bool:
        return self.failures >= MAX_FAILURES and self.failures > MAX_FAILURE_RATIO * self.requests

    def degraded_reason(self) -> str | None:
        if self.limited:
            return self.limited
        if self.too_many_failures():
            return f"{self.failures} of {self.requests} API requests failed"
        return None

    def summary(self) -> str:
        left = f", rate limit remaining {self.remaining}" if self.remaining is not None else ""
        return f"API requests: {self.requests} ({self.failures} failed{left})"

    def cached(self, cache: "KeyedCache | None", ns: str, key: str, stamp: str | None, fetch, default=None, reuse=None):
        """fetch() unless the cache already holds an answer for this stamp (a repo's pushed_at).

        An answer produced while any request failed is not stored. In lite mode a miss is not fetched at all.
        reuse(value) says whether a stored answer may be used again; without it every one may. Lite mode uses any."""
        if cache is not None and stamp:
            hit = cache.get(ns, key, stamp)
            if hit is not MISS and (self.lite or reuse is None or reuse(hit)):
                return hit
        if self.lite:
            return default
        before = self.failures
        value = fetch()
        if cache is not None and stamp and self.failures == before and not self.limited:
            cache.put(ns, key, stamp, value)
        return value


def _until_reset(headers, clock) -> float | None:
    try:
        return max(float(headers.get("X-RateLimit-Reset")) - clock(), 0.0) + 1 if headers else None
    except (TypeError, ValueError):
        return None


def _retry_after(headers) -> float | None:
    try:
        return float(headers.get("Retry-After")) if headers else None
    except (TypeError, ValueError):
        return None


def render_cache(data: dict) -> str:
    """One line per cached entry (compact JSON), so a change to one repo is a one-line diff."""
    compact = lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)  # noqa: E731
    blocks = []
    for ns in sorted(data):
        rows = ",\n".join(f"  {compact(k)}: {compact(data[ns][k])}" for k in sorted(data[ns]))
        blocks.append(f" {compact(ns)}: {{\n{rows}\n }}")
    return "{\n" + ",\n".join(blocks) + "\n}\n" if blocks else "{}\n"


class KeyedCache:
    """{namespace: {key: {"stamp": ..., "value": ...}}} in one JSON file. An entry is valid while its stamp is unchanged."""

    def __init__(self, path: Path):
        self.path = path
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError):
            raw = {}
        self.data: dict[str, dict] = raw if isinstance(raw, dict) else {}
        self.original = json.dumps(self.data, sort_keys=True)
        self.touched: set[tuple[str, str]] = set()

    def get(self, ns: str, key: str, stamp: str):
        entry = self.data.get(ns, {}).get(key)
        if isinstance(entry, dict) and entry.get("stamp") == stamp and "value" in entry:
            self.touched.add((ns, key))
            return entry["value"]
        return MISS

    def put(self, ns: str, key: str, stamp: str, value) -> None:
        self.data.setdefault(ns, {})[key] = {"stamp": stamp, "value": value}
        self.touched.add((ns, key))

    def dump(self, prune: bool = False) -> str:
        data = self.data
        if prune:  # forget what this run did not look at (a deleted repo, a removed screenshot), in the namespaces it used
            used = {ns for ns, _ in self.touched}
            data = {ns: {k: v for k, v in entries.items() if ns not in used or (ns, k) in self.touched} for ns, entries in self.data.items()}
            data = {ns: entries for ns, entries in data.items() if entries}
        return render_cache(data)

    def save(self, prune: bool = True) -> bool:
        """Write the file when its content changed; True if written."""
        text = self.dump(prune)
        if json.loads(text) == json.loads(self.original):
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(text.encode("utf-8"))
        return True
