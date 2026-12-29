"""hook 最近触发与跳过原因记录（本地诊断，只含固定短字段）。

文件位于用户配置目录 ``hook-status.json``（与 ``.env`` 同目录，遵循
``XDG_CONFIG_HOME``），不写入知识库、不同步。每条记录只保留时间、来源、
结果与可选的日期 / 项目短哈希，绝不保存回复正文、提示词、会话 ID 或原始路径。

所有读写失败都静默吞掉：记录失败绝不影响 hook 的 stdout / stderr / 退出码。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from chatsift import config

VERSION = 1

MAX_ENTRIES = 50
MAX_PER_SOURCE = 20
MAX_AGE_DAYS = 30

SOURCES = ("claude", "codex", "opencode", "gemini", "antigravity", "unknown")

RESULTS = (
    "written",
    "skipped_internal",
    "skipped_no_text",
    "skipped_not_summary",
    "skipped_excluded",
    "skipped_invalid_config",
    "failed_write",
    "error",
)

RESULT_LABELS = {
    "written": "已写入",
    "skipped_internal": "内部跳过",
    "skipped_no_text": "无文本",
    "skipped_not_summary": "非总结",
    "skipped_excluded": "排除跳过",
    "skipped_invalid_config": "配置无效",
    "failed_write": "写入失败",
    "error": "异常",
}

STATUS_ENV = "SIFT_HOOK_STATUS"
_DISABLED_VALUES = frozenset({"0", "false", "off", "no"})
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def result_label(result: str) -> str:
    """结果枚举的中文标签；未知值原样返回。"""
    return RESULT_LABELS.get(result, result)


def is_enabled(env: dict[str, str] | None = None) -> bool:
    """读取 ``SIFT_HOOK_STATUS``：0/false/off/no 关闭，其余或未设置开启。

    进程环境优先（``.env`` 已由 ``config._load_config_files()`` 加载进环境）；
    每次调用即时读取，不缓存。
    """
    source = os.environ if env is None else env
    raw = source.get(STATUS_ENV)
    if raw is None:
        return True
    return str(raw).strip().lower() not in _DISABLED_VALUES


def _normalize_source(source: object) -> str:
    if not isinstance(source, str):
        return "unknown"
    normalized = source.strip().lower()
    return normalized if normalized in SOURCES else "unknown"


def _normalize_result(result: object) -> str:
    if isinstance(result, str) and result in RESULTS:
        return result
    return "error"


def _normalize_day(day: object) -> str | None:
    if isinstance(day, datetime):
        day = day.date()
    if isinstance(day, date):
        return day.isoformat()
    if isinstance(day, str):
        value = day.strip()
        if _DAY_RE.match(value):
            return value
    return None


def project_hash(project_path: object) -> str | None:
    """规范化项目路径后取 SHA-256 前 8 位；不合法或缺失返回 None。"""
    if not isinstance(project_path, str) or not project_path.strip():
        return None
    try:
        expanded = os.path.expanduser(project_path)
        normalized = os.path.normpath(expanded)
        if not os.path.isabs(normalized):
            normalized = os.path.abspath(normalized)
        if os.path.exists(normalized):
            normalized = os.path.realpath(normalized)
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    except (OSError, ValueError):
        return None
    return digest[:8]


def _now() -> datetime:
    return datetime.now().astimezone()


def _now_iso() -> str:
    return _now().isoformat(timespec="seconds")


def _empty(corrupt: bool = False) -> dict:
    return {"version": VERSION, "entries": [], "corrupt": corrupt}


def _valid_entry(raw: object) -> dict | None:
    """校验单条记录并只保留 schema 内的字段；缺必填字段或非法 result 返回 None。"""
    if not isinstance(raw, dict):
        return None
    at = raw.get("at")
    source = raw.get("source")
    result = raw.get("result")
    if not isinstance(at, str) or not at.strip():
        return None
    if not isinstance(source, str) or not source.strip():
        return None
    if not isinstance(result, str) or result not in RESULTS:
        return None
    entry = {
        "at": at,
        "source": _normalize_source(source),
        "result": result,
    }
    day = raw.get("day")
    if isinstance(day, str) and day.strip():
        entry["day"] = day.strip()
    project = raw.get("project")
    if isinstance(project, str) and project.strip():
        entry["project"] = project.strip()
    return entry


def read(path: Path | None = None) -> dict:
    """读取记录文件；缺失返回空记录，损坏 / 版本不符返回空记录且 corrupt=True。"""
    target = Path(path) if path is not None else config.hook_status_path()
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty()
    except (OSError, UnicodeError):
        return _empty(corrupt=True)

    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return _empty(corrupt=True)
    if not isinstance(data, dict):
        return _empty(corrupt=True)
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != VERSION:
        return _empty(corrupt=True)
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list):
        return _empty(corrupt=True)

    entries: list[dict] = []
    dropped = False
    for item in raw_entries:
        entry = _valid_entry(item)
        if entry is None:
            dropped = True
            continue
        entries.append(entry)
    return {"version": VERSION, "entries": entries, "corrupt": dropped}


def parse_at(value: object) -> datetime | None:
    """解析记录里的 ISO 8601 时间；无法解析返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


# 兼容内部旧引用
_parse_at = parse_at


