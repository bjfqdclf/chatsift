"""OpenAI 兼容接口：配置读取与模型列表拉取。

只负责「配置」这一层：域名 + Key + 模型名。用标准库 ``urllib``，不引第三方
HTTP 客户端，也不把 Key 写进日志。

用途（后续）：claude / codex 各自总结完自己的当天对话后，把几份总结交给这个
模型做**跨 agent 的整体总结**。每个 agent 自己的总结仍然交给它自己。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from chatsift.config import API_BASE_URL_ENV, API_KEY_ENV, API_MODEL_ENV

DEFAULT_TIMEOUT = 20.0


class ApiError(Exception):
    """拉模型列表失败：连不上、认证失败、返回不是预期结构。"""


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
    base = normalize_base(base_url)
    if not base:
        raise ApiError("没填接口地址")
    if not (api_key or "").strip():
        raise ApiError("没填 API Key")

    url = f"{base}/models"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read()[:300].decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            detail = ""
        hint = {
            401: "（Key 不对或没权限）",
            403: "（Key 无权访问模型列表）",
            404: "（地址不对，通常是缺 /v1）",
        }.get(exc.code, "")
        raise ApiError(f"{exc.code} {exc.reason}{hint}" + (f"：{detail}" if detail else "")) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"连不上 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise ApiError(f"请求 {url} 超时") from exc

    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ApiError("返回的不是 JSON，检查地址是否指向 OpenAI 兼容的 /v1") from exc

    names = _extract_ids(payload)
    if not names:
        raise ApiError("接口返回里没有模型列表，可能不支持 /models，可手动输入模型名")
    return names
