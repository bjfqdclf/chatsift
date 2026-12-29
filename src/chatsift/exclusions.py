"""本地会话排除规则：校验、规范化、匹配与跳过统计。

规则文件（``exclusions.json``）由用户手工维护，位于用户配置目录，不随知识库
迁移，也不进入同步；本模块只读取它，从不创建、改写或删除。规则匹配只看
来源、项目路径与会话路径，不读取会话正文。

状态文件（``exclusions-state.json``）只在发生排除时写入最近跳过的计数、来源、
日期与时间，权限 0600，原子替换，不含路径 / 会话 id / 正文。
"""

from __future__ import annotations

import fnmatch
import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from chatsift import config

SOURCES = ("claude", "codex", "opencode", "gemini", "antigravity")
RULE_KINDS = ("project", "session")
_WILDCARDS = "*?["


@dataclass(frozen=True)
class Rule:
    """一条已校验并规范化的规则。

    ``kind`` 为 ``None`` 表示来源级排除（只有 ``source``）；``project`` /
    ``session`` 规则的 ``source`` 可为 ``None``（对所有来源生效）。
    """

    source: str | None
    kind: str | None = None
    value: str | None = None

    def describe(self) -> str:
        """给 doctor 用的简短摘要，不包含会话正文。"""
        prefix = self.source or "全部来源"
        if self.kind is None:
            return f"{prefix} 来源级"
        return f"{prefix} {self.kind} {self.value}"


@dataclass
class RuleSet:
    """一次加载得到的规则集合；``invalid=True`` 时整份配置不生效。"""

    config_path: Path
    exists: bool
    rules: tuple[Rule, ...] = ()
    errors: list[str] = field(default_factory=list)
    invalid: bool = False

    def matches_source(self, source: str | None) -> bool:
        """来源级规则是否命中。"""
        if not source:
            return False
        normalized = str(source).strip().lower()
        return any(rule.kind is None and rule.source == normalized for rule in self.rules)

    def matches_project(self, source: str | None, paths: object) -> bool:
        """项目路径规则是否命中；``source`` 为空时忽略来源限定做保守匹配。"""
        return self._matches_kind("project", source, paths)

    def matches_session(self, source: str | None, paths: object) -> bool:
        """会话路径规则是否命中；``source`` 为空时忽略来源限定做保守匹配。"""
        return self._matches_kind("session", source, paths)

    def matches_any(
        self,
        source: str | None,
        *,
        project_paths: object = (),
        session_paths: object = (),
    ) -> bool:
        """任一规则命中即排除（来源级 / 项目 / 会话路径 OR）。"""
        return (
            self.matches_source(source)
            or self.matches_project(source, project_paths)
            or self.matches_session(source, session_paths)
        )

    def _matches_kind(self, kind: str, source: str | None, paths: object) -> bool:
        candidates = _candidate_paths(paths)
        if not candidates:
            return False
        normalized_source = str(source).strip().lower() if source else None
        for rule in self.rules:
            if rule.kind != kind or not rule.value:
                continue
            if normalized_source and rule.source is not None and rule.source != normalized_source:
                continue
            for candidate in candidates:
                if _match_path(rule.value, candidate):
                    return True
        return False

    def summary(self, limit: int = 3) -> str:
        """最多 ``limit`` 条规则摘要，单条超过 60 字符截断。"""
        parts: list[str] = []
        for rule in self.rules[:limit]:
            text = rule.describe()
            if len(text) > 60:
                text = text[:60] + "…"
            parts.append(text)
        if len(self.rules) > limit:
            parts.append("…")
        return "；".join(parts)


def _has_wildcard(value: str) -> bool:
    return any(char in value for char in _WILDCARDS)


def _normalize_rule_value(raw: str) -> str | None:
    """校验并规范化规则的路径值；非法返回 None。"""
    expanded = os.path.expanduser(raw)
    if not expanded or not os.path.isabs(expanded):
        return None
    normalized = os.path.normpath(expanded)
    if _has_wildcard(normalized):
        index = min(normalized.index(char) for char in _WILDCARDS if char in normalized)
        prefix = normalized[:index]
        rest = normalized[index:]
        if prefix and os.path.exists(prefix):
            real_prefix = os.path.realpath(prefix)
            if prefix.endswith("/") and not real_prefix.endswith("/"):
                real_prefix += "/"
            normalized = real_prefix + rest
        if len(normalized) > 1 and normalized.endswith("/"):
            normalized = normalized.rstrip("/") or "/"
        return normalized
    if os.path.exists(normalized):
        normalized = os.path.realpath(normalized)
    if len(normalized) > 1:
        normalized = normalized.rstrip("/") or "/"
    return normalized


def _normalize_candidate(raw: object) -> str | None:
    """规范化候选路径并 casefold；非绝对路径返回 None。"""
    if not isinstance(raw, (str, Path)):
        return None
    text = str(raw)
    if not text or "\x00" in text:
        return None
    expanded = os.path.expanduser(text)
    if not os.path.isabs(expanded):
        return None
    normalized = os.path.normpath(expanded)
    if os.path.exists(normalized):
        normalized = os.path.realpath(normalized)
    if len(normalized) > 1:
        normalized = normalized.rstrip("/") or "/"
    return normalized.casefold()


def _candidate_paths(paths: object) -> list[str]:
    if paths is None:
        return []
    if isinstance(paths, (str, Path)):
        items: list[object] = [paths]
    else:
        try:
            items = list(paths)  # type: ignore[arg-type]
        except TypeError:
            return []
    result: list[str] = []
    for item in items:
        normalized = _normalize_candidate(item)
        if normalized:
            result.append(normalized)
    return result