_DURATION_RE = re.compile(r"^(\d+)\s*([smhdw])$", re.IGNORECASE)
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_since(value: str, *, now: datetime | None = None) -> datetime:
    """解析 ``--since``：相对时长（30m / 2h / 7d / 1w）或 ISO 日期 / 时间。

    返回带时区的 datetime；无法解析时抛出 ValueError（由 CLI 转成参数错误）。
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"无法解析的时间：{value!r}")
    text = value.strip()
    current = now or _now()
    if current.tzinfo is None:
        current = current.astimezone()

    matched = _DURATION_RE.match(text)
    if matched:
        amount = int(matched.group(1))
        unit = matched.group(2).lower()
        return current - timedelta(seconds=amount * _UNIT_SECONDS[unit])

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            day = date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"无法解析的时间：{value}") from exc
        return datetime.combine(day, datetime.min.time()).astimezone()

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"无法解析的时间：{value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def filter_entries(
    entries: list,
    *,
    since: datetime | None = None,
    sources: list[str] | tuple[str, ...] | set[str] | None = None,
    results: list[str] | tuple[str, ...] | set[str] | None = None,
) -> list[dict]:
    """按时间起点 / 来源 / 结果过滤合法记录；不改变原顺序。"""
    selected_sources = {str(item) for item in sources or () if str(item)}
    selected_results = {str(item) for item in results or () if str(item)}
    cutoff = since
    if cutoff is not None and cutoff.tzinfo is None:
        cutoff = cutoff.astimezone()

    filtered: list[dict] = []
    for raw in entries or []:
        entry = _valid_entry(raw)
        if entry is None:
            continue
        if selected_sources and entry["source"] not in selected_sources:
            continue
        if selected_results and entry["result"] not in selected_results:
            continue
        if cutoff is not None:
            parsed = parse_at(entry["at"])
            if parsed is None:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.astimezone()
            if parsed < cutoff:
                continue
        filtered.append(entry)
    return filtered


def _prune(entries: list[dict], *, now: datetime | None = None) -> list[dict]:
    """按「超 30 天 → 单来源 20 条 → 全局 50 条」裁剪，保留原顺序。"""
    current = now or _now()
    cutoff = current - timedelta(days=MAX_AGE_DAYS)

    fresh: list[dict] = []
    for entry in entries:
        parsed = _parse_at(entry.get("at"))
        if parsed is None:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=current.tzinfo)
        if parsed < cutoff:
            continue
        fresh.append(entry)

    per_source: list[dict] = []
    seen: dict[str, int] = {}
    for entry in reversed(fresh):
        source = entry.get("source") or "unknown"
        count = seen.get(source, 0)
        if count >= MAX_PER_SOURCE:
            continue
        seen[source] = count + 1
        per_source.append(entry)
    per_source.reverse()
    return per_source[-MAX_ENTRIES:]


def _write(entries: list[dict], target: Path) -> None:
    """0600 临时文件 + os.replace 原子写；任何失败静默忽略。"""
    parent = target.parent
    if not parent.is_dir():
        return
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".hook-status.", dir=parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = -1
                json.dump(
                    {"version": VERSION, "entries": entries},
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")
            os.replace(tmp_name, target)
            tmp_name = None
        finally:
            if fd >= 0:
                os.close(fd)
    except OSError:
        pass
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def record(
    result: object,
    *,
    source: object = None,
    day: object = None,
    project_path: object = None,
    path: Path | None = None,
) -> None:
    """追加一条触发记录；关闭或任何失败时静默返回，不创建目录、不抛异常。"""
    try:
        if not is_enabled():
            return
        target = Path(path) if path is not None else config.hook_status_path()
        if not target.parent.is_dir():
            return

        entry: dict = {
            "at": _now_iso(),
            "source": _normalize_source(source),
            "result": _normalize_result(result),
        }
        day_text = _normalize_day(day)
        if day_text:
            entry["day"] = day_text
        project = project_hash(project_path)
        if project:
            entry["project"] = project

        existing = read(target).get("entries") or []
        entries = _prune([*existing, entry])
        _write(entries, target)
    except Exception:  # noqa: BLE001 - 诊断记录失败绝不阻断 hook
        return


def clear(path: Path | None = None) -> bool:
    """删除记录文件；返回是否成功删除了存在的文件，失败不抛异常。"""
    target = Path(path) if path is not None else config.hook_status_path()
    try:
        target.unlink()
    except FileNotFoundError:
        return False
    except OSError:
        return False
    return True


def entry_view(entry: dict) -> dict:
    """脱敏视图：只保留时间 / 来源 / 结果 / 可选日期，不含 project 短哈希。"""
    view = {
        "at": entry["at"],
        "source": entry["source"],
        "result": entry["result"],
    }
    if "day" in entry:
        view["day"] = entry["day"]
    return view


_entry_view = entry_view


def summarize(entries: list, *, now: datetime | None = None) -> dict:
    """纯函数统计：最近一次、总条数、八类 result 固定键计数、按来源最近一次。"""
    del now  # 预留时间基准，当前统计不依赖当前时间
    valid: list[dict] = []
    for raw in entries or []:
        entry = _valid_entry(raw)
        if entry is not None:
            valid.append(entry)

    counts = {result: 0 for result in RESULTS}
    sources: dict[str, dict] = {}
    for entry in valid:
        counts[entry["result"]] += 1
        sources[entry["source"]] = _entry_view(entry)

    return {
        "total": len(valid),
        "counts": counts,
        "sources": sources,
        "last": _entry_view(valid[-1]) if valid else None,
    }
