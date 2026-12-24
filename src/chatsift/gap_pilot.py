"""本地检索缺口试点记录器（IDEA-0021，默认关闭、实验性）。

只有用户显式运行 ``sift gaps enable`` 后，``sift search`` 才会在本机配置目录
``<user_config_dir>/gap-pilot/`` 里记录：

* ``events.jsonl``：Wiki 范围零命中事件（规范化 / 去标识化后的主题、上海日期、
  ``scope`` 与 ``daily_hit``），不保存原始查询、命中的查询、结果 / 片段 / 路径、
  用户 / 会话标识或精确时间；
* ``daily.json``：按上海日期统计的匿名计数 ``{day: {wiki_searches, wiki_misses}}``；
* ``config.json``：仅开关字段。

约束：目录 0700 / 文件 0600、固定保留 14 天、最多 5000 条事件与 256 KiB、
非阻塞本地锁、坏数据跳过、所有异常吞掉不影响搜索；只写入配置目录，不写知识库、
不联网、不调用模型。仅 ``sift gaps confirm`` 经用户显式确认后向标准知识库的
``raw/notes/`` 写入一个线索文件。
"""

from __future__ import annotations

import fcntl
import ipaddress
import json
import os
import re
import stat
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator
from zoneinfo import ZoneInfo

from chatsift.config import user_config_path
from chatsift.parse import parse_frontmatter
from chatsift.vault import layout, vault_path, write_text_atomic

TZ = ZoneInfo("Asia/Shanghai")

SCHEMA_VERSION = 1
RETENTION_DAYS = 14
MAX_EVENTS = 5000
MAX_BYTES = 256 * 1024
MAX_TOPIC_CHARS = 64
DIR_MODE = 0o700
FILE_MODE = 0o600
CONFIRM_DEFAULT_MIN_COUNT = 2
CONFIRM_TAG = "search-gap"

DEFAULT_REPORT_MIN_COUNT = 2
DEFAULT_REPORT_LIMIT = 20
MAX_REPORT_LIMIT = 100


class GapPilotError(RuntimeError):
    """试点命令的可预期失败（参数 / 布局 / 候选 / 写盘）。"""


# ---------------------------------------------------------------------------
# 路径与开关
# ---------------------------------------------------------------------------


def gap_pilot_dir() -> Path:
    """试点数据目录：用户配置目录旁的 ``gap-pilot/``（不位于知识库内）。"""
    return user_config_path().parent / "gap-pilot"


def config_path() -> Path:
    return gap_pilot_dir() / "config.json"


def events_path() -> Path:
    return gap_pilot_dir() / "events.jsonl"


def daily_path() -> Path:
    return gap_pilot_dir() / "daily.json"


def lock_path() -> Path:
    return gap_pilot_dir() / ".lock"


def _today(now: datetime | None = None) -> date:
    if now is None:
        return datetime.now(TZ).date()
    return now.astimezone(TZ).date()


def _day_str(value: date | None = None) -> str:
    return (value or _today()).isoformat()


def _cutoff(today: date) -> date:
    """保留最近 RETENTION_DAYS 个上海日历日（含今天）。"""
    return today - timedelta(days=RETENTION_DAYS - 1)


def _parse_day(value: object) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _in_window(value: object, today: date) -> bool:
    parsed = _parse_day(value)
    if parsed is None:
        return False
    return _cutoff(today) <= parsed <= today


def _default_config() -> dict[str, object]:
    return {"schema_version": SCHEMA_VERSION, "enabled": False, "enabled_on": None}


def _read_config() -> dict[str, object]:
    """容错读取开关配置；缺失 / 损坏 / 不可读都按未开启处理。"""
    default = _default_config()
    path = config_path()
    try:
        if not path.is_file():
            return default
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return default
    if not isinstance(data, dict):
        return default
    enabled = data.get("enabled") is True
    enabled_on = data.get("enabled_on")
    if _parse_day(enabled_on) is None:
        enabled_on = None
    return {"schema_version": SCHEMA_VERSION, "enabled": enabled, "enabled_on": enabled_on}


