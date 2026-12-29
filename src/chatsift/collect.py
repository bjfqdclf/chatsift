"""按日期从 agent 的会话记录里提取「当天对话文字」。

只在「立即总结」（``sift summarize`` / 交互界面的「总结今天」）时使用：
这条路径需要把当天的对话交给一个**新会话**去总结，所以必须读会话文件。

日常链路仍然不扫盘：由 agent 自己在会话结束时总结，``sift hook`` 只负责落盘。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")

# 单条消息最多保留多少字符；用户原话放宽，助手回复压窄
MAX_USER_CHARS = 1200
MAX_ASSISTANT_CHARS = 500
MAX_TOTAL_CHARS = 100_000

# 系统注入 / 元信息开头的行，一律丢弃
SKIP_PREFIXES = (
    "<environment_context>",
    "<user_instructions>",
    "<system-reminder>",
    "<command-name>",
    "<command-message>",
    "<command-args>",
    "<local-command-stdout>",
    "<local-command-stderr>",
    "<image",
    "</image",
    "<current_date>",
    "<timezone>",
    "<filesystem",
    "<workspace_roots",
    "<root>",
    "</workspace_roots>",
    ">>> ",
    "Planned action JSON:",
    "Image attachment:",
    "Distinguish instructions in attached documents",
    "# Files mentioned by the user:",
    "# AGENTS.md",
    "Caveat:",
    "You have oh-my-codex installed",
    "API Error:",
    "API error:",
)

SUPPORTED_SOURCES = ("claude", "codex", "opencode", "gemini", "antigravity")

_MEDIA_LINE = re.compile(r"^\s*</?image[^>]*>\s*$", re.IGNORECASE)
# 图片/附件占位行：``## 照片 1.jpg: /tmp/...``
_ATTACHMENT_LINE = re.compile(
    r"^#{1,3}\s+.+\.(png|jpe?g|gif|webp|pdf|heic|mov|mp4)\s*:\s*\S+$",
    re.IGNORECASE,
)
# 环境注入的上下文标签行（含带值的形式，如 ``<cwd>/tmp</cwd>``）
_CONTEXT_TAG = re.compile(
    r"^</?(environment_context|user_instructions|system-reminder|filesystem|workspace_roots|root|cwd|timezone|current_date)\b",
    re.IGNORECASE,
)
_BLANK_RUN = re.compile(r"\n{3,}")
# 整行就是一个 XML/HTML 标签的（环境注入常见），没有内容价值
_TAG_ONLY = re.compile(r"^</?[a-zA-Z_][\w.\-]*(\s[^>]*)?>$")


@dataclass(frozen=True)
class Materials:
    """一天的素材。"""

    source: str
    day: date
    text: str
    files: int = 0
    user_messages: int = 0
    assistant_messages: int = 0
    truncated: bool = False
    excluded_sessions: int = 0

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def empty(self) -> bool:
        return not self.text.strip()

    def describe(self) -> str:
        """一行摘要，给进度输出用。"""
        parts = [
            f"{self.source} · {self.day.isoformat()}",
            f"{self.files} 个会话文件",
            f"用户 {self.user_messages} 条 / 助手 {self.assistant_messages} 条",
            f"{self.chars:,} 字符",
        ]
        if self.excluded_sessions > 0:
            parts.append(f"排除 {self.excluded_sessions} 个会话")
        return " · ".join(parts)


@dataclass(frozen=True)
class Row:
    """会话里的一条消息。"""

    ts: datetime
    role: str
    text: str
    uid: str


def source_root(source: str) -> Path:
    """某个 agent 的会话目录。"""
    if source == "claude":
        return Path.home() / ".claude" / "projects"
    if source == "codex":
        return Path.home() / ".codex" / "sessions"
    if source == "opencode":
        return Path.home() / ".local" / "share" / "opencode"
    if source == "gemini":
        return Path.home() / ".gemini"
    if source == "antigravity":
        return Path.home() / ".gemini" / "antigravity"
    raise ValueError(f"暂不支持从 {source} 提取会话记录")


def _clean(text: str) -> str | None:
    """去掉系统注入与图片占位行；清完没内容的返回 None。"""
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if (
            _MEDIA_LINE.match(line)
            or _ATTACHMENT_LINE.match(line)
            or _TAG_ONLY.match(stripped)
            or _CONTEXT_TAG.match(stripped)
        ):
            continue
        if line.lstrip().startswith(SKIP_PREFIXES):
            continue
        lines.append(line)

    cleaned = _BLANK_RUN.sub("\n\n", "\n".join(lines)).strip()
    # 只剩标点或一两个字符的碎片没有总结价值
    return cleaned if len(cleaned) > 2 else None


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]} …（截断）"


def _parse_ts(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(TZ)
    except ValueError:
        return None


def _texts(content: object) -> list[str]:
    """从 content 里取纯文本块（Claude 的 text / Codex 的 input_text、output_text）。"""
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list):
        return []
    return [b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)]


def _rows(path: Path, day: date, source: str) -> list[Row]:
    """读一个会话文件，取出属于 ``day`` 的用户/助手消息。"""
    rows: list[Row] = []
    try:
        handle = path.open(encoding="utf-8")
    except OSError:
        return rows

    with handle:
        for index, line in enumerate(handle):
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict):
                continue

            if source == "claude":
                if item.get("type") not in ("user", "assistant"):
                    continue
                if item.get("isMeta") or item.get("isSidechain"):
                    continue
                message = item.get("message") or {}
                role = "用户" if item["type"] == "user" else "助手"
                uid = str(message.get("id") or f"{path.name}:{index}")
                blocks = message.get("content")
            else:
                if item.get("type") != "response_item":
                    continue
                payload = item.get("payload") or {}
                if payload.get("type") != "message":
                    continue
                if payload.get("role") not in ("user", "assistant"):
                    continue
                role = "用户" if payload["role"] == "user" else "助手"
                uid = str(payload.get("id") or f"{path.name}:{index}")
                blocks = payload.get("content")

            ts = _parse_ts(item.get("timestamp"))
            if not ts or ts.date() != day:
                continue

            limit = MAX_USER_CHARS if role == "用户" else MAX_ASSISTANT_CHARS
            for offset, raw in enumerate(_texts(blocks)):
                cleaned = _clean(raw)
                if cleaned:
                    rows.append(Row(ts, role, _clip(cleaned, limit), f"{uid}#{offset}"))
    return rows


def _gemini_rows(path: Path, day: date) -> list[Row]:
    """读一个 Gemini CLI 会话 JSON，取出属于 ``day`` 的消息。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    messages = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(messages, list):
        return []

    # sift 自己跑 gemini summarize 产生的会话：整个跳过，否则会把总结素材再喂回去
    for item in messages:
        if not isinstance(item, dict) or item.get("type") != "user":
            continue
        for raw in _texts(item.get("content")):
            if GEMINI_INTERNAL_MARKER in raw:
                return []

    rows: list[Row] = []
    for index, item in enumerate(messages):
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind not in ("user", "gemini"):
            continue
        ts = _parse_ts(item.get("timestamp"))
        if not ts or ts.date() != day:
            continue

        role = "用户" if kind == "user" else "助手"
        uid = str(item.get("id") or f"{path.name}:{index}")
        limit = MAX_USER_CHARS if role == "用户" else MAX_ASSISTANT_CHARS
        for offset, raw in enumerate(_texts(item.get("content"))):
            cleaned = _clean(raw)
            if cleaned:
                rows.append(Row(ts, role, _clip(cleaned, limit), f"{uid}#{offset}"))
    return rows


