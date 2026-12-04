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


def test_chat_url_strips_endpoint():
    assert api.chat_url("https://x/v1/chat/completions/") == "https://x/v1/chat/completions"
    assert api.chat_url("https://x/v1/models") == "https://x/v1/chat/completions"


def test_test_connection_posts_minimal_chat(monkeypatch):
    seen = {}

    def opener(request, timeout=None):
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["auth"] = request.get_header("Authorization")
        seen["body"] = json.loads(request.data)
        return _Response(json.dumps({"choices": [{"message": {"content": "pong"}}]}).encode())

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    elapsed = api.test_connection("https://x/v1/", "sk-test", "gpt-4o-mini")

    assert elapsed >= 0
    assert seen["url"] == "https://x/v1/chat/completions"
    assert seen["method"] == "POST"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"] == {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": "只回复 pong"}],
        "max_tokens": 1,
    }


def test_test_connection_retries_with_max_completion_tokens(monkeypatch):
    calls = []

    def opener(request, timeout=None):
        body = json.loads(request.data)
        calls.append(body)
        if "max_tokens" in body:
            raise urllib.error.HTTPError(
                request.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(b'{"error":"Unsupported parameter: max_tokens"}'),
            )
        return _Response(json.dumps({"choices": [{"message": {"content": "pong"}}]}).encode())

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    api.test_connection("https://x/v1", "sk-test", "o3-mini")

    assert len(calls) == 2
    assert "max_tokens" not in calls[1]
    assert calls[1]["max_completion_tokens"] == 1


def test_test_connection_requires_model():
    with pytest.raises(api.ApiError, match="模型"):
        api.test_connection("https://x/v1", "sk-test", "")


def test_test_connection_reports_http_error_with_status(monkeypatch):
    def opener(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"bad key"}')
        )

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    with pytest.raises(api.ApiError) as excinfo:
        api.test_connection("https://x/v1", "sk-bad", "m")

    assert excinfo.value.status == 401
    assert "Key" in str(excinfo.value)


def test_test_connection_rejects_payload_without_choices(monkeypatch):
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen({"message": "hi"}))

    with pytest.raises(api.ApiError, match="choices"):
        api.test_connection("https://x/v1", "sk-test", "m")


def test_test_connection_rejects_empty_choices(monkeypatch):
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen({"choices": []}))

    with pytest.raises(api.ApiError, match="没有返回任何回复"):
        api.test_connection("https://x/v1", "sk-test", "m")


def test_list_models_requires_http_scheme():
    with pytest.raises(api.ApiError, match="http"):
        api.list_models("api.openai.com/v1", "sk-test")


def test_test_connection_requires_http_scheme():
    with pytest.raises(api.ApiError, match="http"):
        api.test_connection("api.openai.com/v1", "sk-test", "m")


# ---------------------------------------------------------------------------
# chat()：通用对话调用
# ---------------------------------------------------------------------------


def test_chat_returns_content_and_sends_messages(monkeypatch):
    seen = {}

    def opener(request, timeout=None):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data)
        return _Response(json.dumps({"choices": [{"message": {"content": "  你好  "}}]}).encode())

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    text = api.chat(
        [{"role": "user", "content": "hi"}],
        base_url="https://x/v1/",
        api_key="sk-test",
        model="gpt-4o-mini",
    )

    assert text == "你好"
    assert seen["url"] == "https://x/v1/chat/completions"
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["body"]["model"] == "gpt-4o-mini"
    assert "response_format" not in seen["body"]


def test_chat_json_mode_sets_response_format(monkeypatch):
    seen = {}

    def opener(request, timeout=None):
        seen["body"] = json.loads(request.data)
        return _Response(json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode())

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    api.chat(
        [{"role": "user", "content": "hi"}],
        base_url="https://x/v1",
        api_key="sk-test",
        model="m",
        json_mode=True,
    )

    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_chat_joins_content_parts(monkeypatch):
    payload = {
        "choices": [
            {"message": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}}
        ]
    }
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen(payload))

    text = api.chat([{"role": "user", "content": "hi"}], base_url="https://x/v1", api_key="k", model="m")
    assert text == "ab"


def test_chat_reports_reasoning_only(monkeypatch):
    payload = {"choices": [{"message": {"content": "", "reasoning_content": "thinking"}}]}
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen(payload))

    with pytest.raises(api.ApiError, match="reasoning_content"):
        api.chat([{"role": "user", "content": "hi"}], base_url="https://x/v1", api_key="k", model="m")


def test_chat_rejects_empty_choices(monkeypatch):
    monkeypatch.setattr(api.urllib.request, "urlopen", _fake_urlopen({"choices": []}))

    with pytest.raises(api.ApiError, match="choices"):
        api.chat([{"role": "user", "content": "hi"}], base_url="https://x/v1", api_key="k", model="m")


def test_chat_requires_messages():
    with pytest.raises(api.ApiError, match="messages"):
        api.chat([], base_url="https://x/v1", api_key="k", model="m")
