"""Bounded official GitHub reads shared through the configured public cache."""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone

from .landing_github import REPOSITORIES, repository_cards, validate_repository
from .refresh_landing_github import _NoRedirect

CACHE_KEY = "landing:github-counts:v1"
LAST_GOOD_KEY = CACHE_KEY + ":last-good"
LOCK_KEY = CACHE_KEY + ":refresh-lock"
CACHE_SECONDS = 300
ORG_URL = "https://api.github.com/orgs/scitex-ai/repos"


def fetch_official_counts() -> dict:
    """Read at most three fixed public listing pages; never follow Link URLs."""
    opener = urllib.request.build_opener(_NoRedirect())
    deadline = time.monotonic() + 8
    records = {}
    for page in range(1, 4):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("GitHub catalog budget exhausted")
        request = urllib.request.Request(
            f"{ORG_URL}?type=public&per_page=100&sort=full_name&direction=asc&page={page}",
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "SciTeX-public-counts",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with opener.open(request, timeout=min(2.5, remaining)) as response:
            chunks = []
            size = 0
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("GitHub catalog body budget exhausted")
                chunk = response.read1(min(65536, 2_000_001 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > 2_000_000:
                    raise ValueError("GitHub page exceeds size bound")
                chunks.append(chunk)
            raw = b"".join(chunks)
            rows = json.loads(raw)
            more = 'rel="next"' in response.headers.get("Link", "")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Invalid GitHub listing")
        for row in rows:
            name = row.get("name") if isinstance(row, dict) else None
            if name in REPOSITORIES:
                if name in records:
                    raise ValueError("Duplicate catalog repository")
                verified = validate_repository(name, row)
                records[name] = {
                    key: verified[key] for key in ("available", "stars", "forks")
                }
        if len(records) == len(REPOSITORIES):
            return {
                "status": "fresh",
                "repositories": records,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
        if not more:
            break
    raise ValueError("Official catalog is incomplete")


def bootstrap_counts() -> dict:
    """Use source data only when no live last-good result exists."""
    data = repository_cards()
    return {
        "status": "snapshot",
        "fetched_at": data["checked_at"],
        "repositories": {
            row["name"]: {key: row[key] for key in ("available", "stars", "forks")}
            for group in data["groups"]
            for row in group["cards"]
        },
    }


def counts_cache(*, shared=False):
    """Only a cross-process cache lets a scheduled worker warm the web tier."""
    from django.core.cache import caches

    backend = caches["default"]
    module = backend.__class__.__module__
    if module in {"django.core.cache.backends.redis", "django_redis.cache"}:
        return backend
    if not shared and module == "django.core.cache.backends.locmem":
        return backend
    return None


def landing_cards(cache) -> dict:
    """Render the newest verified counts without making a GitHub request."""
    data = repository_cards()
    stamp = datetime.fromisoformat(data["checked_at"]) if data["checked_at"] else None
    if stamp:
        data["checked_ms"] = int(stamp.timestamp() * 1000)
    if cache is None:
        return data
    try:
        live = cache.get(LAST_GOOD_KEY)
    except Exception:
        return data
    if not isinstance(live, dict) or live.get("status") != "fresh":
        return data
    try:
        fetched = datetime.fromisoformat(live["fetched_at"])
    except (KeyError, TypeError, ValueError):
        return data
    if fetched.tzinfo is None or (stamp and fetched <= stamp):
        return data
    rows = live.get("repositories")
    if not isinstance(rows, dict):
        return data
    for name in REPOSITORIES:
        row = rows.get(name)
        if not isinstance(row, dict) or row.get("available") is not True:
            return data
        if not all(type(row.get(k)) is int and row[k] >= 0 for k in ("stars", "forks")):
            return data
    for group in data["groups"]:
        for card in group["cards"]:
            row = rows[card["name"]]
            card.update(available=True, stars=row["stars"], forks=row["forks"])
    data["checked_at"] = live["fetched_at"]
    data["checked_ms"] = int(fetched.timestamp() * 1000)
    return data


def cached_counts(cache, *, fetcher=None) -> dict:
    """One refresh per five-minute cache window, including failed attempts.

    The add-only lease deliberately expires naturally: deleting a lock after a
    paused worker resumes could otherwise delete a newer worker's lease.
    Cache errors refuse upstream traffic and return source fallback instead.
    """
    fallback = bootstrap_counts()
    try:
        cached = cache.get(CACHE_KEY)
        if cached is not None:
            return cached
        last = cache.get(LAST_GOOD_KEY)
        if last is not None:
            fallback = {**last, "status": "stale"}
        if not cache.add(LOCK_KEY, True, timeout=CACHE_SECONDS):
            return fallback
    except Exception:
        return fallback
    try:
        result = (fetcher or fetch_official_counts)()
    except (OSError, ValueError):
        result = fallback
    try:
        if result["status"] == "fresh":
            cache.set(LAST_GOOD_KEY, result, timeout=30 * 86400)
        cache.set(CACHE_KEY, result, timeout=CACHE_SECONDS)
    except Exception:
        pass  # Serve the verified public result even if the cache becomes unavailable.
    return result