def is_enabled() -> bool:
    """是否已显式开启本地记录；任何读取异常都返回 False。"""
    try:
        return _read_config()["enabled"] is True
    except Exception:  # noqa: BLE001 - 开关检查绝不能影响搜索
        return False


def _ensure_pilot_dir() -> Path:
    folder = gap_pilot_dir()
    if not folder.exists():
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(folder, DIR_MODE)
        except OSError:
            pass
        return folder
    # 已存在目录：仅当当前用户可写时 best-effort 收紧到 0700；只读目录保持原样，
    # 让上层把权限异常当作记录失败吞掉，而不是把只读目录改回可写。
    try:
        if folder.is_dir():
            mode = folder.stat().st_mode
            if (mode & 0o200) and stat.S_IMODE(mode) != DIR_MODE:
                os.chmod(folder, DIR_MODE)
    except OSError:
        pass
    return folder


def _atomic_write_bytes(path: Path, data: bytes, *, mode: int = FILE_MODE) -> None:
    """同目录临时文件 + ``os.replace``；失败时保留旧文件并清理临时文件。"""
    folder = path.parent
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=folder)
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _atomic_write(path: Path, text: str, *, mode: int = FILE_MODE) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def _snapshot_bytes(path: Path) -> tuple[bool, bytes]:
    try:
        return True, path.read_bytes()
    except FileNotFoundError:
        return False, b""
    except OSError:
        return False, b""


def _append_line(path: Path, line: str) -> None:
    data = line.encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, FILE_MODE)
    try:
        try:
            os.fchmod(fd, FILE_MODE)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _restore_bytes(path: Path, snapshot: tuple[bool, bytes]) -> None:
    existed, data = snapshot
    try:
        if existed:
            _atomic_write_bytes(path, data, mode=FILE_MODE)
        elif path.exists():
            path.unlink()
    except OSError:
        pass


def enable(*, now: datetime | None = None) -> dict[str, object]:
    """显式开启试点：仅写 ``config.json``（0600），不写事件 / 计数 / 知识库。"""
    enabled_on = _day_str(_today(now))
    _ensure_pilot_dir()
    cfg = {"schema_version": SCHEMA_VERSION, "enabled": True, "enabled_on": enabled_on}
    _atomic_write(
        config_path(),
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        mode=FILE_MODE,
    )
    return cfg


def disable(*, now: datetime | None = None) -> dict[str, object]:
    """关闭记录并保留已有数据；无配置时也写入显式 ``enabled=false`` 开关。"""
    path = config_path()
    existing = _read_config()
    if path.is_file() and existing["enabled"] is False:
        # 已关闭且配置有效：不重复写盘；坏配置在下方修复为显式 false。
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            data = None
        if isinstance(data, dict) and data.get("enabled") is False:
            return existing
    _ensure_pilot_dir()
    cfg = {
        "schema_version": SCHEMA_VERSION,
        "enabled": False,
        "enabled_on": existing["enabled_on"],
    }
    _atomic_write(
        path,
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        mode=FILE_MODE,
    )
    return cfg


