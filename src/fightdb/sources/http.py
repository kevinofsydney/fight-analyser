"""The only module (with scripts/make_fixtures.py) that talks to the network."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from fightdb.config import OPENROUTER_DECISIONS_URL, get_settings

_RETRY = retry(
    reraise=True,
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
)


def make_client(
    transport: httpx.BaseTransport | None = None, timeout: float = 120.0
) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": get_settings().http_user_agent},
        follow_redirects=True,
        timeout=timeout,
        transport=transport,
    )


@_RETRY
def get_json(client: httpx.Client, url: str, params: dict[str, str] | None = None) -> Any:
    resp = client.get(url, params=params)
    resp.raise_for_status()
    return resp.json()


@_RETRY
def download(client: httpx.Client, url: str, dest: Path) -> dict[str, str | None]:
    """Download `url` to `dest`, skipping the transfer when the server says it is unchanged.

    Returns {"etag", "last_modified", "final_url", "changed"}. A sidecar `<dest>.meta.json`
    remembers the ETag between runs.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    meta_path = dest.with_suffix(dest.suffix + ".meta.json")
    meta: dict[str, str | None] = (
        json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    )
    headers = {}
    if dest.exists() and meta.get("etag"):
        headers["If-None-Match"] = str(meta["etag"])

    tmp = dest.with_suffix(dest.suffix + ".part")
    with client.stream("GET", url, headers=headers) as resp:
        if resp.status_code == 304:
            return {**meta, "changed": "false"}
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_bytes(1 << 20):
                fh.write(chunk)
        meta = {
            "etag": resp.headers.get("etag"),
            "last_modified": resp.headers.get("last-modified"),
            "final_url": str(resp.url),
        }
    tmp.replace(dest)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return {**meta, "changed": "true"}


def latest_release_tag(client: httpx.Client, repo: str) -> str | None:
    """Resolve the latest release tag from the redirect target (no API token needed)."""
    resp = client.head(f"https://github.com/{repo}/releases/latest", follow_redirects=False)
    loc = resp.headers.get("location", "")
    return loc.rsplit("/tag/", 1)[-1] if "/tag/" in loc else None


def release_asset_url(repo: str, asset: str, tag: str | None = None) -> str:
    if tag:
        return f"https://github.com/{repo}/releases/download/{tag}/{asset}"
    return f"https://github.com/{repo}/releases/latest/download/{asset}"


def upcoming_odds(client: httpx.Client, api_key: str) -> Any:
    """Fetch Australian MMA moneylines without logging the credential-bearing URL."""
    logger = logging.getLogger("httpx")
    old_level = logger.level
    logger.setLevel(logging.WARNING)
    try:
        try:
            response = client.get(
                "https://api.the-odds-api.com/v4/sports/mma_mixed_martial_arts/odds",
                params={
                    "apiKey": api_key,
                    "regions": "au",
                    "markets": "h2h",
                    "oddsFormat": "decimal",
                },
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Odds API request failed ({type(exc).__name__})") from None
    finally:
        logger.setLevel(old_level)


# Private-repo reads for expert picks. Retry only network faults: a 401/404 is a setup problem
# and should show at once, not after a minute of backoff.
_RETRY_NETWORK = retry(
    reraise=True,
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=1, max=4),
    retry=retry_if_exception_type(httpx.TransportError),
)


def _github_headers(token: str, raw: bool = False) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


@_RETRY_NETWORK
def github_dir_names(client: httpx.Client, repo: str, path: str, token: str) -> list[str]:
    """File names in a directory of a (private) GitHub repository."""
    resp = client.get(
        f"https://api.github.com/repos/{repo}/contents/{path}", headers=_github_headers(token)
    )
    resp.raise_for_status()
    return [item["name"] for item in resp.json() if item.get("type") == "file"]


@_RETRY_NETWORK
def github_file_json(client: httpx.Client, repo: str, path: str, token: str) -> Any:
    """A JSON file from a (private) GitHub repository, read raw (files up to 100 MB)."""
    resp = client.get(
        f"https://api.github.com/repos/{repo}/contents/{path}",
        headers=_github_headers(token, raw=True),
    )
    resp.raise_for_status()
    return resp.json()


class DecisionsError(RuntimeError):
    """OpenRouter refused a decisions request (after retries, for rate limits and outages)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


# Rate limits and provider outages are worth waiting out; anything else (a bad key, a malformed
# request, no credit) fails at once.
_DECISIONS_RETRY_STATUSES = {429, 500, 502, 503, 504, 524, 529}


def openrouter_decision(
    client: httpx.Client,
    api_key: str,
    body: dict[str, Any],
    *,
    url: str | None = None,
    max_retries: int = 5,
    backoff_s: float = 2.0,
) -> dict[str, Any]:
    """POST one request to OpenRouter's decisions endpoint and return the parsed answer.

    The key goes in a header only, never in a URL or an error message.
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "fight-analyser",
    }
    for attempt in range(max_retries + 1):
        try:
            resp = client.post(url or OPENROUTER_DECISIONS_URL, json=body, headers=headers)
        except httpx.TransportError as exc:
            if attempt == max_retries:
                raise DecisionsError(0, type(exc).__name__) from None
            time.sleep(backoff_s * 2**attempt)
            continue
        if resp.status_code == 200:
            return dict(resp.json())
        try:
            message = str(resp.json().get("error", {}).get("message", resp.text))
        except ValueError:
            message = resp.text
        if resp.status_code not in _DECISIONS_RETRY_STATUSES or attempt == max_retries:
            raise DecisionsError(resp.status_code, message[:300])
        time.sleep(backoff_s * 2**attempt)
    raise AssertionError("unreachable")
