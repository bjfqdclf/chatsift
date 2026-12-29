"""Wiki 编译：把 ``DailySiftWiki/<日期>.md`` 编译成按概念组织的 ``SiftWiki/`` 页面。

流程：

1. 读当天汇总（没有则回退读 Daily 各来源）；
2. 只取问答 / 知识点 / 技能 / 决策 / 代码；
3. 扫描现有 ``SiftWiki/**/*.md``，按标签与标题做轻量匹配，带少量相关页全文；
4. 让模型输出 JSON（整页重写 + 变更日志）；
5. 校验路径与 frontmatter，备份后写入，追加 ``SiftWiki/log.md``。

幂等：``SiftWiki/.state.json`` 记录每天编译时的输入 hash，没变就跳过。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from threading import Event

from chatsift import api, kb, secrets_guard, wiki_link, wiki_map
from chatsift.digest import (
    _render_code,
    _render_decisions,
    _render_knowledge,
    _render_qa,
    _render_skills,
)
from chatsift.parse import parse_frontmatter, parse_summary
from chatsift.progress import StageFn, notify
from chatsift.projects import canonicalize_projects
from chatsift.schemas import SessionSummary
from chatsift.skills import render_body
from chatsift.vault import (
    append_compiled_log,
    compiled_dir,
    day_dir,
    todo_summary_path,
    wiki_summary_path,
    write_compiled_pages,
    write_text_atomic,
    write_texts_atomic,
)
from chatsift.wiki_index import ALLOWED_PREFIXES, KIND_LABELS, KIND_ORDER, WikiIndex

SKILL_NAME = "sift-wiki-compile"
MAX_PAGE_CHARS = 20000
MAX_RELATED = 5
RELATED_CHARS = 4000

_FENCE_WRAP = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.DOTALL)


class CompileError(RuntimeError):
    """编译失败：没素材、模型不可用、输出不是合法 JSON、路径越界等。"""


class CompileConflictError(CompileError):
    """模型生成期间目标页被手工改动：整批暂停，不写盘、不记成功状态。"""

    def __init__(self, conflicts: list[str]) -> None:
        self.conflicts = conflicts
        detail = "\n".join(f"- {item}" for item in conflicts)
        super().__init__(
            "编译期间目标页面有手工改动，已暂停本批写入（未写盘、未记成功状态，重跑可重新生成）：\n"
            f"{detail}"
        )


@dataclass
class CompileResult:
    """一次编译的结果。"""

    date: date
    pages: list[Path] = field(default_factory=list)
    skipped: bool = False
    log: str = ""
    prompt: str | None = None
    input_chars: int = 0
    output_chars: int = 0
    linked: list[str] = field(default_factory=list)
    secret_report: secrets_guard.SecretReport = secrets_guard.EMPTY_REPORT


# ---------------------------------------------------------------------------
# 输入
# ---------------------------------------------------------------------------


def _source_markdown(target: date) -> str:
    """优先读当天汇总；没有就回退把 Daily 各来源拼起来。"""
    summary = wiki_summary_path(target)
    if summary.is_file():
        return summary.read_text(encoding="utf-8")

    folder = day_dir(target)
    notes = (
        [path for path in sorted(folder.glob("*.md")) if not path.name.startswith("_")]
        if folder.is_dir()
        else []
    )
    if not notes:
        raise CompileError(
            f"{target.isoformat()} 没有可编译的内容：先跑 sift digest 生成 DailySiftWiki"
        )
    return "\n\n---\n\n".join(path.read_text(encoding="utf-8") for path in notes)


def _has_entries(summary: SessionSummary) -> bool:
    return bool(
        summary.qa
        or summary.knowledge
        or summary.skills
        or summary.decisions
        or summary.code_snippets
    )


def _render_entries(summary: SessionSummary) -> str:
    sections = (
        ("知识点", _render_knowledge(summary.knowledge)),
        ("问答", _render_qa(summary.qa)),
        ("技能", _render_skills(summary.skills)),
        ("决策", _render_decisions(summary.decisions)),
        ("代码", _render_code(summary.code_snippets)),
    )
    parts = [f"## {title}\n\n" + "\n".join(lines) for title, lines in sections if lines]
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# 现有页面索引
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PageInfo:
    relative: str
    title: str
    tags: tuple[str, ...]
    text: str
    updated: str = ""


def _scan_pages(root: Path) -> list[PageInfo]:
    if not root.is_dir():
        return []
    pages: list[PageInfo] = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        if relative.startswith(".backups/") or relative in ("index.md", "log.md"):
            continue
        # 只索引真正的知识页：templates / sources / overview / map 不参与编译
        if not relative.startswith(ALLOWED_PREFIXES):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        meta, _ = parse_frontmatter(text)
        tags = meta.get("tags")
        if isinstance(tags, str):
            tags = [part.strip() for part in tags.split(",") if part.strip()]
        pages.append(
            PageInfo(
                relative=relative,
                title=str(meta.get("title") or path.stem),
                tags=tuple(str(tag) for tag in (tags or [])),
                text=text,
                updated=str(meta.get("updated") or "").strip(),
            )
        )
    return pages


def _tokens(summary: SessionSummary) -> set[str]:
    tokens: set[str] = set()
    for item in summary.qa:
        tokens.update(tag.lstrip("#").lower() for tag in item.tags)
    for item in summary.knowledge:
        tokens.add(item.concept.lower())
    for item in summary.skills:
        tokens.add(item.name.lower())
    return {token for token in tokens if token}


def _score(page: PageInfo, tokens: set[str]) -> int:
    page_tags = {tag.lstrip("#").lower() for tag in page.tags}
    title = page.title.lower()
    score = 0
    for token in tokens:
        if token in page_tags:
            score += 3
        if token and (token in title or title in token):
            score += 2
        if any(token in tag or tag in token for tag in page_tags if tag):
            score += 1
    return score


def _related_pages(pages: list[PageInfo], summary: SessionSummary) -> list[PageInfo]:
    tokens = _tokens(summary)
    scored = [(_score(page, tokens), page) for page in pages]
    scored = [(score, page) for score, page in scored if score > 0]
    scored.sort(key=lambda item: (-item[0], item[1].relative))
    return [page for _, page in scored[:MAX_RELATED]]


CATALOG_LIMIT = 200


def _catalog(pages: list[PageInfo], tokens: set[str] | None = None) -> str:
    """现有页面清单：路径 + 标题。

    页数超过 ``CATALOG_LIMIT`` 时按当天标签 / 标题相关度截断，避免提示词
    随库体积无限增长；截断时注明还有多少页没列出。
    """
    if not pages:
        return "（还没有任何页面）"
    shown = pages
    hidden = 0
    if len(pages) > CATALOG_LIMIT:
        # 先按更新时间倒序，再按相关度稳定排序：相关度相同时新的在前
        by_date = sorted(pages, key=lambda page: (page.updated, page.relative), reverse=True)
        ranked = sorted(by_date, key=lambda page: -_score(page, tokens or set()))
        shown = ranked[:CATALOG_LIMIT]
        hidden = len(pages) - CATALOG_LIMIT
    lines = [f"- `{page.relative}` — {page.title}" for page in shown]
    if hidden:
        lines.append(
            f"- …另有 {hidden} 页未列出（按相关度截断；需要时查 `wiki/index.md` 或用标签检索）"
        )
    return "\n".join(lines)


def _build_prompt(
    target: date,
    entries: str,
    related: list[PageInfo],
    catalog: str,
) -> str:
    body = render_body(SKILL_NAME, date=target.isoformat())
    parts = [body, "## 当天新增条目\n", entries]

    if related:
        parts.append("\n## 相关现有页面\n")
        for page in related:
            text = page.text
            if len(text) > RELATED_CHARS:
                text = text[:RELATED_CHARS] + "\n…（已截断）"
            parts.append(f"### {page.relative}\n\n{text}\n")

    parts.append("\n## 现有页面清单\n")
    parts.append(catalog)
    parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 输出校验与写入
# ---------------------------------------------------------------------------


def _strip_outer_fence(text: str) -> str:
    matched = _FENCE_WRAP.match(text.strip())
    return matched.group(1) if matched else text.strip()


def _validate_relative(relative: object) -> str:
    if not isinstance(relative, str) or not relative.strip():
        raise CompileError("页面缺少 path")
    path = relative.strip()
    if path.startswith("/") or ".." in Path(path).parts:
        raise CompileError(f"页面路径越界：{path}")
    if not path.endswith(".md") or not path.startswith(ALLOWED_PREFIXES):
        allowed = " / ".join(prefix.rstrip("/") for prefix in ALLOWED_PREFIXES)
        raise CompileError(f"页面路径只能落在 {allowed} 下：{path}")
    return path


def _validate_content(relative: str, content: object) -> str:
    if not isinstance(content, str) or not content.strip():
        raise CompileError(f"页面内容为空：{relative}")
    text = content.strip()
    if len(text) > MAX_PAGE_CHARS:
        raise CompileError(f"页面过大（>{MAX_PAGE_CHARS} 字符）：{relative}")
    if not text.startswith("---"):
        raise CompileError(f"页面缺少 frontmatter：{relative}")
    meta, _ = parse_frontmatter(text)
    for key in ("title", "type", "updated"):
        if not meta.get(key):
            raise CompileError(f"页面 frontmatter 缺少 {key}：{relative}")
    return text + "\n"


_DATE_TOKEN_RE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")


def _page_sources(meta: dict[str, object]) -> list[str]:
    raw = meta.get("sources")
    if isinstance(raw, (list, tuple)):
        return [item for item in raw if isinstance(item, str)]
    if isinstance(raw, str) and raw.strip():
        return [part.strip() for part in re.split(r"[,，]", raw) if part.strip()]
    return []


def _source_days(sources: list[str]) -> list[date]:
    """从 sources 路径中提取合法 YYYY-MM-DD 日期，按出现顺序去重。"""
    days: list[date] = []
    seen: set[date] = set()
    for source in sources:
        for match in _DATE_TOKEN_RE.finditer(source):
            try:
                day = date.fromisoformat(match.group(1))
            except ValueError:
                continue
            if day not in seen:
                seen.add(day)
                days.append(day)
            break
    return days


def _summary_projects_for_day(
    day: date, cache: dict[date, tuple[str, ...]]
) -> tuple[str, ...]:
    if day in cache:
        return cache[day]
    projects: tuple[str, ...] = ()
    path = wiki_summary_path(day)
    if path.is_file():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        if text:
            meta, _ = parse_frontmatter(text)
            projects = tuple(canonicalize_projects(meta.get("projects")))
    cache[day] = projects
    return projects


def _set_projects_frontmatter(content: str, projects: list[str]) -> str:
    """替换或移除 frontmatter 里的 projects；为空时移除该键。"""
    trailing = "\n" if content.endswith("\n") else ""
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return content
    end = next(
        (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
        None,
    )
    if end is None:
        return content
    out = [lines[0]]
    index = 1
    while index < end:
        if re.match(r"^projects\s*:", lines[index]):
            index += 1
            while index < end and (
                lines[index].startswith((" ", "\t"))
                or lines[index].startswith("- ")
            ):
                index += 1
            continue
        out.append(lines[index])
        index += 1
    if projects:
        out.append("projects:")
        out.extend(f"  - {project}" for project in projects)
    out.extend(lines[end:])
    return "\n".join(out) + trailing


def _inject_page_projects(
    relative: str,
    content: str,
    snapshot: dict[str, str],
    cache: dict[date, tuple[str, ...]],
) -> str:
    """旧页已有项目在前 + sources 指向的当天汇总项目在后，合并去重；忽略模型自填。"""
    old_projects: list[str] = []
    old_text = snapshot.get(relative)
    if old_text is not None:
        old_meta, _ = parse_frontmatter(old_text)
        old_projects = canonicalize_projects(old_meta.get("projects"))
    meta, _ = parse_frontmatter(content)
    derived: list[str] = []
    for day in _source_days(_page_sources(meta)):
        derived.extend(_summary_projects_for_day(day, cache))
    merged = canonicalize_projects([*old_projects, *derived])
    return _set_projects_frontmatter(content, merged)


def parse_output(text: str) -> tuple[dict[str, str], str]:
    """把模型输出解析成 (相对路径 -> 页面正文, 日志行)。"""
    raw = _strip_outer_fence(text)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CompileError(f"模型输出不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise CompileError("模型输出的顶层不是 JSON 对象")

    pages_raw = payload.get("pages")
    if not isinstance(pages_raw, list):
        raise CompileError("模型输出缺少 pages 数组")

    pages: dict[str, str] = {}
    for item in pages_raw:
        if not isinstance(item, dict):
            raise CompileError("pages 里有一项不是对象")
        relative = _validate_relative(item.get("path"))
        pages[relative] = _validate_content(relative, item.get("content"))

    log = payload.get("log")
    return pages, str(log).strip() if log else ""


# ---------------------------------------------------------------------------
# 状态与备份
# ---------------------------------------------------------------------------


def _state_path(root: Path) -> Path:
    return root / ".state.json"


def _load_state(root: Path) -> dict:
    path = _state_path(root)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save_state(root: Path, state: dict) -> None:
    text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    try:
        write_text_atomic(_state_path(root), text)
    except OSError as exc:
        raise OSError(f"保存状态失败：{_state_path(root)}：{exc}") from exc


def _detect_conflicts(
    root: Path, snapshot: dict[str, str], targets: list[str]
) -> list[str]:
    """写入前核对模型直接写入的目标页相对扫描时是否被改动。

    ``snapshot`` 来自扫描时的 ``PageInfo.text``。只检查本批 ``targets``，
    不把其它页面的变化当成冲突。覆盖修改、删除、同名新建和读取失败。
    """
    conflicts: list[str] = []
    for relative in targets:
        path = root / relative
        before = snapshot.get(relative)
        if not path.exists():
            if before is not None:
                conflicts.append(f"{relative}（已删除）")
            continue
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            conflicts.append(f"{relative}（读取失败）")
            continue
        if before is None:
            conflicts.append(f"{relative}（同名新建）")
        elif current != before:
            conflicts.append(f"{relative}（已修改）")
    return conflicts


def _backup(root: Path, relatives: list[str], stamp: str) -> list[Path]:
    """覆盖前把已有页面复制到 ``wiki/.backups/<时间戳>/``。"""
    backups: list[Path] = []
    for relative in relatives:
        source = root / relative
        if not source.is_file():
            continue
        target = root / ".backups" / stamp / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        backups.append(target)
    return backups


def _prune_backups(root: Path, keep: int = 20) -> None:
    folder = root / ".backups"
    if not folder.is_dir():
        return
    stamps = sorted(path for path in folder.iterdir() if path.is_dir())
    for old in stamps[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------


def _render_index(base: Path, *, today: date | None = None) -> str:
    """渲染 ``index.md`` 文本（不写盘）。"""
    pages = _scan_pages(base)

    groups: dict[str, list[PageInfo]] = {kind: [] for kind in KIND_ORDER}
    for page in pages:
        meta, _ = parse_frontmatter(page.text)
        kind = str(meta.get("type") or "").strip().lower()
        groups[kind if kind in KIND_LABELS else "other"].append(page)

    stamp = (today or date.today()).isoformat()
    lines = [
        "---",
        "title: Wiki 索引",
        "kind: wiki-index",
        f"updated: {stamp}",
        "---",
        "",
        f"共 {len(pages)} 页。",
    ]
    for key in KIND_ORDER:
        items = groups[key]
        label = KIND_LABELS[key]
        if not items:
            continue
        lines.extend(["", f"## {label}", ""])
        for page in items:
            lines.append(f"- [[{Path(page.relative).stem}]] — {page.title}")

    project_groups: dict[str, list[PageInfo]] = {}
    unassigned: list[PageInfo] = []
    for page in pages:
        meta, _ = parse_frontmatter(page.text)
        names = canonicalize_projects(meta.get("projects"))
        if not names:
            unassigned.append(page)
            continue
        for name in names:
            project_groups.setdefault(name, []).append(page)
    if project_groups or unassigned:
        lines.extend(["", "## 按项目", ""])
        for name, items in sorted(
            project_groups.items(), key=lambda item: (-len(item[1]), item[0].casefold())
        ):
            lines.extend([f"### {name}（{len(items)}）", ""])
            for page in items:
                lines.append(f"- [[{Path(page.relative).stem}]] — {page.title}")
            lines.append("")
        if unassigned:
            lines.extend([f"### 未标注项目（{len(unassigned)}）", ""])
            for page in unassigned:
                lines.append(f"- [[{Path(page.relative).stem}]] — {page.title}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_index(*, today: date | None = None, root: Path | None = None) -> Path:
    """重新生成 ``SiftWiki/index.md``：按类型列出全部页面，纯本地、不调模型。"""
    base = compiled_dir(root=root)
    path = base / "index.md"
    text = _render_index(base, today=today)
    try:
        return write_text_atomic(path, text)
    except OSError as exc:
        raise OSError(f"写入索引失败：{path}：{exc}") from exc


def _refresh_metadata(
    root: Path, target: date, *, include_index: bool = True
) -> list[Path]:
    """按批渲染并原子替换派生元数据（``root`` 为编译层目录）。

    正常 ``compile`` / ``ingest`` 刷新 ``index/map/overview/QUESTIONS/TODO/REVIEW``
    （以及配置的多窗口 `TODO-<N>.md`）；``compile`` skipped 分支不写 ``index``。
    全部文本渲染完成后再调用 ``write_texts_atomic``；任一目标失败整批恢复写前内容。
    """
    todo = todo_summary_path(target).parent
    items: dict[Path, str] = {}
    if include_index:
        items[root / "index.md"] = _render_index(root, today=target)
    items[root / "map.md"] = wiki_map.render_map(WikiIndex(root))
    items[root / "overview.md"] = kb.render_overview(root)
    items[root / "QUESTIONS.md"] = kb.render_questions(todo)
    items.update(kb.render_todo_pages(todo, root))
    return write_texts_atomic(items)


def write_meta(wiki: Path, target: date) -> list[Path]:
    """刷新 ``overview.md`` / ``QUESTIONS.md`` / ``TODO.md``；待办目录由布局决定。"""
    return kb.write_meta(wiki, todo_summary_path(target).parent)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def compile_wiki(
    target: date,
    *,
    force: bool = False,
    dry_run: bool = False,
    model: str | None = None,
    timeout: float = api.DEFAULT_CHAT_TIMEOUT,
    on_stage: StageFn | None = None,
    on_progress: api.ProgressFn | None = None,
    abort: Event | None = None,
    secret_mode: str = "warn",
) -> CompileResult:
    """把某天的 DailySiftWiki 编译成 SiftWiki 概念页。

    ``on_stage(text)`` 报告阶段变化（读条目、调模型、写盘、完成），
    交给交互界面打日志；``on_progress(正文, 思考)`` 把流式已收字数报给进度条；
    ``abort`` 被置位时说明用户在界面上中断了，模型返回后直接放弃，不写盘。
    """
    secrets_guard.validate_secret_mode(secret_mode)
    markdown = _source_markdown(target)
    summary = parse_summary(markdown, raw_path=str(wiki_summary_path(target)))
    if not _has_entries(summary):
        raise CompileError(f"{target.isoformat()} 没有可编译的条目（问答 / 知识点 / 技能 / 决策 / 代码）")

    entries = _render_entries(summary)
    root = compiled_dir()
    pages = _scan_pages(root)
    snapshot = {page.relative: page.text for page in pages}
    related = _related_pages(pages, summary)
    catalog = _catalog(pages, _tokens(summary))
    notify(
        on_stage,
        f"读条目：{len(entries):,} 字符 · 现有 {len(pages)} 页 · 相关 {len(related)} 页",
    )

    digest_hash = "sha256:" + hashlib.sha256(entries.encode("utf-8")).hexdigest()

    result = CompileResult(date=target, input_chars=len(entries))
    state = _load_state(root)
    if not force and state.get(target.isoformat()) == digest_hash:
        result.skipped = True
        # 输入没变，但其它页面或手工编辑可能变过，关系块仍要跟得上
        if not dry_run:
            try:
                result.linked = wiki_link.refresh(root=root).changed
            except OSError as exc:
                raise CompileError(f"刷新关系页面失败：{exc}") from exc
            try:
                _refresh_metadata(root, target, include_index=False)
            except OSError as exc:
                raise CompileError(f"写入元数据失败：{exc}") from exc
        return result

    prompt = _build_prompt(target, entries, related, catalog)
    if dry_run:
        notify(on_stage, "只渲染提示词，不调模型")
        result.prompt = prompt
        return result

    notify(on_stage, "调模型编译：一概念一页，等模型返回…")
    try:
        output = api.chat(
            [{"role": "user", "content": prompt}],
            model=model,
            timeout=timeout,
            json_mode=True,
            on_progress=on_progress,
            operation="compile",
        )
    except api.ApiError as exc:
        raise CompileError(f"调用大模型失败：{exc}") from exc

    if abort is not None and abort.is_set():
        raise CompileError("已中断，未写盘")

    compiled, log_line = parse_output(output)
    result.output_chars = len(output)
    result.log = log_line

    if not compiled:
        if log_line:
            raw_log_line = log_line
            log_line, log_report = secrets_guard.apply_secret_mode(
                log_line, root / "log.md", secret_mode
            )
            if log_report.findings and secret_mode == "warn":
                log_line, _ = secrets_guard.apply_secret_mode(
                    raw_log_line, root / "log.md", "redact"
                )
            result.log = log_line
            result.secret_report = log_report
        notify(on_stage, "没有需要沉淀的页面")
        state[target.isoformat()] = digest_hash
        try:
            _save_state(root, state)
        except OSError as exc:
            raise CompileError(f"保存状态失败：{exc}") from exc
        return result

    conflicts = _detect_conflicts(root, snapshot, list(compiled))
    if conflicts:
        # 不备份、不写盘、不落成功哈希，现有备份保持不变；重跑时按最新页面重新生成
        raise CompileConflictError(conflicts)

    project_cache: dict[date, tuple[str, ...]] = {}
    prepared = {
        relative: _inject_page_projects(relative, content, snapshot, project_cache)
        for relative, content in compiled.items()
    }
    secret_reports: list[secrets_guard.SecretReport] = []
    for relative in compiled:
        prepared[relative], page_report = secrets_guard.apply_secret_mode(
            prepared[relative], root / relative, secret_mode
        )
        secret_reports.append(page_report)
    if log_line:
        raw_log_line = log_line
        log_line, log_report = secrets_guard.apply_secret_mode(
            log_line, root / "log.md", secret_mode
        )
        display_log = log_line
        if log_report.findings and secret_mode == "warn":
            # 默认 warn 不改写盘日志字节，但结果字段/JSON 不得携带原值
            display_log, _ = secrets_guard.apply_secret_mode(
                raw_log_line, root / "log.md", "redact"
            )
        result.log = display_log
        secret_reports.append(log_report)
    result.secret_report = secrets_guard.merge_reports(*secret_reports)
    notify(on_stage, f"校验通过：{len(compiled)} 页，备份旧版本并写盘…")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    _backup(root, list(compiled), stamp)
    try:
        result.pages = write_compiled_pages(prepared, wiki_root=root)
    except OSError as exc:
        raise CompileError(f"写入页面失败：{exc}") from exc
    try:
        _prune_backups(root)
    except OSError as exc:
        raise CompileError(f"清理旧备份失败：{exc}") from exc
    try:
        result.linked = wiki_link.refresh(root=root).changed
    except OSError as exc:
        raise CompileError(f"刷新关系页面失败：{exc}") from exc
    try:
        _refresh_metadata(root, target, include_index=True)
    except OSError as exc:
        raise CompileError(f"写入元数据失败：{exc}") from exc

    log_text = log_line or "更新 " + "、".join(sorted(compiled))
    try:
        append_compiled_log(
            f"- {datetime.now():%Y-%m-%d %H:%M} · {target.isoformat()} · {log_text}",
            wiki_root=root,
        )
    except OSError as exc:
        raise CompileError(f"追加编译日志失败：{exc}") from exc

    state[target.isoformat()] = digest_hash
    try:
        _save_state(root, state)
    except OSError as exc:
        raise CompileError(f"保存状态失败：{exc}") from exc
    notify(on_stage, f"已写入 {len(result.pages)} 页，索引已刷新")
    return result