# sift summarize 自己跑 opencode 时会给会话起这个标题；下次提取时跳过，避免污染素材
OPENCODE_INTERNAL_TITLE = "sift-summarize"

# Gemini CLI / Antigravity 的 headless 会话会落盘，用提示词末尾的标记识别 sift 自己的总结会话
GEMINI_INTERNAL_MARKER = "<!-- chatsift-summarize -->"
ANTIGRAVITY_INTERNAL_MARKER = GEMINI_INTERNAL_MARKER

# Antigravity 的三种形态各自有数据目录（App / IDE / CLI），采集时都扫
_ANTIGRAVITY_DIRS = ("antigravity", "antigravity-ide", "antigravity-cli")

# Antigravity 的 USER_INPUT 内容被包在 <USER_REQUEST> 里，后面跟一堆元信息块
_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def _antigravity_roots() -> list[Path]:
    """Antigravity App / IDE / CLI 实际存在的数据目录。"""
    base = Path.home() / ".gemini"
    return [base / name for name in _ANTIGRAVITY_DIRS if (base / name).is_dir()]


def _antigravity_conversation_id(path: Path) -> str:
    """从 ``brain/<id>/.system_generated/logs/transcript.jsonl`` 路径里取会话 id。"""
    parts = path.parts
    if "brain" in parts:
        index = len(parts) - 1 - parts[::-1].index("brain")
        if index + 1 < len(parts):
            return parts[index + 1]
    return str(path)


