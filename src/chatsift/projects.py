"""项目元数据治理：词典、别名 / 重命名、时间线、回填与来源笔记规范化。

项目名的基础归一化在 :func:`chatsift.parse.normalize_projects`；本模块在其上叠加
用户维护的别名表（保存在数据根 ``.chatsift-projects.json``，只有显式执行
``sift projects alias`` / ``rename`` 才会创建），并提供跨日期视图与批量维护命令。

所有写盘操作都先备份旧文件到 ``<数据根>/.backups/projects/<时间戳>/``，再批量原子
替换；``dry_run`` 不写盘、也不改别名表。搜索 / 词典 / 时间线只读。
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from chatsift.parse import normalize_projects, parse_frontmatter
from chatsift.vault import (
    compiled_dir,
    data_root,
    day_dir,
    layout,
    wiki_summary_path,
    write_texts_atomic,
)

REGISTRY_NAME = ".chatsift-projects.json"
PROJECT_BACKUP_DIR = "projects"
PROJECT_BACKUP_KEEP = 20

_DATE_FILE_RE = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})\.md$")
_WIKI_PREFIXES = ("concepts/", "entities/", "skills/", "synthesis/")

# 路径字符串 -> (mtime_ns, size, raw aliases)
_REGISTRY_RAW_CACHE: dict[str, tuple[int, int, dict[str, str]]] = {}


class ProjectError(ValueError):
    """项目名 / 别名校验失败。"""


# ---------------------------------------------------------------------------
# 别名表
# ---------------------------------------------------------------------------


def registry_path(root: Path | None = None) -> Path:
    """项目别名表路径（位于数据根，不写进 wiki/raw 内容目录）。"""
    return data_root(root) / REGISTRY_NAME


def clear_registry_cache() -> None:
    _REGISTRY_RAW_CACHE.clear()


def _read_registry_json(root: Path | None = None) -> dict[str, str]:
    try:
        path = registry_path(root)
    except SystemExit:
        return {}
    try:
        stat = path.stat()
    except OSError:
        _REGISTRY_RAW_CACHE.pop(str(path), None)
        return {}
    key = str(path)
    cached = _REGISTRY_RAW_CACHE.get(key)
    if cached is not None and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        return dict(cached[2])
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    raw = payload.get("aliases") if isinstance(payload, dict) else None
    aliases: dict[str, str] = {}
    if isinstance(raw, dict):
        for alias, canonical in raw.items():
            if not isinstance(alias, str) or not isinstance(canonical, str):
                continue
            alias_norm = normalize_projects([alias])
            canonical_norm = normalize_projects([canonical])
            if alias_norm and canonical_norm:
                aliases[alias_norm[0]] = canonical_norm[0]
    _REGISTRY_RAW_CACHE[key] = (stat.st_mtime_ns, stat.st_size, aliases)
    return dict(aliases)


def load_aliases(root: Path | None = None) -> dict[str, str]:
    """返回 ``casefold(别名) -> canonical``；缺失 / 坏文件按空表处理。"""
    raw = _read_registry_json(root)
    return {alias.casefold(): canonical for alias, canonical in raw.items()}


def aliases_display(root: Path | None = None) -> list[tuple[str, str]]:
    """返回按别名排序的 ``(原始别名写法, canonical)`` 列表。"""
    raw = _read_registry_json(root)
    return sorted(raw.items(), key=lambda item: item[0].casefold())


def _resolve(name: str, aliases: dict[str, str]) -> str:
    current = name
    seen: set[str] = set()
    while True:
        key = current.casefold()
        if key in seen:
            break
        seen.add(key)
        nxt = aliases.get(key)
        if not nxt or nxt.casefold() == key:
            break
        current = nxt
    return current


def apply_aliases(projects: list[str], aliases: dict[str, str]) -> list[str]:
    """把已归一化的项目列表按别名表解析、去重，保留首次写法和顺序。"""
    result: list[str] = []
    seen: set[str] = set()
    for name in projects:
        resolved = _resolve(name, aliases)
        normalized = normalize_projects([resolved])
        if not normalized:
            continue
        final = normalized[0]
        key = final.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(final)
    return result


def canonicalize_projects(value: object, root: Path | None = None) -> list[str]:
    """归一化 + 别名解析后的项目列表（唯一对外入口）。"""
    return apply_aliases(normalize_projects(value), load_aliases(root))


def validate_project_name(value: object) -> str:
    """校验单个项目名；空 / 占位词 / 非字符串抛 :class:`ProjectError`。"""
    if not isinstance(value, str):
        raise ProjectError("项目名无效：不能为空、纯空白或占位词")
    normalized = normalize_projects([value])
    if not normalized:
        raise ProjectError("项目名无效：不能为空、纯空白或占位词")
    return normalized[0]


def normalize_filter_names(value: object, root: Path | None = None) -> list[str]:
    """把搜索过滤参数转成项目名列表。

    字符串按单个项目处理（不按逗号拆分，也不把逗号列表当成多个）；列表 / 元组 /
    集合逐项按单项目处理，忽略非字符串与空 / 占位值，并按别名解析去重保序。
    """
    if value is None:
        return []
    if isinstance(value, str):
        raw_items: list[object] = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_items = list(value)
    else:
        return []
    names: list[str] = []
    for raw in raw_items:
        if not isinstance(raw, str):
            continue
        normalized = normalize_projects([raw])
        if normalized:
            names.append(normalized[0])
    return apply_aliases(names, load_aliases(root))


def project_filter_keys(value: object, root: Path | None = None) -> frozenset[str]:
    """搜索过滤参数的 casefold 集合；空 / 占位词返回空集合（不过滤）。"""
    return frozenset(name.casefold() for name in normalize_filter_names(value, root))


def _save_aliases(raw: dict[str, str], root: Path | None = None) -> Path:
    path = registry_path(root)
    if not raw:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        _REGISTRY_RAW_CACHE.pop(str(path), None)
        return path
    payload = {"version": 1, "aliases": dict(sorted(raw.items(), key=lambda item: item[0].casefold()))}
    write_texts_atomic({path: json.dumps(payload, ensure_ascii=False, indent=2) + "\n"})
    _REGISTRY_RAW_CACHE.pop(str(path), None)
    return path


def add_alias(alias: str, canonical: str, root: Path | None = None) -> bool:
    """添加 / 更新别名，返回是否发生变化。

    若已有别名链（``X -> alias``）会一起归并到新的 canonical；形成循环时抛
    :class:`ProjectError`。把别名指向自身视为移除该别名。
    """
    alias_name = validate_project_name(alias)
    canonical_name = validate_project_name(canonical)
    raw = _read_registry_json(root)
    a_key = alias_name.casefold()
    if canonical_name.casefold() == a_key:
        key = next((k for k in raw if k.casefold() == a_key), None)
        if key is not None:
            raw.pop(key, None)
            _save_aliases(raw, root)
            return True
        return False

    # 解析 canonical 最终指向（若它本身是别名则顺着走），同时检测循环。
    target = canonical_name
    seen: set[str] = set()
    while True:
        key = target.casefold()
        if key == a_key:
            raise ProjectError(f"别名会形成循环：{alias_name} → {canonical_name}")
        if key in seen:
            raise ProjectError(f"别名会形成循环：{alias_name} → {canonical_name}")
        seen.add(key)
        aliases = {k.casefold(): v for k, v in raw.items()}
        nxt = aliases.get(key)
        if not nxt or nxt.casefold() == key:
            target = nxt or target
            break
        target = nxt
    if target.casefold() == a_key:
        raise ProjectError(f"别名会形成循环：{alias_name} → {canonical_name}")

    changed = False
    # 去掉大小写重复的旧键
    for key in [k for k in raw if k.casefold() == a_key and k != alias_name]:
        raw.pop(key)
        changed = True
    # 其他链上经过 alias 的别名改指向 target，保留链式合并结果
    aliases = {k.casefold(): v for k, v in raw.items()}

    def chain_hits_alias(value: str) -> bool:
        current = value
        seen: set[str] = set()
        while True:
            key = current.casefold()
            if key == a_key:
                return True
            if key in seen:
                return False
            seen.add(key)
            nxt = aliases.get(key)
            if not nxt or nxt.casefold() == key:
                return False
            current = nxt

    for key in list(raw):
        if key.casefold() == a_key:
            continue
        if chain_hits_alias(raw[key]):
            if raw[key] != target:
                raw[key] = target
                changed = True
    if raw.get(alias_name) != target:
        raw[alias_name] = target
        changed = True
    if not changed:
        return False
    _save_aliases(raw, root)
    return True


def remove_alias(alias: str, root: Path | None = None) -> bool:
    alias_name = validate_project_name(alias)
    raw = _read_registry_json(root)
    keys = [key for key in raw if key.casefold() == alias_name.casefold()]
    if not keys:
        return False
    for key in keys:
        raw.pop(key)
    _save_aliases(raw, root)
    return True


# ---------------------------------------------------------------------------
# frontmatter 重写与备份
# ---------------------------------------------------------------------------


def set_projects_field(content: str, projects: list[str], *, empty: str = "remove") -> str:
    """替换 / 插入 / 移除 frontmatter 的 ``projects``，其余内容逐字节保留。

    ``empty="remove"`` 空列表移除该键；``empty="list"`` 空列表写 ``projects: []``。
    """
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return content
    end = next(
        (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
        None,
    )
    if end is None:
        return content

    if projects:
        block = ["projects:", *(f"  - {project}" for project in projects)]
    elif empty == "list":
        block = ["projects: []"]
    else:
        block = []

    out = [lines[0]]
    index = 1
    replaced = False
    insert_at: int | None = None
    while index < end:
        if re.match(r"^\s*projects\s*:", lines[index]):
            if insert_at is None:
                insert_at = len(out)
            index += 1
            while index < end and (
                lines[index].startswith((" ", "\t"))
                or lines[index].startswith("- ")
            ):
                index += 1
            if not replaced:
                out.extend(block)
                replaced = True
            continue
        out.append(lines[index])
        index += 1
    if not replaced:
        if insert_at is not None:
            out[insert_at:insert_at] = block
        elif block:
            out.extend(block)
    out.extend(lines[end:])
    trailing = "\n" if content.endswith("\n") else ""
    return "\n".join(out) + trailing


def _backup_and_write(
    changes: dict[Path, str],
    *,
    root: Path | None = None,
    dry_run: bool = False,
) -> tuple[list[Path], Path | None]:
    """备份旧文件后批量原子写；返回（备份相对目标列表? 实际是写入路径, 备份目录）。"""
    if not changes:
        return [], None
    base = data_root(root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder_root = base / ".backups" / PROJECT_BACKUP_DIR
    folder = folder_root / stamp
    suffix = 2
    while folder.exists():
        folder = folder_root / f"{stamp}-{suffix}"
        suffix += 1
    backup: Path | None = None
    for path in changes:
        if not path.is_file():
            continue
        try:
            relative = path.relative_to(base)
        except ValueError:
            relative = Path(path.name)
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        backup = folder
    if dry_run:
        # dry-run 不建备份目录；上面按需创建的备份也要清掉
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return list(changes), None
    # 清理旧备份（最多保留 20 份时间戳目录）
    if folder_root.is_dir():
        stamps = sorted(path for path in folder_root.iterdir() if path.is_dir())
        for old in stamps[:-PROJECT_BACKUP_KEEP]:
            shutil.rmtree(old, ignore_errors=True)
    written = write_texts_atomic(changes)
    return written, backup


@dataclass
class ProjectMaintenanceResult:
    """批量维护 / 规范化 / 回填 / 重命名的结果。"""

    action: str
    changed: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    backup: Path | None = None
    dry_run: bool = False
    details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "dry_run": self.dry_run,
            "changed": [str(path) for path in self.changed],
            "skipped": [str(path) for path in self.skipped],
            "backup": str(self.backup) if self.backup else None,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# 文件扫描
# ---------------------------------------------------------------------------


def _is_hidden(relative: Path) -> bool:
    return any(part.startswith(".") for part in relative.parts)


def _iter_source_notes(root: Path | None = None) -> list[Path]:
    base = data_root(root)
    sessions = base / layout().sessions
    if not sessions.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(sessions.rglob("*.md")):
        try:
            relative = path.relative_to(sessions)
        except ValueError:
            continue
        if _is_hidden(relative) or path.name.startswith("_"):
            continue
        if path.is_file():
            found.append(path)
    return found


def _iter_digest_files(root: Path | None = None) -> list[Path]:
    base = data_root(root)
    found: list[Path] = []
    for folder in (base / layout().sources, base / layout().todo):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if _DATE_FILE_RE.match(path.name) and path.is_file():
                if path not in found:
                    found.append(path)
    return found


def _iter_wiki_pages(root: Path | None = None) -> list[Path]:
    base = compiled_dir(root=root)
    if not base.is_dir():
        return []
    found: list[Path] = []
    for prefix in _WIKI_PREFIXES:
        folder = base / prefix.rstrip("/")
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.md")):
            try:
                relative = path.relative_to(base).as_posix()
            except ValueError:
                continue
            if relative.startswith(".backups/") or _is_hidden(Path(relative)):
                continue
            if path.is_file():
                found.append(path)
    return sorted(found)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _digest_day(path: Path) -> date | None:
    matched = _DATE_FILE_RE.match(path.name)
    if not matched:
        return None
    try:
        return date.fromisoformat(matched.group("day"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 来源笔记规范化重写
# ---------------------------------------------------------------------------


def normalize_source_notes(
    *, root: Path | None = None, dry_run: bool = False
) -> ProjectMaintenanceResult:
    """把来源笔记 frontmatter 的 ``projects`` 重写为归一化 + 别名后的块列表。

    有 ``projects`` 键但值为占位 / 空时改写为 ``projects: []``；没有该键的笔记
    不凭空添加。仅内容确实变化的文件才写盘（先备份、原子批量替换）。
    """
    aliases = load_aliases(root)
    changes: dict[Path, str] = {}
    result = ProjectMaintenanceResult(action="normalize", dry_run=dry_run)
    for path in _iter_source_notes(root):
        text = _read_text(path)
        if text is None:
            result.skipped.append(path)
            continue
        meta, _ = parse_frontmatter(text)
        if "projects" not in meta:
            result.skipped.append(path)
            continue
        raw_projects = meta.get("projects")
        projects = apply_aliases(normalize_projects(raw_projects), aliases)
        updated = set_projects_field(text, projects, empty="list")
        if updated == text:
            result.skipped.append(path)
            continue
        changes[path] = updated
        result.details.append(
            {
                "path": str(path),
                "before": normalize_projects(raw_projects),
                "after": projects,
            }
        )
    if changes:
        written, backup = _backup_and_write(changes, root=root, dry_run=dry_run)
        result.changed = written
        result.backup = backup
    return result


# ---------------------------------------------------------------------------
# 项目重命名 / 别名合并（重写现有文件）
# ---------------------------------------------------------------------------


def _replace_project_names(
    raw_projects: list[str], old_key: set[str], new_name: str, aliases: dict[str, str]
) -> tuple[list[str], bool]:
    replaced = False
    out: list[str] = []
    for name in raw_projects:
        # 先按原始名命中，再按别名后的 canonical 命中
        candidates = {name.casefold(), _resolve(name, aliases).casefold()}
        if candidates & old_key:
            out.append(new_name)
            replaced = True
        else:
            out.append(name)
    return apply_aliases(out, aliases), replaced


def rename_project(
    old: str, new: str, *, root: Path | None = None, dry_run: bool = False
) -> ProjectMaintenanceResult:
    """把现有文件中的项目 ``old`` 重命名为 ``new``，并记录 ``old -> new`` 别名。"""
    old_name = validate_project_name(old)
    new_name = validate_project_name(new)
    if old_name.casefold() == new_name.casefold():
        raise ProjectError(f"新旧项目名相同：{old_name}")
    aliases = load_aliases(root)
    old_canonical = _resolve(old_name, aliases)
    old_key = {old_name.casefold(), old_canonical.casefold()}
    new_canonical = _resolve(new_name, aliases)
    if new_canonical.casefold() == old_name.casefold():
        raise ProjectError(f"别名会形成循环：{old_name} → {new_name}")
    changes: dict[Path, str] = {}
    result = ProjectMaintenanceResult(action="rename", dry_run=dry_run)

    targets: list[tuple[Path, str]] = [
        *((path, "list") for path in _iter_source_notes(root)),
        *((path, "list") for path in _iter_digest_files(root)),
        *((path, "remove") for path in _iter_wiki_pages(root)),
    ]
    for path, empty_mode in targets:
        text = _read_text(path)
        if text is None:
            result.skipped.append(path)
            continue
        meta, _ = parse_frontmatter(text)
        if "projects" not in meta:
            result.skipped.append(path)
            continue
        raw = normalize_projects(meta.get("projects"))
        updated_projects, replaced = _replace_project_names(raw, old_key, new_canonical, aliases)
        if not replaced:
            result.skipped.append(path)
            continue
        updated_text = set_projects_field(text, updated_projects, empty=empty_mode)
        if updated_text == text:
            result.skipped.append(path)
            continue
        changes[path] = updated_text
        result.details.append(
            {"path": str(path), "before": raw, "after": updated_projects}
        )

    if changes and not dry_run:
        written, backup = _backup_and_write(changes, root=root, dry_run=False)
        result.changed = written
        result.backup = backup
        # 写盘成功后再记账，避免失败时把别名指向尚未改写的数据
        add_alias(old_canonical, new_name, root=root)
    elif changes:
        result.changed = list(changes)
    # 即使没有文件需要改写，也允许记录别名映射
    if not dry_run and not changes:
        add_alias(old_canonical, new_name, root=root)
    return result


# ---------------------------------------------------------------------------
# 旧页面批量回填
# ---------------------------------------------------------------------------


def _summary_projects(day: date, root: Path | None, cache: dict[date, list[str]]) -> list[str]:
    if day in cache:
        return cache[day]
    path = wiki_summary_path(day, root=root)
    projects: list[str] = []
    text = _read_text(path) if path.is_file() else None
    if text:
        meta, _ = parse_frontmatter(text)
        projects = normalize_projects(meta.get("projects"))
    cache[day] = projects
    return projects


def _source_note_projects(day: date, root: Path | None) -> list[str]:
    """某天来源会话笔记的归一化项目（按来源文件名排序）。"""
    folder = day_dir(day, root=root)
    if not folder.is_dir():
        return []
    names: set[str] = set()
    for path in sorted(folder.glob("*.md")):
        if path.name.startswith("_"):
            continue
        text = _read_text(path)
        if not text:
            continue
        meta, _ = parse_frontmatter(text)
        names.update(normalize_projects(meta.get("projects")))
    return normalize_projects(sorted(names))


def backfill_projects(
    *, root: Path | None = None, dry_run: bool = False, scope: str = "all"
) -> ProjectMaintenanceResult:
    """按来源日汇总 / 来源笔记回填旧 Wiki 页面与每日汇总的 ``projects``。

    - ``scope="wiki"``：编译页按 ``sources`` 里的日期继承当天汇总项目（旧页已有值在前）；
    - ``scope="daily"``：每日汇总 / 待办汇总按当天来源笔记合并项目；
    - ``scope="all"``：两者都做。

    已有非空项目始终保留；派生为空时不新增也不删除已有键。仅写内容变化的文件。
    """
    if scope not in ("wiki", "daily", "all"):
        raise ProjectError(f"未知回填范围：{scope}")
    aliases = load_aliases(root)
    summary_cache: dict[date, list[str]] = {}
    changes: dict[Path, str] = {}
    result = ProjectMaintenanceResult(action="backfill", dry_run=dry_run)

    if scope in ("wiki", "all"):
        # 延迟导入避免 compile ↔ projects 的模块级循环
        from chatsift.compile import _page_sources, _source_days

        for path in _iter_wiki_pages(root):
            text = _read_text(path)
            if text is None:
                result.skipped.append(path)
                continue
            meta, _ = parse_frontmatter(text)
            existing_raw = normalize_projects(meta.get("projects"))
            existing = apply_aliases(existing_raw, aliases)
            derived: list[str] = []
            for day in _source_days(_page_sources(meta)):
                derived.extend(
                    apply_aliases(_summary_projects(day, root, summary_cache), aliases)
                )
            merged = apply_aliases([*existing, *derived], aliases)
            if not merged or normalize_projects(meta.get("projects")) == merged:
                result.skipped.append(path)
                continue
            updated = set_projects_field(text, merged, empty="remove")
            if updated == text:
                result.skipped.append(path)
                continue
            changes[path] = updated
            result.details.append(
                {"path": str(path), "before": existing_raw, "after": merged}
            )

    if scope in ("daily", "all"):
        base = data_root(root)
        for folder in (base / layout().sources, base / layout().todo):
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.md")):
                day = _digest_day(path)
                if day is None:
                    continue
                text = _read_text(path)
                if text is None:
                    result.skipped.append(path)
                    continue
                meta, _ = parse_frontmatter(text)
                existing_raw = normalize_projects(meta.get("projects"))
                existing = apply_aliases(existing_raw, aliases)
                derived = apply_aliases(_source_note_projects(day, root), aliases)
                merged = apply_aliases([*existing, *derived], aliases)
                if not merged or normalize_projects(meta.get("projects")) == merged:
                    result.skipped.append(path)
                    continue
                updated = set_projects_field(text, merged, empty="list")
                if updated == text:
                    result.skipped.append(path)
                    continue
                changes[path] = updated
                result.details.append(
                    {"path": str(path), "before": existing_raw, "after": merged}
                )

    if changes:
        written, backup = _backup_and_write(changes, root=root, dry_run=dry_run)
        result.changed = written
        result.backup = backup
    return result


# ---------------------------------------------------------------------------
# 项目词典 / 使用量
# ---------------------------------------------------------------------------


def _daily_docs(root: Path | None = None) -> list[Any]:
    # 延迟导入：search 依赖本模块
    from chatsift import search as search_mod

    docs, _ = search_mod._collect_daily_docs(data_root(root))
    return docs


def _wiki_pages(root: Path | None = None) -> list[Any]:
    from chatsift.wiki_index import WikiIndex

    index = WikiIndex(compiled_dir(root=root) if root is not None else None)
    return index.pages()


def project_usage(root: Path | None = None) -> list[dict[str, Any]]:
    """统计所有项目在 Wiki 页与每日笔记中的出现次数（按次数降序、名称升序）。"""
    aliases = load_aliases(root)
    counts: dict[str, dict[str, Any]] = {}

    def record(name: str, scope: str) -> None:
        key = name.casefold()
        slot = counts.setdefault(key, {"name": name, "count": 0, "wiki": 0, "daily": 0})
        slot["count"] += 1
        slot[scope] += 1

    for page in _wiki_pages(root):
        for name in apply_aliases(list(page.projects), aliases):
            record(name, "wiki")
    for doc in _daily_docs(root):
        for name in apply_aliases(list(doc.projects), aliases):
            record(name, "daily")

    # 别名表里的 canonical 即使暂无文件也进入词典
    for canonical in aliases.values():
        key = canonical.casefold()
        counts.setdefault(key, {"name": canonical, "count": 0, "wiki": 0, "daily": 0})
    return sorted(counts.values(), key=lambda item: (-int(item["count"]), item["name"].casefold()))


def project_dictionary(root: Path | None = None) -> list[str]:
    """全部已知项目词典（无需先命中搜索），次数高者在前、同次数按名称排序。"""
    return [str(item["name"]) for item in project_usage(root)]


def project_timeline(
    project: str, *, root: Path | None = None, limit: int | None = None
) -> dict[str, Any]:
    """项目级跨日期时间线：Wiki 页 + 每日笔记，按日期降序、路径升序。"""
    from chatsift.compile import _source_days

    aliases = load_aliases(root)
    canonical_list = apply_aliases([validate_project_name(project)], aliases)
    canonical = canonical_list[0]
    key = canonical.casefold()

    entries: list[dict[str, Any]] = []
    wiki_base = compiled_dir(root=root) if root is not None else None
    for page in _wiki_pages(root):
        projects = apply_aliases(list(page.projects), aliases)
        if key not in {name.casefold() for name in projects}:
            continue
        days = _source_days(list(page.sources))
        day = days[0].isoformat() if days else page.updated
        entries.append(
            {
                "day": day,
                "scope": "wiki",
                "kind": page.kind,
                "title": page.title,
                "path": str((wiki_base / page.relative).absolute())
                if wiki_base is not None
                else str((wiki_root_path() / page.relative).absolute()),
                "relative": page.relative,
                "projects": projects,
            }
        )
    for doc in _daily_docs(root):
        projects = apply_aliases(list(doc.projects), aliases)
        if key not in {name.casefold() for name in projects}:
            continue
        entries.append(
            {
                "day": doc.day or doc.updated,
                "scope": "daily",
                "kind": doc.kind,
                "title": doc.title,
                "path": doc.path,
                "relative": doc.relative,
                "projects": projects,
            }
        )
    ordered = sorted(entries, key=lambda item: str(item["path"]))
    ordered.sort(key=lambda item: str(item["day"]), reverse=True)
    total = len(ordered)
    selected = ordered[:limit] if limit and limit > 0 else ordered
    return {
        "project": canonical,
        "total": total,
        "entries": selected,
        "truncated": len(selected) < total,
    }


def wiki_root_path() -> Path:
    """当前 Wiki 根目录（尊重 ``SIFT_WIKI_DIR``）。"""
    from chatsift.wiki_index import wiki_root

    return wiki_root()


def render_timeline(payload: dict[str, Any]) -> str:
    """项目时间线的纯文本渲染。"""
    entries = list(payload.get("entries") or [])
    project = str(payload.get("project") or "")
    total = int(payload.get("total") or len(entries))
    labels = {
        "concept": "概念",
        "entity": "实体",
        "skill": "技能",
        "synthesis": "合成",
        "session": "每日笔记",
        "todo": "待办",
        "daily-source": "日汇总",
    }
    lines = [f"项目「{project}」时间线：共 {total} 条"]
    if not entries:
        lines.append("没有找到该项目的记录。")
        return "\n".join(lines)
    current_day = None
    for entry in entries:
        day = str(entry.get("day") or "未知日期")
        if day != current_day:
            current_day = day
            lines.append("")
            lines.append(f"## {day}")
        label = labels.get(str(entry.get("kind") or ""), str(entry.get("kind") or ""))
        lines.append(
            f"- [{label}] {entry.get('title', '')} · {entry.get('path', '')}"
        )
    if payload.get("truncated"):
        lines.append("")
        lines.append("… 结果已按 --limit 截断")
    return "\n".join(lines)


__all__ = [
    "PROJECT_BACKUP_DIR",
    "PROJECT_BACKUP_KEEP",
    "REGISTRY_NAME",
    "ProjectError",
    "ProjectMaintenanceResult",
    "add_alias",
    "aliases_display",
    "apply_aliases",
    "backfill_projects",
    "canonicalize_projects",
    "clear_registry_cache",
    "load_aliases",
    "normalize_filter_names",
    "normalize_source_notes",
    "project_dictionary",
    "project_filter_keys",
    "project_timeline",
    "project_usage",
    "registry_path",
    "remove_alias",
    "rename_project",
    "render_timeline",
    "set_projects_field",
    "validate_project_name",
]
