"""OpenAI 兼容接口：配置读取、模型列表拉取与连通性测试。

只负责「配置」这一层：域名 + Key + 模型名。用标准库 ``urllib``，不引第三方
HTTP 客户端，也不把 Key 写进日志。

用途（后续）：claude / codex 各自总结完自己的当天对话后，把几份总结交给这个
模型做**跨 agent 的整体总结**。每个 agent 自己的总结仍然交给它自己。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from chatsift.config import API_BASE_URL_ENV, API_KEY_ENV, API_MODEL_ENV

DEFAULT_TIMEOUT = 20.0


class ApiError(Exception):
    """接口调用失败：连不上、认证失败、返回不是预期结构。

    ``status`` 是 HTTP 状态码（连不上之类没有状态码时为 None），调用方据此
    决定要不要换参数重试。
    """

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


def normalize_base(url: str) -> str:
    """把用户填的地址收拾成「不含 /models、/chat/completions、末尾斜杠」的基址。

    允许直接粘贴 ``https://host/v1/chat/completions`` 或 ``.../v1/models``。
    """
    base = (url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/chat", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base.rstrip("/")


def models_url(base_url: str) -> str:
    return f"{normalize_base(base_url)}/models"


def chat_url(base_url: str) -> str:
    return f"{normalize_base(base_url)}/chat/completions"


def _base_or_error(url: str) -> str:
    """归一化基址并检查协议，避免 urllib 抛 ``unknown url type``。"""
    base = normalize_base(url)
    if not base:
        raise ApiError("没填接口地址")
    if not base.lower().startswith(("http://", "https://")):
        raise ApiError(f"接口地址要以 http:// 或 https:// 开头：{base}")
    return base


def mask_key(key: str) -> str:
    """只露头尾：``sk-…a1b2``，避免把 Key 打在屏幕上。"""
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * len(key)
    return f"{key[:3]}…{key[-4:]}"


def current() -> dict[str, str]:
    """当前配置（未设置的项为空串）。"""
    return {
        "base_url": os.getenv(API_BASE_URL_ENV, "").strip(),
        "api_key": os.getenv(API_KEY_ENV, "").strip(),
        "model": os.getenv(API_MODEL_ENV, "").strip(),
    }


def is_configured() -> bool:
    info = current()
    return all(info.values())


def _http_error(url: str, exc: urllib.error.HTTPError) -> ApiError:
    """把 HTTP 状态码翻成一句人话，附上一小段响应体。"""
    detail = ""
    try:
        detail = exc.read()[:300].decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        detail = ""

    if exc.code == 401:
        hint = "（Key 不对或没权限）"
    elif exc.code == 403:
        hint = "（Key 无权访问该接口）"
    elif exc.code == 404:
        hint = "（地址不对，通常是缺 /v1；也可能是模型名不存在）"
    elif exc.code == 429:
        hint = "（请求太频繁，被限流了）"
    elif exc.code >= 500:
        hint = "（服务端出错，稍后再试）"
    else:
        hint = ""

    message = f"{exc.code} {exc.reason}{hint}"
    if detail:
        message += f"：{detail}"
    return ApiError(message, status=exc.code)


def _read(request: urllib.request.Request, *, timeout: float, url: str) -> bytes:
    """发请求并读完整响应，网络错误统一转成 ``ApiError``。"""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise _http_error(url, exc) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"连不上 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise ApiError(f"请求 {url} 超时") from exc
    except ValueError as exc:
        raise ApiError(f"接口地址无效：{url}") from exc


def _parse_json(raw: bytes) -> object:
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ApiError("返回的不是 JSON，检查地址是否指向 OpenAI 兼容的 /v1") from exc


def _extract_ids(payload: object) -> list[str]:
    """从各家五花八门的 /models 返回里掏出模型名。"""
    items: list = []
    if isinstance(payload, dict):
        for key in ("data", "models", "result"):
            value = payload.get(key)
            if isinstance(value, list):
                items = value
                break
    elif isinstance(payload, list):
        items = payload

    names: list[str] = []
    for item in items:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            for key in ("id", "name", "model"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    names.append(value.strip())
                    break
    return sorted(set(names))


def list_models(base_url: str, api_key: str, *, timeout: float = DEFAULT_TIMEOUT) -> list[str]:
    """``GET {base}/models``，返回排好序的模型名。

    失败一律抛 ``ApiError``（附上状态码与一小段响应体），调用方负责提示用户。
    """
    base = _base_or_error(base_url)
    if not (api_key or "").strip():
        raise ApiError("没填 API Key")

    url = models_url(base)
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Accept": "application/json",
        },
    )
    payload = _parse_json(_read(request, timeout=timeout, url=url))

    names = _extract_ids(payload)
    if not names:
        raise ApiError("接口返回里没有模型列表，可能不支持 /models，可手动输入模型名")
    return names


def _chat_request(
    url: str,
    api_key: str,
    model: str,
    token_key: str,
    timeout: float,
) -> object:
    """发一次最小的对话请求，返回解析后的 JSON。"""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "只回复 pong"}],
        token_key: 1,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    return _parse_json(_read(request, timeout=timeout, url=url))


DEFAULT_CHAT_TIMEOUT = 300.0


def _extract_content(payload: object) -> str:
    """从对话接口的返回里取出助手正文；兼容 content 为字符串数组的情况。"""
    if not isinstance(payload, dict):
        raise ApiError("对话接口返回的不是 JSON 对象")

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        detail = payload.get("error")
        suffix = f"：{detail}" if detail else ""
        raise ApiError(f"返回里没有 choices{suffix}，确认地址指向 OpenAI 兼容的对话接口")

    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    if not isinstance(message, dict):
        raise ApiError("choices[0] 里没有 message")

    content = message.get("content")
    if isinstance(content, list):
        parts = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        ]
        content = "".join(parts)

    if isinstance(content, str) and content.strip():
        return content.strip()

    reasoning = message.get("reasoning_content")
    if isinstance(reasoning, str) and reasoning.strip():
        raise ApiError("模型只返回了 reasoning_content，没有正文；换一个非推理模型或关闭思考模式")
    raise ApiError("模型返回了空内容")


def chat(
    messages: list[dict],
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    json_mode: bool = False,
    timeout: float = DEFAULT_CHAT_TIMEOUT,
) -> str:
    """调用 OpenAI 兼容的对话接口，返回助手正文。

    配置项缺省从 ``current()`` 读取（即 ``sift model`` 保存的那三项）。
    出错统一抛 ``ApiError``，信息里不会带出 Key。
    """
    info = current()
    base = _base_or_error(base_url or info["base_url"])
    key = (api_key or info["api_key"]).strip()
    chosen = (model or info["model"]).strip()
    if not key:
        raise ApiError("没填 API Key，先运行 sift model set")
    if not chosen:
        raise ApiError("还没选模型，先运行 sift model set")
    if not messages:
        raise ApiError("messages 不能为空")

    url = chat_url(base)
    body: dict = {
        "model": chosen,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens:
        body["max_tokens"] = max_tokens
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    payload = _parse_json(_read(request, timeout=timeout, url=url))
    return _extract_content(payload)


def test_connection(
    base_url: str,
    api_key: str,
    model: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
) -> float:
    """真的调一次对话接口，通了返回耗时（秒），失败抛 ``ApiError``。

    用 ``max_tokens: 1`` 把开销压到最小；部分推理模型只认
    ``max_completion_tokens``，遇到 400 会自动换参数重试一次。
    """
    base = _base_or_error(base_url)
    api_key = (api_key or "").strip()
    model = (model or "").strip()
    if not api_key:
        raise ApiError("没填 API Key")
    if not model:
        raise ApiError("还没选模型")

    url = chat_url(base)
    started = time.monotonic()
    payload: object = None
    for token_key in ("max_tokens", "max_completion_tokens"):
        try:
            payload = _chat_request(url, api_key, model, token_key, timeout)
            break
        except ApiError as exc:
            # 推理模型不认 max_tokens：换 max_completion_tokens 再来一次
            if token_key == "max_tokens" and exc.status in (400, 422) and "max_tokens" in str(exc):
                continue
            raise

    if not isinstance(payload, dict) or not isinstance(payload.get("choices"), list):
        detail = payload.get("error") if isinstance(payload, dict) else None
        suffix = f"：{detail}" if detail else ""
        raise ApiError(f"返回里没有 choices{suffix}，确认地址指向 OpenAI 兼容的对话接口")
    if not payload["choices"]:
        detail = payload.get("error")
        suffix = f"：{detail}" if detail else ""
        raise ApiError(f"接口没有返回任何回复{suffix}")
    return time.monotonic() - started
