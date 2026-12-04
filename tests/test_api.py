"""OpenAI 兼容接口配置层测试：地址归一化、Key 掩码、模型列表拉取。

不碰真实网络：``urllib.request.urlopen`` 一律换成本地假响应。
"""

import io
import json
import urllib.error

import pytest

from chatsift import api


class _Response:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(payload: object):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")

    def opener(request, timeout=None):
        assert request.get_header("Authorization").startswith("Bearer ")
        return _Response(body)

    return opener


def test_normalize_base_strips_endpoints_and_slash():
    assert api.normalize_base("https://x/v1/") == "https://x/v1"
    assert api.normalize_base("https://x/v1/models") == "https://x/v1"
    assert api.normalize_base("https://x/v1/chat/completions") == "https://x/v1"
    assert api.normalize_base("  https://x/v1/chat  ") == "https://x/v1"
    assert api.normalize_base("") == ""


def test_models_url_uses_normalized_base():
    assert api.models_url("https://x/v1/chat/completions") == "https://x/v1/models"


def test_mask_key_keeps_head_and_tail():
    assert api.mask_key("sk-1234567890abcd") == "sk-…abcd"
    assert api.mask_key("12345678") == "••••••••"
    assert api.mask_key("") == ""


def test_current_reads_environment(monkeypatch):
    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk-x")
    monkeypatch.setenv("SIFT_API_MODEL", "gpt-4o-mini")

    assert api.current() == {
        "base_url": "https://x/v1",
        "api_key": "sk-x",
        "model": "gpt-4o-mini",
    }
    assert api.is_configured() is True


def test_current_reports_incomplete(monkeypatch):
    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.delenv("SIFT_API_KEY", raising=False)
    monkeypatch.delenv("SIFT_API_MODEL", raising=False)

    assert api.is_configured() is False


def test_list_models_reads_openai_shape(monkeypatch):
    monkeypatch.setattr(
        api.urllib.request,
        "urlopen",
        _fake_urlopen({"data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}]}),
    )

    names = api.list_models("https://x/v1", "sk-test")

    assert names == ["gpt-4o", "gpt-4o-mini"]


def test_list_models_accepts_other_shapes(monkeypatch):
    monkeypatch.setattr(
        api.urllib.request,
        "urlopen",
        _fake_urlopen({"models": [{"name": "qwen-max"}, "qwen-plus"]}),
    )

    assert api.list_models("https://x/v1", "sk-test") == ["qwen-max", "qwen-plus"]


def test_list_models_requires_base_and_key():
    with pytest.raises(api.ApiError, match="地址"):
        api.list_models("", "sk-test")
    with pytest.raises(api.ApiError, match="Key"):
        api.list_models("https://x/v1", "")


def test_list_models_explains_401(monkeypatch):
    def boom(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"bad key"}')
        )

    monkeypatch.setattr(api.urllib.request, "urlopen", boom)

    with pytest.raises(api.ApiError) as excinfo:
        api.list_models("https://x/v1", "sk-bad")

    assert "401" in str(excinfo.value)
    assert "Key" in str(excinfo.value)


def test_list_models_reports_network_error(monkeypatch):
    def boom(request, timeout=None):
        raise urllib.error.URLError("dns fail")

    monkeypatch.setattr(api.urllib.request, "urlopen", boom)

    with pytest.raises(api.ApiError, match="连不上"):
        api.list_models("https://x/v1", "sk-test")


def test_list_models_rejects_non_json(monkeypatch):
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen(b"<html>"))

    with pytest.raises(api.ApiError, match="JSON"):
        api.list_models("https://x/v1", "sk-test")


def test_list_models_rejects_empty_list(monkeypatch):
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen({"data": []}))

    with pytest.raises(api.ApiError, match="模型名"):
        api.list_models("https://x/v1", "sk-test")


def test_list_models_against_local_server():
    """走一遍真实 HTTP：确认路径是 /v1/models、带 Bearer 头。"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    seen: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen["path"] = self.path
            seen["auth"] = self.headers.get("Authorization", "")
            body = json.dumps({"data": [{"id": "m1"}, {"id": "m2"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        names = api.list_models(f"http://127.0.0.1:{server.server_port}/v1/", "sk-test")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert names == ["m1", "m2"]
    assert seen == {"path": "/v1/models", "auth": "Bearer sk-test"}