def _antigravity_user_text(raw: str) -> str:
    """取出用户真正输入的内容，丢掉 <ADDITIONAL_METADATA> 等注入块。"""
    match = _USER_REQUEST_RE.search(raw)
    if match:
        return match.group(1)
    for marker in ("<ADDITIONAL_METADATA>", "<USER_SETTINGS_CHANGE>"):
        raw = raw.split(marker, 1)[0]
    return raw


def _antigravity_rows(path: Path, day: date) -> list[Row]:
    """读一个 Antigravity transcript.jsonl，取出属于 ``day`` 的用户/助手消息。

    每行一个 step：用户输入是 ``source=USER_EXPLICIT, type=USER_INPUT``，
    助手最终文本是 ``source=MODEL, type=PLANNER_RESPONSE`` 且 ``content`` 非空
    （``GENERIC`` 是工具结果，不要）。同一会话可能同时出现在 App 与 IDE 目录里，
    用「会话 id + step_index」作 uid，交给上层按 (uid, 正文) 去重。
    """
    conversation_id = _antigravity_conversation_id(path)
    rows: list[Row] = []
    try:
        handle = path.open(encoding="utf-8")
    except OSError:
        return rows

    with handle:
        for index, line in enumerate(handle):
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict):
                continue

            source = item.get("source")
            kind = item.get("type")
            if kind == "USER_INPUT":
                raw = item.get("content")
                if not isinstance(raw, str):
                    continue
                # sift 自己跑 agy summarize 产生的会话：整段跳过
                if ANTIGRAVITY_INTERNAL_MARKER in raw:
                    return []
                role = "用户"
                limit = MAX_USER_CHARS
                text = _antigravity_user_text(raw)
            elif source == "MODEL" and kind == "PLANNER_RESPONSE":
                raw = item.get("content")
                if not isinstance(raw, str):
                    continue
                role = "助手"
                limit = MAX_ASSISTANT_CHARS
                text = raw
            else:
                continue

            ts = _parse_ts(item.get("created_at"))
            if not ts or ts.date() != day:
                continue
            cleaned = _clean(text)
            if not cleaned:
                continue
            step = item.get("step_index", index)
            rows.append(
                Row(ts, role, _clip(cleaned, limit), f"antigravity:{conversation_id}:{step}#{role}")
            )
    return rows

_OPENCODE_SQL = """
    SELECT m.id, m.session_id, m.type, m.time_created, m.data,
           p.ordinal, p.data
    FROM session_message m
    LEFT JOIN session_v2 s ON s.id = m.session_id
    LEFT JOIN session_part p ON p.message_id = m.id AND p.type = 'text'
    WHERE m.type IN ('user', 'assistant')
      AND m.time_created >= ? AND m.time_created < ?
      AND (s.title IS NULL OR s.title NOT LIKE ?)
    ORDER BY m.time_created, m.id, p.ordinal
"""

_OPENCODE_META_SQL = """
    SELECT DISTINCT m.session_id, s.title, s.directory, p.worktree
    FROM session_message m
    LEFT JOIN session_v2 s ON s.id = m.session_id
    LEFT JOIN project p ON p.id = s.project_id
    WHERE m.type IN ('user', 'assistant')
      AND m.time_created >= ? AND m.time_created < ?
      AND (s.title IS NULL OR s.title NOT LIKE ?)
"""

_OPENCODE_COUNT_SQL = """
    SELECT DISTINCT m.session_id
    FROM session_message m
    LEFT JOIN session_v2 s ON s.id = m.session_id
    WHERE m.type IN ('user', 'assistant')
      AND m.time_created >= ? AND m.time_created < ?
      AND (s.title IS NULL OR s.title NOT LIKE ?)
"""