def _match_path(rule_value: str, candidate: str) -> bool:
    pattern = rule_value.casefold()
    if not _has_wildcard(rule_value):
        if pattern == candidate:
            return True
        if pattern == "/":
            return candidate.startswith("/")
        return candidate.startswith(pattern + "/")
    return fnmatch.fnmatchcase(candidate, pattern)


def _parse_rule(index: int, raw: object, errors: list[str]) -> Rule | None:
    label = f"rules[{index}]"
    if not isinstance(raw, dict):
        errors.append(f"{label}：规则必须是对象")
        return None

    source: str | None = None
    if "source" in raw:
        source_raw = raw.get("source")
        if not isinstance(source_raw, str):
            errors.append(f"{label}：source 必须是字符串")
            return None
        source = source_raw.strip().lower()
        if source not in SOURCES:
            errors.append(f"{label}：未知 source")
            return None

    has_kind = "kind" in raw
    has_value = "value" in raw
    if not has_kind and not has_value:
        if source is None:
            errors.append(f"{label}：缺少 source / kind / value")
            return None
        return Rule(source=source)

    if not has_kind or not has_value:
        errors.append(f"{label}：project/session 规则必须同时提供 kind 与 value")
        return None

    kind_raw = raw.get("kind")
    if not isinstance(kind_raw, str) or kind_raw.strip() not in RULE_KINDS:
        errors.append(f"{label}：kind 必须是 project 或 session")
        return None
    value_raw = raw.get("value")
    if not isinstance(value_raw, str) or not value_raw.strip():
        errors.append(f"{label}：value 必须是非空字符串")
        return None
    value = _normalize_rule_value(value_raw.strip())
    if value is None:
        errors.append(f"{label}：value 必须是绝对路径（可用 ~）")
        return None
    return Rule(source=source, kind=kind_raw.strip(), value=value)


def load_rules(path: Path | None = None) -> RuleSet:
    """读取并校验规则文件；每次调用重新读取，不做进程级缓存。"""
    config_path = Path(path) if path is not None else config.exclusions_config_path()
    if not config_path.exists():
        return RuleSet(config_path=config_path, exists=False)

    try:
        raw_text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return RuleSet(
            config_path=config_path,
            exists=True,
            errors=["无法读取配置文件"],
            invalid=True,
        )

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        return RuleSet(
            config_path=config_path,
            exists=True,
            errors=["JSON 格式无效"],
            invalid=True,
        )

    errors: list[str] = []
    if not isinstance(data, dict):
        return RuleSet(
            config_path=config_path,
            exists=True,
            errors=["顶层必须是 JSON 对象"],
            invalid=True,
        )
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        errors.append("version 必须为整数 1")
    rules_raw = data.get("rules")
    if not isinstance(rules_raw, list):
        errors.append("rules 必须是数组")
        rules_raw = []

    rules: list[Rule] = []
    for index, item in enumerate(rules_raw):
        parsed = _parse_rule(index, item, errors)
        if parsed is not None:
            rules.append(parsed)

    if errors:
        return RuleSet(
            config_path=config_path,
            exists=True,
            errors=errors,
            invalid=True,
        )
    return RuleSet(
        config_path=config_path,
        exists=True,
        rules=tuple(rules),
    )


# ---------------------------------------------------------------- 状态文件


def read_state(path: Path | None = None) -> dict:
    """读取跳过统计；缺失 / 损坏 / 字段类型非法时返回空字典，不抛异常。"""
    state_path = Path(path) if path is not None else config.exclusions_state_path()
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        return {}

    result: dict = {"version": 1}
    if "last_summarize" in data:
        item = data.get("last_summarize")
        if not _valid_summarize_state(item):
            return {}
        result["last_summarize"] = {
            "at": item["at"],
            "day": item["day"],
            "source": item["source"],
            "excluded": item["excluded"],
        }
    if "last_hook" in data:
        item = data.get("last_hook")
        if not _valid_hook_state(item):
            return {}
        result["last_hook"] = {"at": item["at"], "source": item["source"]}
    return result


def _valid_summarize_state(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("at"), str) or not isinstance(item.get("day"), str):
        return False
    if not isinstance(item.get("source"), str):
        return False
    excluded = item.get("excluded")
    return isinstance(excluded, int) and not isinstance(excluded, bool) and excluded >= 0


def _valid_hook_state(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    return isinstance(item.get("at"), str) and isinstance(item.get("source"), str)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write_state(data: dict, path: Path | None) -> None:
    """0600 临时文件 + os.replace 原子写；任何失败静默忽略。"""
    state_path = Path(path) if path is not None else config.exclusions_state_path()
    parent = state_path.parent
    if not parent.is_dir():
        return
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".exclusions-state.", dir=parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = -1
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp_name, state_path)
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


def record_summarize(
    day: date | str,
    source: str,
    excluded: int,
    *,
    path: Path | None = None,
) -> None:
    """记录最近一次总结的排除数量；保留已有 last_hook，写失败静默忽略。"""
    try:
        state = read_state(path)
        state["version"] = 1
        state["last_summarize"] = {
            "at": _now_iso(),
            "day": day.isoformat() if isinstance(day, date) else str(day),
            "source": str(source).strip().lower() or "unknown",
            "excluded": int(excluded),
        }
        _write_state(state, path)
    except Exception:  # noqa: BLE001 - 统计失败绝不阻断总结
        return


def record_hook(source: str | None = None, *, path: Path | None = None) -> None:
    """记录最近一次 hook 跳过；保留已有 last_summarize，写失败静默忽略。"""
    try:
        state = read_state(path)
        state["version"] = 1
        normalized = (source or "").strip().lower() or "unknown"
        state["last_hook"] = {"at": _now_iso(), "source": normalized}
        _write_state(state, path)
    except Exception:  # noqa: BLE001 - 统计失败绝不阻断 hook
        return
