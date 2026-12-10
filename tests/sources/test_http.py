import json

import httpx
import pytest

from fightdb.sources import http


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    for fn in (http.download, http.get_json):
        monkeypatch.setattr(fn.retry, "sleep", lambda _s: None)  # type: ignore[attr-defined]


def _client(handler):
    return http.make_client(transport=httpx.MockTransport(handler))


def test_download_saves_file_and_etag(tmp_path):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=b"hello", headers={"etag": '"v1"'})

    dest = tmp_path / "a.bin"
    with _client(handler) as c:
        meta = http.download(c, "https://example.test/a.bin", dest)
    assert dest.read_bytes() == b"hello"
    assert meta["changed"] == "true" and meta["etag"] == '"v1"'
    saved = json.loads((tmp_path / "a.bin.meta.json").read_text(encoding="utf-8"))
    assert saved["etag"] == '"v1"'
    assert seen[0].headers["user-agent"]


def test_not_modified_keeps_file(tmp_path):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.headers.get("if-none-match"))
        if req.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=b"first", headers={"etag": '"v1"'})

    dest = tmp_path / "a.bin"
    with _client(handler) as c:
        http.download(c, "https://example.test/a.bin", dest)
        meta = http.download(c, "https://example.test/a.bin", dest)
    assert calls == [None, '"v1"']
    assert meta["changed"] == "false"
    assert dest.read_bytes() == b"first"


def test_retries_server_errors(tmp_path):
    responses = iter([httpx.Response(500), httpx.Response(200, content=b"ok")])

    with _client(lambda req: next(responses)) as c:
        http.download(c, "https://example.test/a.bin", tmp_path / "a.bin")
    assert (tmp_path / "a.bin").read_bytes() == b"ok"


def test_get_json_gives_up_after_retries():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503)

    with _client(handler) as c, pytest.raises(httpx.HTTPStatusError):
        http.get_json(c, "https://example.test/x.json")
    assert len(calls) == 4


def test_latest_release_tag_from_redirect():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302, headers={"location": "https://github.com/o/r/releases/tag/db-2026-11-01"}
        )

    with _client(handler) as c:
        assert http.latest_release_tag(c, "o/r") == "db-2026-11-01"
    assert http.release_asset_url("o/r", "x.db") == (
        "https://github.com/o/r/releases/latest/download/x.db"
    )


def test_github_helpers_send_the_token_and_read_raw_json():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/contents/events"):
            return httpx.Response(
                200,
                json=[{"name": "2030-03-02_a.json", "type": "file"}, {"name": "x", "type": "dir"}],
            )
        return httpx.Response(200, json={"schema_version": 1})

    with _client(handler) as c:
        names = http.github_dir_names(c, "owner/private", "events", "tok123")
        body = http.github_file_json(c, "owner/private", "events/2030-03-02_a.json", "tok123")
    assert names == ["2030-03-02_a.json"]
    assert body == {"schema_version": 1}
    assert all(r.headers["authorization"] == "Bearer tok123" for r in seen)
    assert seen[1].headers["accept"] == "application/vnd.github.raw"


def test_github_auth_failure_is_not_retried():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(401, json={"message": "Bad credentials"})

    with _client(handler) as c, pytest.raises(httpx.HTTPStatusError):
        http.github_dir_names(c, "owner/private", "events", "bad")
    assert len(calls) == 1


def test_openrouter_decision_retries_rate_limits_and_hides_the_key():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(200, json={"answers": {}, "usage": {"cost": 0.0001}})

    with _client(handler) as c:
        out = http.openrouter_decision(c, "sk-or-secret", {"model": "m"}, backoff_s=0)
    assert out["usage"]["cost"] == 0.0001 and len(calls) == 2
    assert calls[0].headers["Authorization"] == "Bearer sk-or-secret"
    assert "secret" not in str(calls[0].url)
    assert json.loads(calls[0].content) == {"model": "m"}


def test_openrouter_decision_fails_at_once_on_a_bad_request():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(401, json={"error": {"message": "No auth credentials found"}})

    with _client(handler) as c, pytest.raises(http.DecisionsError) as err:
        http.openrouter_decision(c, "sk-or-secret", {"model": "m"}, backoff_s=0)
    assert err.value.status == 401 and len(calls) == 1
    assert "secret" not in str(err.value)