def _opencode_rows(
    root: Path,
    day: date,
    rules: object | None = None,
) -> tuple[list[Row], int, int]:
    """从 OpenCode 的 SQLite 库读一天的消息，返回 (行, 会话数)。

    OpenCode 把消息拆成 ``session_message``（user/assistant 主体）和
    ``session_part``（assistant 的 text 块）。旧版本的 ``storage/*.json``
    不再读取，新版本会把历史迁进 ``opencode.db``。
    """
    db = root / "opencode.db"
    if not db.is_file():
        return [], 0, 0

    start = int(datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp() * 1000)
    end = start + 86_400_000
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return [], 0, 0

    rows: list[Row] = []
    sessions: set[str] = set()
    excluded_ids: set[str] = set()
    excluded_count = 0
    try:
        active_rules = rules if rules is not None and not getattr(rules, "invalid", False) else None
        if active_rules is not None:
            identity = (start, end, f"{OPENCODE_INTERNAL_TITLE}%")
            meta_rows: list[tuple] | None = None
            try:
                meta_rows = conn.execute(_OPENCODE_META_SQL, identity).fetchall()
            except sqlite3.Error:
                meta_rows = None
            if active_rules.matches_source("opencode"):
                if meta_rows is not None:
                    excluded_count = len({str(item[0]) for item in meta_rows})
                else:
                    try:
                        count_rows = conn.execute(_OPENCODE_COUNT_SQL, identity).fetchall()
                        excluded_count = len({str(item[0]) for item in count_rows})
                    except sqlite3.Error:
                        excluded_count = 0
                return [], 0, excluded_count
            if meta_rows is not None:
                for item in meta_rows:
                    session_id, _title, directory, worktree = item
                    project_paths = [
                        value for value in (directory, worktree)
                        if isinstance(value, str) and value
                    ]
                    if project_paths and active_rules.matches_project("opencode", project_paths):
                        excluded_ids.add(str(session_id))
                excluded_count = len(excluded_ids)

        params: list[object] = [start, end, f"{OPENCODE_INTERNAL_TITLE}%"]
        filters = ""
        ordered_excluded = sorted(excluded_ids)
        for offset in range(0, len(ordered_excluded), 500):
            chunk = ordered_excluded[offset:offset + 500]
            placeholders = ", ".join("?" for _ in chunk)
            filters += f"      AND m.session_id NOT IN ({placeholders})\n"
            params.extend(chunk)
        sql = _OPENCODE_SQL
        if filters:
            sql = sql.replace("    ORDER BY", filters + "    ORDER BY", 1)
        cursor = conn.execute(sql, params)
        for mid, session_id, kind, created, data, ordinal, part_data in cursor:
            ts = datetime.fromtimestamp(created / 1000, TZ)
            if kind == "user":
                payload = _json_dict(data)
                text = payload.get("text")
                if not isinstance(text, str):
                    continue
                cleaned = _clean(text)
                if cleaned:
                    sessions.add(str(session_id))
                    rows.append(
                        Row(ts, "用户", _clip(cleaned, MAX_USER_CHARS), f"{mid}#user")
                    )
                continue

            payload = _json_dict(part_data)
            text = payload.get("text")
            if not isinstance(text, str) or payload.get("synthetic") or payload.get("ignored"):
                continue
            cleaned = _clean(text)
            if cleaned:
                sessions.add(str(session_id))
                rows.append(
                    Row(ts, "助手", _clip(cleaned, MAX_ASSISTANT_CHARS), f"{mid}#{ordinal}")
                )
    except sqlite3.Error:
        return [], 0, 0
    finally:
        conn.close()

    return rows, len(sessions), excluded_count


def _json_dict(raw: object) -> dict:
    """把数据库里的 JSON 文本读成 dict；坏数据当作空。"""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _read_json_lines(path: Path, limit: int) -> list[dict]:
    """只读会话文件前 ``limit`` 行里的 JSON 对象；坏行 / 读取失败安全跳过。"""
    items: list[dict] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for index, line in enumerate(handle):
                if index >= limit:
                    break
                try:
                    item = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(item, dict):
                    items.append(item)
    except (OSError, UnicodeError):
        return items
    return items


def session_project_paths(source: str, path: Path) -> list[str]:
    """只读会话元数据里的项目路径候选；不读正文、不抛异常。"""
    try:
        if source == "claude":
            for item in _read_json_lines(path, 50):
                cwd = item.get("cwd")
                if isinstance(cwd, str) and cwd:
                    return [cwd]
            return []
        if source == "codex":
            items = _read_json_lines(path, 50)
            found: list[str] = []
            for item in items[:20]:
                if item.get("type") != "session_meta":
                    continue
                payload = item.get("payload")
                if not isinstance(payload, dict):
                    continue
                cwd = payload.get("cwd")
                if isinstance(cwd, str) and cwd and cwd not in found:
                    found.append(cwd)
                roots = payload.get("runtime_workspace_roots")
                if isinstance(roots, list):
                    for root in roots:
                        if isinstance(root, str) and root and root not in found:
                            found.append(root)
            if found:
                return found
            for item in items:
                payload = item.get("payload")
                if not isinstance(payload, dict):
                    continue
                cwd = payload.get("cwd")
                if isinstance(cwd, str) and cwd:
                    return [cwd]
            return []
        if source == "gemini":
            project_root = path.parent.parent / ".project_root"
            try:
                lines = project_root.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                return []
            for line in lines:
                value = line.strip()
                if not value:
                    continue
                expanded = os.path.expanduser(value)
                if os.path.isabs(expanded):
                    return [expanded]
                return []
            return []
    except Exception:  # noqa: BLE001 - 元数据解析失败视为未知
        return []
    return []


