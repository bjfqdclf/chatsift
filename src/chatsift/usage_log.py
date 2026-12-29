"""本地模型用量账本：记录每次模型调用的操作、模型与 token 消耗。

只记录元数据（时间、操作、模型、状态、token 数、耗时），**绝不**保存 API Key、
提示词或模型回复正文。数据按上海时区自然月追加到
``<数据根>/outputs/usage/YYYY-MM.jsonl``；没配置知识库时退回
``~/.config/chatsift/usage/``。所有写入异常一律吞掉，账本失败绝不影响主流程。
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift.config import user_config_path
from chatsift.vault import outputs_dir

TZ = ZoneInfo("Asia/Shanghai")
USAGE_DIRNAME = "usage"

STATUS_OK = "ok"
STATUS_ERROR = "error"
STATUS_UNAVAILABLE = "unavailable"

_FIELDS = (
    "timestamp",
    "date",
    "operation",
    "model",
    "status",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "duration_ms",
)


def _now(moment: datetime | None = None) -> datetime:
    if moment is None:
        return datetime.now(TZ)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=TZ)
    return moment.astimezone(TZ)


def usage_dir() -> Path:
    """账本目录：知识库 ``outputs/usage/``；知识库不可用时退回用户配置目录。"""
    try:
        return outputs_dir() / USAGE_DIRNAME
    except SystemExit:
        return user_config_path().parent / USAGE_DIRNAME


def month_path(month: str, *, folder: Path | None = None) -> Path:
    """某个月的账本文件，``month`` 形如 ``YYYY-MM``。"""
    base = Path(folder) if folder is not None else usage_dir()
    return base / f"{month}.jsonl"


def _extract_tokens(usage: object) -> tuple[int | None, int | None, int | None]:
    """从各家 usage 字段里取 token 数；缺失记 None，不估算冒充。"""
    if not isinstance(usage, dict):
        return None, None, None

    def number(*keys: str) -> int | None:
        for key in keys:
            value = usage.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and value >= 0:
                return int(value)
        return None

    prompt = number("prompt_tokens", "input_tokens")
    completion = number("completion_tokens", "output_tokens")
    total = number("total_tokens")
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return prompt, completion, total


def record(
    operation: str,
    model: str = "",
    *,
    status: str = STATUS_OK,
    usage: object = None,
    duration_ms: int | None = None,
    now: datetime | None = None,
    folder: Path | None = None,
) -> Path | None:
    """追加一条用量记录，返回写入的文件路径；任何失败都返回 None。

    只写白名单字段，调用方传入的正文 / Key 不会被落盘。
    """
    try:
        moment = _now(now)
        prompt, completion, total = _extract_tokens(usage)
        if status == STATUS_OK and prompt is None and completion is None and total is None:
            status = STATUS_UNAVAILABLE
        entry = {
            "timestamp": moment.isoformat(timespec="seconds"),
            "date": moment.date().isoformat(),
            "operation": str(operation or "unknown"),
            "model": str(model or ""),
            "status": str(status or STATUS_OK),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": total,
            "duration_ms": int(duration_ms) if duration_ms is not None and duration_ms >= 0 else None,
        }
        path = month_path(moment.strftime("%Y-%m"), folder=folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        # 单行 O_APPEND 写入，并发追加不会互相覆盖
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return path
    except BaseException:  # noqa: BLE001 - 账本失败绝不能影响主流程
        return None


def _months_between(start: date, end: date) -> list[str]:
    months: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year += 1
            month = 1
    return months


def _parse_entry(raw: str) -> dict | None:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    entry: dict[str, object] = {}
    for key in _FIELDS:
        value = data.get(key)
        if key in ("prompt_tokens", "completion_tokens", "total_tokens", "duration_ms"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                value = None
            elif value >= 0:
                value = int(value)
            else:
                value = None
        elif key in ("timestamp", "date", "operation", "model", "status"):
            if value is not None and not isinstance(value, str):
                value = str(value)
        entry[key] = value
    return entry


def records(
    *,
    days: int | None = 30,
    operation: str | None = None,
    model: str | None = None,
    now: datetime | None = None,
    folder: Path | None = None,
) -> list[dict]:
    """读取账本记录（按时间升序）；损坏行跳过，不写盘、不抛错。"""
    moment = _now(now)
    end = moment.date()
    if days is not None and int(days) <= 0:
        days = None
    start = end - timedelta(days=max(int(days), 1) - 1) if days is not None else None
    base = Path(folder) if folder is not None else usage_dir()
    if not base.is_dir():
        return []

    if start is not None:
        wanted = set(_months_between(start, end))
        paths = [base / f"{month}.jsonl" for month in sorted(wanted)]
    else:
        paths = sorted(base.glob("*.jsonl"))

    result: list[dict] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for raw in lines:
            if not raw.strip():
                continue
            entry = _parse_entry(raw)
            if entry is None:
                continue
            stamp = entry.get("date")
            if not isinstance(stamp, str):
                continue
            if start is not None:
                try:
                    day = date.fromisoformat(stamp)
                except ValueError:
                    continue
                if day < start or day > end:
                    continue
            if operation and entry.get("operation") != operation:
                continue
            if model and entry.get("model") != model:
                continue
            result.append(entry)
    result.sort(key=lambda item: str(item.get("timestamp") or ""))
    return result


def _empty_bucket() -> dict:
    return {
        "calls": 0,
        "ok": 0,
        "error": 0,
        "unavailable": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }


def _accumulate(bucket: dict, entry: dict) -> None:
    bucket["calls"] += 1
    status = entry.get("status")
    if status == STATUS_ERROR:
        bucket["error"] += 1
    elif status == STATUS_UNAVAILABLE or entry.get("total_tokens") is None:
        bucket["unavailable"] += 1
    else:
        bucket["ok"] += 1
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = entry.get(key)
        if isinstance(value, int):
            bucket[key] += value


def summarize(entries: list[dict]) -> dict:
    """把记录聚合成总计 / 按操作 / 按模型 / 按日。"""
    totals = _empty_bucket()
    by_operation: dict[str, dict] = {}
    by_model: dict[str, dict] = {}
    by_date: dict[str, dict] = {}
    for entry in entries:
        _accumulate(totals, entry)
        operation = str(entry.get("operation") or "unknown")
        model = str(entry.get("model") or "")
        day = str(entry.get("date") or "")
        _accumulate(by_operation.setdefault(operation, _empty_bucket()), entry)
        _accumulate(by_model.setdefault(model, _empty_bucket()), entry)
        if day:
            _accumulate(by_date.setdefault(day, _empty_bucket()), entry)
    return {
        "totals": totals,
        "by_operation": by_operation,
        "by_model": by_model,
        "by_date": by_date,
    }


def _format_tokens(bucket: dict) -> str:
    calls = bucket["calls"]
    total = bucket["total_tokens"]
    unknown = bucket["unavailable"]
    suffix = f"（{unknown} 次未返回用量）" if unknown else ""
    return (
        f"{calls} 次 · {total:,} tokens"
        f"（输入 {bucket['prompt_tokens']:,} / 输出 {bucket['completion_tokens']:,}）{suffix}"
    )


def render(entries: list[dict], *, days: int | None = 30) -> str:
    """人类可读的用量报告。"""
    summary = summarize(entries)
    totals = summary["totals"]
    window = f"最近 {days} 天" if days is not None else "全部时间"
    lines = [f"模型用量（{window}）", f"合计：{_format_tokens(totals)}"]
    if totals["error"]:
        lines.append(f"失败调用：{totals['error']} 次")
    if summary["by_operation"]:
        lines.extend(["", "按操作："])
        for operation, bucket in sorted(
            summary["by_operation"].items(), key=lambda item: (-item[1]["calls"], item[0])
        ):
            lines.append(f"  {operation}：{_format_tokens(bucket)}")
    if summary["by_model"]:
        lines.extend(["", "按模型："])
        for model, bucket in sorted(
            summary["by_model"].items(), key=lambda item: (-item[1]["calls"], item[0])
        ):
            lines.append(f"  {model or '（未记录）'}：{_format_tokens(bucket)}")
    if summary["by_date"]:
        lines.extend(["", "按日："])
        for day, bucket in sorted(summary["by_date"].items()):
            lines.append(f"  {day}：{_format_tokens(bucket)}")
    if not entries:
        lines.extend(["", "还没有模型调用记录。"])
    return "\n".join(lines)