# ---------------------------------------------------------------------------
# 主题规范化与去标识化
# ---------------------------------------------------------------------------

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_SPLIT_RE = re.compile(r"[\s,，;；]+")
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_URL_RE = re.compile(r"(?i)^(?:https?://|ftp://|www\.)")
_UUID_RE = re.compile(
    r"(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_FILE_EXT_RE = re.compile(r"^[^\s/\\]+\.[A-Za-z][A-Za-z0-9]{0,7}$")
_CRED_PREFIX_RE = re.compile(
    r"(?i)(^|[^a-z0-9])(?:sk-|ghp_|gho_|ghs_|github_pat_|akia|xox[baprs]-|aiza)"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+\S+")
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(?:password|passwd|pwd|token|secret|api[_-]?key)\s*[=:]\s*\S+"
)
_LONG_SECRET_RE = re.compile(r"^[A-Za-z0-9+/=_-]{24,}$")
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?$")
_PUNCT_CATEGORIES = ("P", "S", "Z")


def _strip_edges(text: str) -> str:
    start = 0
    end = len(text)
    while start < end:
        ch = text[start]
        if ch.isspace() or unicodedata.category(ch)[0] in ("P", "S"):
            start += 1
        else:
            break
    while end > start:
        ch = text[end - 1]
        if ch.isspace() or unicodedata.category(ch)[0] in ("P", "S"):
            end -= 1
        else:
            break
    return text[start:end]


def _is_ip(token: str) -> bool:
    candidate = token
    if _IPV4_RE.match(candidate):
        return True
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    if ":" in candidate:
        try:
            ipaddress.ip_address(candidate)
            return True
        except ValueError:
            return False
    return False


def _is_credential_token(token: str) -> bool:
    if _CRED_PREFIX_RE.search(token):
        return True
    if _LONG_SECRET_RE.fullmatch(token):
        return True
    return False


def _should_remove_token(token: str) -> bool:
    if _URL_RE.match(token):
        return True
    if _EMAIL_RE.fullmatch(token):
        return True
    if _is_ip(token):
        return True
    if _UUID_RE.fullmatch(token):
        return True
    if "/" in token or "\\" in token:
        return True
    if token.startswith(("~", "./", "../")):
        return True
    if _FILE_EXT_RE.fullmatch(token):
        return True
    return False


def _valid_topic(topic: str) -> bool:
    if len(topic) < 2:
        return False
    alnum = [ch for ch in topic if ch.isalnum()]
    if len(alnum) < 2:
        return False
    if not any(ch.isalpha() for ch in topic):
        return False
    return True


def normalize_topic(raw: object) -> str | None:
    """把查询规范化为可读主题；命中凭据 / 无效内容返回 ``None``。

    规则：NFKC → 去换行控制字符 → 去首尾空白 / 引号 / 标点 → 小写 → 合并空白 →
    切分 token（空白 / 中英文逗号 / 分号）并移除 URL / 路径 / 邮箱 / IP / UUID /
    文件扩展名路径 token；凭据类（``sk-`` / ``ghp_`` / ``AKIA`` / ``Bearer ...`` /
    长随机 / hex / base64 ≥24 位等）命中时整条丢弃；主题 ≤64 字符，空 / 少于 2 个
    有效字符 / 纯符号 / 纯数字不记录。
    """
    try:
        if not isinstance(raw, str):
            return None
        text = unicodedata.normalize("NFKC", raw)
        text = _CONTROL_RE.sub(" ", text)
        text = _strip_edges(text)
        text = text.lower()
        text = _WHITESPACE_RE.sub(" ", text).strip()
        if not text:
            return None
        if _BEARER_RE.search(text) or _SECRET_ASSIGN_RE.search(text):
            return None
        if _CRED_PREFIX_RE.search(text):
            return None

        tokens: list[str] = []
        for chunk in _TOKEN_SPLIT_RE.split(text):
            token = _strip_edges(chunk).strip()
            if not token:
                continue
            if _UUID_RE.fullmatch(token):
                continue
            if _is_credential_token(token):
                return None
            if _should_remove_token(token):
                continue
            tokens.append(token)

        topic = " ".join(tokens)
        topic = _CONTROL_RE.sub(" ", topic)
        topic = _WHITESPACE_RE.sub(" ", topic).strip()
        topic = _strip_edges(topic)
        if len(topic) > MAX_TOPIC_CHARS:
            topic = topic[:MAX_TOPIC_CHARS].rstrip()
            topic = _strip_edges(topic)
        if not _valid_topic(topic):
            return None
        return topic
    except Exception:  # noqa: BLE001 - 规范化异常跳过记录，不影响搜索
        return None


# ---------------------------------------------------------------------------
# 数据读写 / 裁剪 / 锁
# ---------------------------------------------------------------------------


@contextmanager
def _pilot_lock() -> Iterator[bool]:
    """非阻塞本地 flock；拿不到锁 yield False（调用方跳过本次记录）。"""
    handle = None
    locked = False
    try:
        path = lock_path()
        handle = open(path, "a+", encoding="utf-8")
        try:
            os.chmod(path, FILE_MODE)
        except OSError:
            pass
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError:
            yield False
            return
        yield True
    finally:
        if handle is not None:
            if locked:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            handle.close()


def _valid_event(
    value: object, current: date | None = None
) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    if value.get("schema_version") != SCHEMA_VERSION:
        return None
    day = value.get("day")
    topic = value.get("topic")
    scope = value.get("scope")
    daily_hit = value.get("daily_hit")
    parsed_day = _parse_day(day)
    if parsed_day is None:
        return None
    if current is not None and not (_cutoff(current) <= parsed_day <= current):
        return None
    if not isinstance(topic, str) or not topic.strip():
        return None
    if scope not in ("wiki", "all"):
        return None
    if daily_hit is not None and not isinstance(daily_hit, bool):
        return None
    if scope == "wiki" and daily_hit is not None:
        return None
    if scope == "all" and not isinstance(daily_hit, bool):
        return None
    return {
        "schema_version": SCHEMA_VERSION,
        "day": str(day),
        "topic": topic,
        "scope": scope,
        "daily_hit": daily_hit,
    }


def _parse_events_text(
    text: str, current: date
) -> tuple[list[dict[str, object]], bool]:
    """解析事件文本，返回 ``(有效事件, 是否需要重写清理)``。"""
    events: list[dict[str, object]] = []
    dirty = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if line != "":
                dirty = True
            continue
        try:
            obj = json.loads(stripped)
        except (ValueError, TypeError):
            dirty = True
            continue
        event = _valid_event(obj, current)
        if event is None:
            dirty = True
            continue
        events.append(event)
    if len(events) > MAX_EVENTS:
        events = events[-MAX_EVENTS:]
        dirty = True
    return events, dirty


def _load_events(today: date | None = None) -> list[dict[str, object]]:
    """读取有效事件，跳过坏 JSON 行与过期 / 非法事件（只读，不写盘）。"""
    current = today or _today()
    try:
        text = events_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    events, _ = _parse_events_text(text, current)
    return events


def _event_line(event: dict[str, object]) -> str:
    return json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"


def _trim_events(events: list[dict[str, object]]) -> str:
    """序列化并裁剪：最多 MAX_EVENTS 条、最多 MAX_BYTES 字节，保留最新。"""
    lines = [_event_line(event) for event in events[-MAX_EVENTS:]]
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        size = len(line.encode("utf-8"))
        if kept and (len(kept) >= MAX_EVENTS or total + size > MAX_BYTES):
            break
        if not kept and size > MAX_BYTES:
            # 单行理论不超过上限；真超限也丢弃，保证文件受字节上限约束。
            continue
        kept.append(line)
        total += size
    kept.reverse()
    return "".join(kept)


def _parse_daily_bytes(
    raw: tuple[bool, bytes], current: date
) -> dict[str, dict[str, int]]:
    existed, data_bytes = raw
    if not existed:
        return {}
    try:
        data = json.loads(data_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    daily: dict[str, dict[str, int]] = {}
    for day, counts in data.items():
        if not _in_window(day, current) or not isinstance(counts, dict):
            continue
        searches = counts.get("wiki_searches", 0)
        misses = counts.get("wiki_misses", 0)
        if isinstance(searches, bool) or isinstance(misses, bool):
            continue
        if not isinstance(searches, int) or not isinstance(misses, int):
            continue
        if searches < 0 or misses < 0:
            continue
        daily[str(day)] = {"wiki_searches": searches, "wiki_misses": misses}
    return daily


def _load_daily(today: date | None = None) -> dict[str, dict[str, int]]:
    current = today or _today()
    return _parse_daily_bytes(_snapshot_bytes(daily_path()), current)


def _daily_text(daily: dict[str, dict[str, int]]) -> str:
    return json.dumps(daily, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def record_search(
    query: str,
    *,
    scope: str,
    wiki_hits: int,
    daily_hits: int = 0,
    now: datetime | None = None,
) -> bool:
    """记录一次 ``sift search``（仅在开启且 scope=wiki|all 时）；异常全部吞掉。

    只有 Wiki 范围零命中才写主题事件；``all`` 范围附带 ``daily_hit``。
    返回是否实际写入（供测试 / 调用方参考），任何异常都返回 ``False``。
    """
    try:
        if scope not in ("wiki", "all"):
            return False
        if not is_enabled():
            return False
        if not isinstance(query, str) or not query.strip():
            return False
        current_date = _today(now)
        day = current_date.isoformat()
        _ensure_pilot_dir()
        with _pilot_lock() as acquired:
            if not acquired:
                return False
            events_file = events_path()
            daily_file = daily_path()
            events_before = _snapshot_bytes(events_file)
            daily_before = _snapshot_bytes(daily_file)
            events_text_raw = events_before[1].decode("utf-8", errors="replace")
            events, events_dirty = _parse_events_text(events_text_raw, current_date)
            daily = _parse_daily_bytes(daily_before, current_date)
            counts = daily.setdefault(day, {"wiki_searches": 0, "wiki_misses": 0})
            counts["wiki_searches"] += 1
            new_event: dict[str, object] | None = None
            if int(wiki_hits) <= 0:
                counts["wiki_misses"] += 1
                topic = normalize_topic(query)
                if topic is not None:
                    new_event = {
                        "schema_version": SCHEMA_VERSION,
                        "day": day,
                        "topic": topic,
                        "scope": scope,
                        "daily_hit": bool(int(daily_hits) > 0) if scope == "all" else None,
                    }
                    events.append(new_event)
            daily_text = _daily_text(daily)
            try:
                if new_event is not None:
                    line = _event_line(new_event)
                    size_after = len(events_before[1]) + len(line.encode("utf-8"))
                    can_append = (
                        not events_dirty
                        and len(events) <= MAX_EVENTS
                        and size_after <= MAX_BYTES
                    )
                    if can_append:
                        _append_line(events_file, line)
                    else:
                        _atomic_write(events_file, _trim_events(events), mode=FILE_MODE)
                elif events_dirty:
                    # 读取时发现坏行 / 过期事件 / 超限：记录时顺手清理旧文件。
                    if events or events_before[0]:
                        _atomic_write(events_file, _trim_events(events), mode=FILE_MODE)
                _atomic_write(daily_file, daily_text, mode=FILE_MODE)
            except Exception:
                # 两份数据要么一起更新，要么都恢复到写入前状态（best-effort）。
                _restore_bytes(events_file, events_before)
                _restore_bytes(daily_file, daily_before)
                raise
            return True
    except Exception:  # noqa: BLE001 - 记录失败绝不影响搜索
        return False


# ---------------------------------------------------------------------------
# status / report / clear
# ---------------------------------------------------------------------------


def status(*, now: datetime | None = None) -> dict[str, object]:
    """只读状态摘要（绝不写文件，也不返回任何主题文本）。"""
    current = _today(now)
    cfg = _read_config()
    events = _load_events(current)
    daily = _load_daily(current)
    days = sorted(event["day"] for event in events)
    searches = sum(item["wiki_searches"] for item in daily.values())
    misses = sum(item["wiki_misses"] for item in daily.values())
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": cfg["enabled"] is True,
        "enabled_on": cfg["enabled_on"],
        "path": str(gap_pilot_dir()),
        "events": len(events),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "wiki_searches": searches,
        "wiki_misses": misses,
    }


def _aggregate_topics(
    events: list[dict[str, object]],
) -> list[dict[str, object]]:
    grouped: dict[str, dict[str, object]] = {}
    for event in events:
        topic = str(event["topic"])
        day = str(event["day"])
        scope = str(event["scope"])
        item = grouped.get(topic)
        if item is None:
            item = {
                "topic": topic,
                "count": 0,
                "first_day": day,
                "last_day": day,
                "daily_hit_count": 0,
                "_scopes": {},
            }
            grouped[topic] = item
        item["count"] = int(item["count"]) + 1
        if day < str(item["first_day"]):
            item["first_day"] = day
        if day > str(item["last_day"]):
            item["last_day"] = day
        if event.get("daily_hit") is True:
            item["daily_hit_count"] = int(item["daily_hit_count"]) + 1
        scopes = item["_scopes"]
        assert isinstance(scopes, dict)
        scopes[scope] = int(scopes.get(scope, 0)) + 1
    return list(grouped.values())


def _topic_public(item: dict[str, object]) -> dict[str, object]:
    scopes = item.get("_scopes") or {}
    assert isinstance(scopes, dict)
    return {
        "topic": item["topic"],
        "count": item["count"],
        "first_day": item["first_day"],
        "last_day": item["last_day"],
        "daily_hit_count": item["daily_hit_count"],
        "scopes": {str(scope): int(scopes[scope]) for scope in sorted(scopes)},
    }


def build_report(
    *,
    min_count: int = DEFAULT_REPORT_MIN_COUNT,
    limit: int = DEFAULT_REPORT_LIMIT,
    now: datetime | None = None,
) -> dict[str, object]:
    """离线聚合本地事件（只读）；按次数降序 → 最近日期降序 → 主题升序。"""
    try:
        minimum = int(min_count)
    except (TypeError, ValueError) as exc:
        raise GapPilotError("--min-count 必须是 ≥1 的整数") from exc
    if minimum < 1:
        raise GapPilotError("--min-count 必须是 ≥1 的整数")
    try:
        wanted = int(limit)
    except (TypeError, ValueError):
        wanted = DEFAULT_REPORT_LIMIT
    wanted = max(1, min(wanted, MAX_REPORT_LIMIT))
    current = _today(now)
    events = _load_events(current)
    daily = _load_daily(current)
    searches = sum(item["wiki_searches"] for item in daily.values())
    misses = sum(item["wiki_misses"] for item in daily.values())
    miss_rate = (misses / searches) if searches > 0 else 0.0
    grouped = [_topic_public(item) for item in _aggregate_topics(events)]
    candidates = [entry for entry in grouped if int(entry["count"]) >= minimum]
    candidates.sort(
        key=lambda entry: (
            -int(entry["count"]),
            # 最近日期降序：把日期字符串转成负序比较不便，使用两段稳定排序。
            str(entry["last_day"]),
            str(entry["topic"]),
        )
    )
    candidates.sort(key=lambda entry: str(entry["last_day"]), reverse=True)
    candidates.sort(key=lambda entry: int(entry["count"]), reverse=True)
    return {
        "window_days": RETENTION_DAYS,
        "events": len(events),
        "searches": searches,
        "misses": misses,
        "miss_rate": miss_rate,
        "topics": candidates[:wanted],
    }


def clear() -> dict[str, int]:
    """删除本地全部试点数据（事件 / 计数 / 其他缓存），保留开关配置。"""
    folder = gap_pilot_dir()
    if not folder.is_dir():
        return {"deleted": 0, "deleted_events": 0, "deleted_days": 0, "deleted_files": 0}
    events_deleted = 0
    days_deleted = 0
    files_deleted = 0
    keep = {config_path().name, lock_path().name}
    try:
        entries = sorted(folder.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise GapPilotError(f"读取试点目录失败：{folder}：{exc}") from exc
    for entry in entries:
        if entry.name in keep:
            continue
        try:
            if entry.is_dir():
                # 只清理本工具可能留下的扁平数据文件；目录不递归删除未知内容。
                continue
            if entry == events_path() or entry.name == events_path().name:
                try:
                    events_deleted = sum(
                        1
                        for line in entry.read_text(encoding="utf-8", errors="replace").splitlines()
                        if line.strip()
                    )
                except OSError:
                    events_deleted = 0
            elif entry == daily_path() or entry.name == daily_path().name:
                try:
                    data = json.loads(entry.read_text(encoding="utf-8"))
                    days_deleted = len(data) if isinstance(data, dict) else 0
                except (OSError, ValueError, UnicodeDecodeError):
                    days_deleted = 0
            entry.unlink()
            files_deleted += 1
        except OSError as exc:
            raise GapPilotError(f"删除试点数据失败：{entry}：{exc}") from exc
    return {
        "deleted": events_deleted + days_deleted,
        "deleted_events": events_deleted,
        "deleted_days": days_deleted,
        "deleted_files": files_deleted,
    }


# ---------------------------------------------------------------------------
# confirm：显式确认候选 → 只写标准布局 raw/notes 线索文件
# ---------------------------------------------------------------------------


_CLUE_LINE_RE = re.compile(
    r"^- (.+)（近 \d+ 天未命中 \d+ 次，最近 \d{4}-\d{2}-\d{2}）$"
)


def _line_topic(line: str) -> str | None:
    match = _CLUE_LINE_RE.match(line.strip())
    return match.group(1) if match else None


def _find_existing_clue(notes: Path, topic: str) -> tuple[Path, str] | None:
    """在所有本工具生成的 ``search-gaps-*.md`` 中查找已确认过的同主题行。"""
    try:
        candidates = sorted(notes.glob("search-gaps-*.md"), key=lambda item: item.name)
    except OSError:
        return None
    for path in candidates:
        if not path.is_file() or not _is_generated_clue(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            if _line_topic(line) == topic:
                return path, line.strip()
    return None


def _cleanup_created_dirs(
    notes: Path, *, created_notes: bool, raw_dir: Path, created_raw: bool
) -> None:
    if created_notes:
        try:
            notes.rmdir()
        except OSError:
            pass
    if created_raw:
        try:
            raw_dir.rmdir()
        except OSError:
            pass


def _is_generated_clue(path: Path) -> bool:
    """仅凭 PRD 规定的 frontmatter 与列表行识别本工具生成的文件。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    meta, body = parse_frontmatter(text)
    title = meta.get("title")
    updated = meta.get("updated")
    tags = meta.get("tags")
    if not isinstance(title, str) or not title.startswith("检索缺口线索 "):
        return False
    day = title[len("检索缺口线索 ") :].strip()
    if _parse_day(day) is None or updated != day:
        return False
    if isinstance(tags, list):
        if CONFIRM_TAG not in tags:
            return False
    elif CONFIRM_TAG not in str(tags):
        return False
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if not lines:
        return False
    return all(_CLUE_LINE_RE.match(line) for line in lines)


def _clue_header(day: str) -> str:
    return (
        "---\n"
        f"title: 检索缺口线索 {day}\n"
        f"tags: [{CONFIRM_TAG}]\n"
        f"updated: {day}\n"
        "---\n\n"
    )


def confirm(
    topic: str,
    *,
    min_count: int = CONFIRM_DEFAULT_MIN_COUNT,
    now: datetime | None = None,
) -> dict[str, object]:
    """把已记录的重复候选主题追加到标准知识库 ``raw/notes/`` 线索文件。"""
    normalized = normalize_topic(topic)
    if normalized is None:
        raise GapPilotError("主题为空、含敏感凭据或规范化后无效")
    if not layout().is_knowledge:
        raise GapPilotError("gaps confirm 仅支持标准知识库布局（SIFT_HOME / SIFT_KB_DIR）")
    current = _today(now)
    try:
        base = vault_path()
    except SystemExit as exc:
        raise GapPilotError("未配置知识库，无法确认线索") from exc
    events = _load_events(current)
    matched = None
    for item in _aggregate_topics(events):
        public = _topic_public(item)
        if public["topic"] == normalized and int(public["count"]) >= int(min_count):
            matched = public
            break
    if matched is None:
        raise GapPilotError(
            f"主题不在本地候选列表中（需出现次数 ≥ {int(min_count)}）：{normalized}"
        )
    raw_dir = base / "raw"
    notes = raw_dir / "notes"
    created_raw = not raw_dir.exists()
    created_notes = not notes.exists()
    try:
        notes.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _cleanup_created_dirs(notes, created_notes=created_notes, raw_dir=raw_dir, created_raw=created_raw)
        raise GapPilotError(f"无法创建线索目录 {notes}：{exc}") from exc
    if not os.access(notes, os.W_OK):
        _cleanup_created_dirs(notes, created_notes=created_notes, raw_dir=raw_dir, created_raw=created_raw)
        raise GapPilotError(f"线索目录不可写：{notes}")

    existing_clue = _find_existing_clue(notes, normalized)
    if existing_clue is not None:
        existing_path, existing_line = existing_clue
        return {
            "path": str(existing_path),
            "relative": existing_path.relative_to(base).as_posix(),
            "topic": normalized,
            "line": existing_line,
            "created": False,
            "appended": False,
            "count": matched["count"],
            "last_day": matched["last_day"],
        }

    day = current.isoformat()
    line = (
        f"- {normalized}（近 {RETENTION_DAYS} 天未命中 {int(matched['count'])} 次，"
        f"最近 {matched['last_day']}）"
    )
    index = 1
    while True:
        name = (
            f"search-gaps-{day}.md"
            if index == 1
            else f"search-gaps-{day}-{index}.md"
        )
        target = notes / name
        if not target.exists():
            text = _clue_header(day) + line + "\n"
            try:
                write_text_atomic(target, text)
            except OSError as exc:
                _cleanup_created_dirs(notes, created_notes=created_notes, raw_dir=raw_dir, created_raw=created_raw)
                raise GapPilotError(f"写入线索文件失败：{target}：{exc}") from exc
            return {
                "path": str(target),
                "relative": f"raw/notes/{name}",
                "topic": normalized,
                "line": line,
                "created": True,
                "appended": True,
                "count": matched["count"],
                "last_day": matched["last_day"],
            }
        if not _is_generated_clue(target):
            index += 1
            continue
        try:
            existing = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            index += 1
            continue
        if any(_line_topic(item_line) == normalized for item_line in existing.splitlines()):
            return {
                "path": str(target),
                "relative": f"raw/notes/{name}",
                "topic": normalized,
                "line": next(
                    (item_line.strip() for item_line in existing.splitlines() if _line_topic(item_line) == normalized),
                    line,
                ),
                "created": False,
                "appended": False,
                "count": matched["count"],
                "last_day": matched["last_day"],
            }
        suffix = "" if existing.endswith("\n") else "\n"
        try:
            write_text_atomic(target, existing + suffix + line + "\n")
        except OSError as exc:
            _cleanup_created_dirs(notes, created_notes=created_notes, raw_dir=raw_dir, created_raw=created_raw)
            raise GapPilotError(f"写入线索文件失败：{target}：{exc}") from exc
        return {
            "path": str(target),
            "relative": f"raw/notes/{name}",
            "topic": normalized,
            "line": line,
            "created": False,
            "appended": True,
            "count": matched["count"],
            "last_day": matched["last_day"],
        }


__all__ = [
    "CONFIRM_DEFAULT_MIN_COUNT",
    "DEFAULT_REPORT_LIMIT",
    "DEFAULT_REPORT_MIN_COUNT",
    "DIR_MODE",
    "FILE_MODE",
    "GapPilotError",
    "MAX_BYTES",
    "MAX_EVENTS",
    "MAX_REPORT_LIMIT",
    "MAX_TOPIC_CHARS",
    "RETENTION_DAYS",
    "SCHEMA_VERSION",
    "build_report",
    "clear",
    "config_path",
    "confirm",
    "daily_path",
    "disable",
    "enable",
    "events_path",
    "gap_pilot_dir",
    "is_enabled",
    "lock_path",
    "normalize_topic",
    "record_search",
    "status",
]