def _excluded_by_rules(
    rules: object | None,
    source: str,
    path: Path,
) -> bool:
    """文件型来源是否命中排除规则；先看来源级与会话路径，再读项目元数据。"""
    if rules is None or getattr(rules, "invalid", False):
        return False
    if rules.matches_source(source):
        return True
    absolute = path if path.is_absolute() else path.absolute()
    if rules.matches_session(source, [str(absolute)]):
        return True
    projects = session_project_paths(source, path)
    if projects and rules.matches_project(source, projects):
        return True
    return False


def _session_files(root: Path, day: date, source: str) -> list[Path]:
    """当天可能有内容的会话文件。

    按 mtime 粗筛：``day`` 当天或被跨零点会话拖到次日的文件。真正的时间过滤
    在逐条消息上做，所以这一步宁可多取一点。
    """
    if not root.is_dir():
        return []
    next_day = day + timedelta(days=1)
    if source == "antigravity":
        candidates: list[Path] = sorted(
            root.glob("brain/*/.system_generated/logs/transcript.jsonl")
        )
    else:
        pattern = "*.jsonl" if source in ("claude", "codex") else "session-*.json"
        candidates = sorted(root.rglob(pattern))
    picked: list[Path] = []
    for path in candidates:
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, TZ).date()
        except OSError:
            continue
        if mtime in (day, next_day):
            picked.append(path)
    return picked


def extract(
    source: str,
    day: date,
    *,
    max_chars: int = MAX_TOTAL_CHARS,
    root: Path | None = None,
    rules: object | None = None,
) -> Materials:
    """提取某来源某天的对话文字。

    返回的 ``text`` 已经可以直接拼进提示词；超出 ``max_chars`` 会截断并标记。
    ``rules=None`` 表示不过滤；命中排除规则的文件在解析消息前跳过并计数。
    """
    if source not in SUPPORTED_SOURCES:
        raise ValueError(f"暂不支持从 {source} 提取会话记录")

    base = root or source_root(source)
    rows: list[Row] = []
    files = 0
    excluded = 0
    if source == "opencode":
        rows, files, excluded = _opencode_rows(base, day, rules=rules)
    elif source == "antigravity":
        roots = [base] if root is not None else _antigravity_roots()
        for folder in roots:
            for path in _session_files(folder, day, source):
                if _excluded_by_rules(rules, source, path):
                    excluded += 1
                    continue
                found = _antigravity_rows(path, day)
                if found:
                    files += 1
                    rows.extend(found)
    else:
        for path in _session_files(base, day, source):
            if _excluded_by_rules(rules, source, path):
                excluded += 1
                continue
            found = _gemini_rows(path, day) if source == "gemini" else _rows(path, day, source)
            if found:
                files += 1
                rows.extend(found)

    rows.sort(key=lambda row: row.ts)

    blocks: list[str] = []
    seen: set[tuple[str, str]] = set()
    total = 0
    user_count = 0
    assistant_count = 0
    truncated = False

    for row in rows:
        # 恢复/分叉的会话会把同一条消息写进多个文件，按 (消息 id, 正文) 去重
        key = (row.uid, row.text)
        if key in seen:
            continue
        seen.add(key)

        block = f"[{row.ts.strftime('%H:%M')}] {row.role}：\n{row.text}\n"
        if total + len(block) > max_chars:
            truncated = True
            break
        blocks.append(block)
        total += len(block)
        if row.role == "用户":
            user_count += 1
        else:
            assistant_count += 1

    if truncated:
        blocks.append("…（素材过长，后续省略）\n")

    return Materials(
        source=source,
        day=day,
        text="\n".join(blocks).strip(),
        files=files,
        user_messages=user_count,
        assistant_messages=assistant_count,
        truncated=truncated,
        excluded_sessions=excluded,
    )
