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
from collections.abc import Callable

from chatsift import usage_log
from chatsift.config import API_BASE_URL_ENV, API_KEY_ENV, API_MODEL_ENV

DEFAULT_TIMEOUT = 20.0

#: 流式进度回调：``(已收正文字符数, 已收思考字符数)``。
ProgressFn = Callable[[int, int], None]


class ApiError(Exception):
    """接口调用失败：连不上、认证失败、返回不是预期结构。

    ``status`` 是 HTTP 状态码（连不上之类没有状态码时为 None），调用方据此
    决定要不要换参数重试。
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        reasoning_only: bool = False,
    ):
        super().__init__(message)
        self.status = status
        # 推理模型只返回了 reasoning_content、没有正文；chat() 据此自动重试。
        self.reasoning_only = reasoning_only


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
        finish_reason = first.get("finish_reason") if isinstance(first, dict) else None
        raise _reasoning_only_error(
            len(reasoning.strip()),
            finish_reason if isinstance(finish_reason, str) else None,
        )
    raise ApiError("模型返回了空内容")


def _reasoning_only_error(thinking_chars: int, finish_reason: str | None = None) -> ApiError:
    """推理模型只给了思考过程、没有正文；带上诊断信息方便判断是否被截断。"""
    if finish_reason:
        message = (
            f"模型只返回了 reasoning_content（思考 {thinking_chars} 字，"
            f"finish_reason={finish_reason}），没有正文；换一个非推理模型或关闭思考模式"
        )
    else:
        message = "模型只返回了 reasoning_content，没有正文；换一个非推理模型或关闭思考模式"
    return ApiError(message, reasoning_only=True)


def _iter_lines(response):
    """逐行读响应体；只实现了 ``read()`` 的假响应（测试用）退化成一次读完。"""
    if hasattr(response, "__iter__"):
        yield from response
        return
    yield from response.read().splitlines()


def _delta_text(delta: object, key: str) -> str:
    """从流式 ``delta[key]`` 取正文；兼容 content 为 text 片段数组的情况。"""
    if not isinstance(delta, dict):
        return ""
    value = delta.get(key)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            item.get("text", "")
            for item in value
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        )
    return ""


def _extract_usage(payload: object) -> dict | None:
    """从响应帧里取 usage（兼容 prompt/completion 与 input/output 命名）。"""
    if not isinstance(payload, dict):
        return None
    raw = payload.get("usage")
    if not isinstance(raw, dict):
        return None
    prompt = completion = total = None

    def number(*keys: str) -> int | None:
        for key in keys:
            value = raw.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and value >= 0:
                return int(value)
        return None

    prompt = number("prompt_tokens", "input_tokens")
    completion = number("completion_tokens", "output_tokens")
    total = number("total_tokens")
    if prompt is None and completion is None and total is None:
        return None
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


def _sse_error(payload: object) -> ApiError | None:
    """流里夹带的错误帧，例如 ``data: {"error": {...}}``。"""
    if isinstance(payload, dict) and payload.get("error"):
        return ApiError(f"接口返回错误：{payload['error']}")
    return None


def _read_completion(
    response,
    url: str,
    on_progress: ProgressFn | None = None,
    *,
    usage_sink: dict | None = None,
) -> str:  # noqa: ARG001
    """读一次对话响应，返回正文。

    默认按 SSE 流式读：边收边拼，服务端一直有数据回来，就不会出现「整段生成
    时间都压在单次读等待上」的超时。少数服务端不认 ``stream``、直接回一个完整
    JSON，这种也照收（攒完整体再解析）。

    ``on_progress(正文, 思考)`` 每收到一帧报一次已收字数，给界面显示进度用。
    ``usage_sink`` 收到 usage 帧时原地更新（最后一帧的 usage 生效）。
    """
    streamed = False
    parts: list[str] = []
    reasoning: list[str] = []
    plain: list[str] = []
    content_chars = 0
    thinking_chars = 0
    finish_reason: str | None = None

    for raw in _iter_lines(response):
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.strip()
        if not line:
            continue

        if not line.startswith(("data:", "event:", ":")):
            if streamed:
                continue  # 流里的 event 名 / 注释行，忽略
            plain.append(line)  # 不是 SSE：先攒着，循环结束后整体按 JSON 解析
            continue

        if line.startswith(("event:", ":")):
            continue

        streamed = True
        data = line[len("data:") :].strip()
        if data == "[DONE]":
            break
        if not data:
            continue
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            continue

        error = _sse_error(payload)
        if error:
            raise error

        # usage 帧可能没有 choices（OpenAI 的最后一帧就是 choices: []），先收再判空
        found = _extract_usage(payload)
        if found is not None and usage_sink is not None:
            usage_sink.clear()
            usage_sink.update(found)

        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            continue
        first = choices[0] if isinstance(choices[0], dict) else {}
        if isinstance(first.get("finish_reason"), str) and first["finish_reason"]:
            finish_reason = first["finish_reason"]
        delta = first.get("delta")
        piece = _delta_text(delta, "content")
        thought = _delta_text(delta, "reasoning_content")
        if not delta:
            # 少数服务端只在最后一帧给完整 message
            piece = _delta_text(first.get("message"), "content")
        if piece:
            parts.append(piece)
            content_chars += len(piece)
        if thought:
            reasoning.append(thought)
            thinking_chars += len(thought)
        if (piece or thought) and on_progress:
            on_progress(content_chars, thinking_chars)
        # finish_reason 之后可能还有带 usage 的一帧，不提前 break

    if not streamed:
        payload = _parse_json("\n".join(plain).encode("utf-8"))
        found = _extract_usage(payload)
        if found is not None and usage_sink is not None:
            usage_sink.clear()
            usage_sink.update(found)
        return _extract_content(payload)

    content = "".join(parts).strip()
    if content:
        return content
    if "".join(reasoning).strip():
        raise _reasoning_only_error(thinking_chars, finish_reason)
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
    on_progress: ProgressFn | None = None,
    operation: str | None = None,
) -> str:
    """调用 OpenAI 兼容的对话接口，返回助手正文。

    配置项缺省从 ``current()`` 读取（即 ``sift model`` 保存的那三项）。
    出错统一抛 ``ApiError``，信息里不会带出 Key。
    ``on_progress(正文, 思考)`` 可选，流式收帧时报已收字数，供界面显示进度。
    ``operation`` 可选，传入时把本次调用的模型与 token 用量写入本地账本
    （只记元数据，不记正文与 Key）。

    请求默认走流式（``stream: true``）：``timeout`` 因此变成本意上的「多久没
    收到新数据算卡死」，而不是整段生成的总额度。推理模型一次要想三五分钟时，
    非流式会把整段时间压在单次读等待里，到点必超时。服务端不认 ``stream`` 时
    自动退回非流式（旧的整段 JSON）重试一次；不认 ``stream_options`` 时去掉该
    参数重试，不把这种兼容重试当成失败记录。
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
        "stream": True,
    }
    if max_tokens:
        body["max_tokens"] = max_tokens
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    stream = True
    include_stream_usage = True
    usage: dict = {}
    started = time.monotonic()

    def send(payload: dict) -> str:
        nonlocal stream, include_stream_usage
        while True:
            body_to_send = dict(payload)
            body_to_send["stream"] = stream
            if stream and include_stream_usage:
                body_to_send["stream_options"] = {"include_usage": True}
            else:
                body_to_send.pop("stream_options", None)
            request = urllib.request.Request(
                url,
                data=json.dumps(body_to_send).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream" if stream else "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return _read_completion(
                        response, url, on_progress, usage_sink=usage
                    )
            except urllib.error.HTTPError as exc:
                error = _http_error(url, exc)
            except urllib.error.URLError as exc:
                raise ApiError(f"连不上 {url}：{exc.reason}") from exc
            except TimeoutError as exc:
                raise ApiError(f"请求 {url} 超时（{timeout:.0f} 秒没收到新数据）") from exc
            except ValueError as exc:
                raise ApiError(f"接口地址无效：{url}") from exc

            lower = str(error).lower()
            # 服务端不认 stream_options（含 include_usage）：去掉参数重试，不算失败
            if (
                stream
                and error.status in (400, 422)
                and include_stream_usage
                and ("stream_options" in lower or "include_usage" in lower)
            ):
                include_stream_usage = False
                continue
            # 服务端不认 stream 参数：退回非流式再来一次
            if stream and error.status in (400, 422) and "stream" in lower:
                stream = False
                continue
            raise error

    def finish(outcome: str, exc: BaseException | None = None) -> None:
        if not operation:
            return
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if outcome == "ok":
            usage_log.record(
                operation,
                chosen,
                status=usage_log.STATUS_OK,
                usage=usage or None,
                duration_ms=elapsed_ms,
            )
        else:
            usage_log.record(
                operation,
                chosen,
                status=usage_log.STATUS_ERROR,
                usage=usage or None,
                duration_ms=elapsed_ms,
            )

    try:
        text = send(body)
    except ApiError as exc:
        if not exc.reasoning_only:
            finish("error", exc)
            raise
        # 推理模型偶发只想不答：关闭思考模式重试一次，仍失败才报错。
        retry_body = dict(body)
        retry_body["enable_thinking"] = False
        try:
            text = send(retry_body)
        except ApiError as retry_exc:
            if retry_exc.status in (400, 422):
                # 不是所有兼容接口都认 enable_thinking：原样再试一次偶发失败。
                try:
                    text = send(body)
                except ApiError as plain_exc:
                    finish("error", plain_exc)
                    raise exc from retry_exc
            elif retry_exc.reasoning_only:
                finish("error", retry_exc)
                raise ApiError(
                    f"{exc}；关闭思考模式重试后仍未返回正文",
                    reasoning_only=True,
                ) from retry_exc
            else:
                finish("error", retry_exc)
                raise
    finish("ok")
    return text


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
            usage_log.record(
                "test-connection",
                model,
                status=usage_log.STATUS_ERROR,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            raise

    elapsed = time.monotonic() - started
    usage = _extract_usage(payload)
    try:
        if not isinstance(payload, dict) or not isinstance(payload.get("choices"), list):
            detail = payload.get("error") if isinstance(payload, dict) else None
            suffix = f"：{detail}" if detail else ""
            raise ApiError(f"返回里没有 choices{suffix}，确认地址指向 OpenAI 兼容的对话接口")
        if not payload["choices"]:
            detail = payload.get("error")
            suffix = f"：{detail}" if detail else ""
            raise ApiError(f"接口没有返回任何回复{suffix}")
    except ApiError:
        usage_log.record(
            "test-connection",
            model,
            status=usage_log.STATUS_ERROR,
            usage=usage,
            duration_ms=int(elapsed * 1000),
        )
        raise
    usage_log.record(
        "test-connection",
        model,
        status=usage_log.STATUS_OK,
        usage=usage,
        duration_ms=int(elapsed * 1000),
    )
    return elapsed
