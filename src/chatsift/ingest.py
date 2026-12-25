"""``sift ingest``：把 ``raw/`` 里的 Markdown 原文摄入成 ``wiki/`` 页面。

流程与 ``sift compile`` 类似，只是输入从「某天的来源页」换成「raw 里的一篇原文」：

1. 扫描 ``raw/articles|clippings|notes|personal`` 下的 Markdown（也可以显式给路径）；
2. 去掉 frontmatter，按标题 + 标签找少量相关现有页；
3. 让模型输出 JSON（新建 / 合并页面）；
4. 校验路径与 frontmatter，备份后写入，刷新索引 / 关系 / 图谱；
5. ``wiki/.state.json`` 记录每篇原文的 hash，没变就跳过。

``raw/`` 只读：这里从不修改、移动或删除原文。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from threading import Event

from chatsift import api, wiki_link
from chatsift.compile import (
    RELATED_CHARS,
    CompileError,
    _backup,
    _catalog,
    _detect_conflicts,
    _load_state,
    _prune_backups,
    _refresh_metadata,
    _save_state,
    _scan_pages,
    parse_output,
)
from chatsift.parse import parse_frontmatter
from chatsift.progress import StageFn, notify
from chatsift.skills import render_body
from chatsift.vault import (
    append_compiled_log,
    compiled_dir,
    data_root,
    layout,
    raw_dir,
    write_compiled_pages,
)

SKILL_NAME = "sift-wiki-ingest"
MAX_DOC_CHARS = 60000
MAX_RELATED = 5
MAX_READ_ERROR_CHARS = 160
INGEST_DIRS = ("articles", "clippings", "notes", "personal")
SKIP_NAMES = {"README.md"}

_ABS_PATH_RE = re.compile(r"""(?<![A-Za-z0-9._/-])(?:~)?/[^\s（）()"'，,；;：:]*""")


class IngestError(RuntimeError):
    """摄入失败：布局不对、没有原文、模型输出不合法等。"""


@dataclass
class IngestItem:
    """一篇原文的摄入结果。"""

    source: Path
    relative: str
    title: str
    digest: str
    status: str = "new"  # new | changed | unchanged
    pages: list[Path] = field(default_factory=list)
    log: str = ""
    error: str = ""
    prompt_chars: int = 0


@dataclass
class IngestResult:
    """一次摄入的结果。"""

    root: Path
    items: list[IngestItem] = field(default_factory=list)
    dry_run: bool = False
    prompt: str | None = None

    @property
    def written(self) -> list[IngestItem]:
        return [item for item in self.items if item.pages]

    @property
    def skipped(self) -> list[IngestItem]:
        return [item for item in self.items if item.status == "unchanged"]

    @property
    def errors(self) -> list[IngestItem]:
        return [item for item in self.items if item.error]

    @property
    def pages(self) -> list[Path]:
        return [path for item in self.items for path in item.pages]


# ---------------------------------------------------------------------------
# 发现原文
# ---------------------------------------------------------------------------


def _relative_to(path: Path, base: Path) -> str | None:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return None


@dataclass
class _InvalidExplicitPath:
    """显式传入但执行时已失效的路径；逐项记为错误，不中断其余原文。"""

    path: Path
    relative: str
    error: str


def _explicit_invalid(path: Path, base: Path, reason: str) -> _InvalidExplicitPath:
    resolved = path.expanduser().resolve()
    if _relative_to(resolved, base) is not None:
        relative = _relative_to(resolved, base.parent) or _relative_to(resolved, base)
    else:
        relative = None
    shown = relative if relative is not None else str(resolved)
    return _InvalidExplicitPath(
        path=resolved,
        relative=relative or str(resolved),
        error=f"{reason}：{shown}",
    )


def _discover_entries(
    paths: list[Path] | None = None, *, root: Path | None = None
) -> list[Path | _InvalidExplicitPath]:
    """找出要摄入的 Markdown；显式失效路径逐项保留为错误。"""
    base = Path(root) if root is not None else raw_dir()
    candidates: list[Path | _InvalidExplicitPath] = []
    if paths:
        for raw in paths:
            path = Path(raw).expanduser()
            if path.is_dir() or path.is_file():
                if _relative_to(path, base) is None:
                    raise IngestError(
                        f"只能摄入 raw/ 下的 Markdown：{path}；先把它放进 {base}"
                    )
                if path.is_dir():
                    candidates.extend(sorted(path.rglob("*.md")))
                elif path.suffix.lower() == ".md":
                    candidates.append(path)
                else:
                    candidates.append(
                        _explicit_invalid(path, base, "不是 Markdown 文件")
                    )
            else:
                candidates.append(
                    _explicit_invalid(path, base, "原文不存在或已移动")
                )
    else:
        for name in INGEST_DIRS:
            folder = base / name
            if folder.is_dir():
                candidates.extend(sorted(folder.rglob("*.md")))

    found: list[Path | _InvalidExplicitPath] = []
    seen: set[Path] = set()
    for entry in candidates:
        if isinstance(entry, _InvalidExplicitPath):
            found.append(entry)
            continue
        path = entry
        if path.name in SKIP_NAMES or path.name.startswith("."):
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        found.append(path)
    return found


def discover(paths: list[Path] | None = None, *, root: Path | None = None) -> list[Path]:
    """找出要摄入的 Markdown；显式路径也必须在 ``raw/`` 下。"""
    return [
        entry
        for entry in _discover_entries(paths, root=root)
        if isinstance(entry, Path)
    ]


# ---------------------------------------------------------------------------
# 读原文 / 找相关页
# ---------------------------------------------------------------------------


def _as_tags(value: object) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, str) and value.strip():
        return tuple(part.strip() for part in value.replace("，", ",").split(",") if part.strip())
    return ()


def _read_doc(path: Path) -> tuple[str, str, tuple[str, ...]]:
    """返回 ``(标题, 正文, 标签)``；正文已去掉 frontmatter 并按上限截断。"""
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    title = str(meta.get("title") or "").strip()
    body = body.strip() or text.strip()
    if not title:
        for line in body.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
    title = title or path.stem
    if len(body) > MAX_DOC_CHARS:
        body = body[:MAX_DOC_CHARS] + "\n…（原文已截断）"
    return title, body, _as_tags(meta.get("tags"))


def _clip_read_error(text: str) -> str:
    """错误文案压成单行并限制到 ``MAX_READ_ERROR_CHARS``（超长以 … 结尾）。"""
    single = " ".join(str(text).split())
    if len(single) <= MAX_READ_ERROR_CHARS:
        return single
    return single[: MAX_READ_ERROR_CHARS - 1].rstrip() + "…"


def _read_reason(exc: OSError) -> str:
    """取脱敏后的简短原因：不含绝对路径、换行与对象 repr。"""
    reason = ""
    try:
        if exc.strerror:
            reason = str(exc.strerror)
    except Exception:
        reason = ""
    if not reason:
        try:
            reason = str(exc)
        except Exception:
            reason = ""
        filename = getattr(exc, "filename", None)
        if filename:
            reason = reason.replace(str(filename), "")
    reason = _ABS_PATH_RE.sub("", reason)
    reason = reason.replace("''", "").replace('""', "")
    reason = " ".join(reason.split()).strip(" ：:，,；;")
    return reason


def _read_error(exc: BaseException, relative: str) -> str:
    """把原文读取异常转成分类、脱敏、单行且不超过 160 字符的错误文案。"""
    try:
        if isinstance(exc, UnicodeDecodeError):
            start = getattr(exc, "start", None)
            suffix = f"（第 {start} 字节附近）" if isinstance(start, int) else ""
            text = f"原文不是有效的 UTF-8 编码：{relative}{suffix}"
        elif isinstance(exc, FileNotFoundError):
            text = f"原文不存在或已移动：{relative}"
        elif isinstance(exc, PermissionError):
            text = f"没有权限读取原文：{relative}"
        elif isinstance(exc, OSError):
            text = f"读取原文失败：{relative}"
            reason = _read_reason(exc)
            if reason:
                text += f"：{reason}"
        else:
            text = f"读取原文失败：{relative}"
    except Exception:
        text = f"读取原文失败：{relative}"
    return _clip_read_error(text)


def _read_doc_safe(
    path: Path, relative: str
) -> tuple[tuple[str, str, tuple[str, ...]] | None, str]:
    """安全读取：成功返回 ``(doc, "")``，读取失败返回 ``(None, 错误文案)``。"""
    try:
        return _read_doc(path), ""
    except (OSError, UnicodeDecodeError) as exc:
        return None, _read_error(exc, relative)


def _related(pages, title: str, tags: tuple[str, ...]):
    """按标题 / 标签找少量相关现有页，带全文给模型判断合并还是新建。"""
    tokens = {title.strip().lower(), *(tag.lstrip("#").lower() for tag in tags)}
    tokens.discard("")
    scored: list[tuple[int, object]] = []
    for page in pages:
        page_tags = {tag.lstrip("#").lower() for tag in page.tags}
        page_title = page.title.strip().lower()
        score = 0
        for token in tokens:
            if token in page_tags:
                score += 3
            if page_title and (token in page_title or page_title in token):
                score += 2
        if score:
            scored.append((score, page))
    scored.sort(key=lambda item: (-item[0], item[1].relative))
    return [page for _, page in scored[:MAX_RELATED]]


def _build_prompt(
    relative: str,
    title: str,
    body: str,
    related,
    catalog: str,
    target: date,
) -> str:
    skill = render_body(SKILL_NAME, date=target.isoformat())
    parts = [
        skill,
        "## 原文\n",
        f"- 路径：`{relative}`\n- 标题：{title}\n",
        body,
    ]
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
# 主流程
# ---------------------------------------------------------------------------


def ingest(
    paths: list[Path] | None = None,
    *,
    force: bool = False,
    dry_run: bool = False,
    model: str | None = None,
    timeout: float = api.DEFAULT_CHAT_TIMEOUT,
    on_stage: StageFn | None = None,
    abort: Event | None = None,
) -> IngestResult:
    """把 raw/ 里的 Markdown 摄入成 wiki 页面。"""
    if not layout().is_knowledge:
        raise IngestError(
            "sift ingest 只支持标准知识库布局；先运行 sift init --home <目录>"
        )

    base = data_root()
    raw = raw_dir()
    wiki = compiled_dir()
    entries = _discover_entries(paths, root=raw)
    if not entries:
        raise IngestError(
            f"{raw} 下没有可摄入的 Markdown（{' / '.join(INGEST_DIRS)}）"
        )

    state = _load_state(wiki)
    state_changed = False
    pages_index = _scan_pages(wiki)
    target = date.today()
    result = IngestResult(root=wiki, dry_run=dry_run)

    for entry in entries:
        if isinstance(entry, _InvalidExplicitPath):
            result.items.append(
                IngestItem(
                    source=entry.path,
                    relative=entry.relative,
                    title=entry.path.stem or entry.path.name,
                    digest="",
                    status="new",
                    error=entry.error,
                )
            )
            continue
        path = entry
        relative = _relative_to(path, base)
        if relative is None:  # discover 已挡过，防御性兜底
            continue
        doc, read_error = _read_doc_safe(path, relative)
        if doc is None:
            result.items.append(
                IngestItem(
                    source=path,
                    relative=relative,
                    title=path.stem or path.name,
                    digest="",
                    status="new",
                    pages=[],
                    log="",
                    error=read_error,
                    prompt_chars=0,
                )
            )
            continue
        title, body, tags = doc
        digest = "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()
        key = f"raw:{relative}"
        item = IngestItem(
            source=path,
            relative=relative,
            title=title,
            digest=digest,
            status="changed" if key in state else "new",
        )

        if not force and state.get(key) == digest:
            item.status = "unchanged"
            result.items.append(item)
            continue

        if not dry_run:
            # 每篇调用模型前重新扫描：快照与提示词同源，且能看到同批前一篇刚写入的页
            pages_index = _scan_pages(wiki)
        related = _related(pages_index, title, tags)
        tokens = {title.strip().lower(), *(tag.lstrip("#").lower() for tag in tags)}
        tokens.discard("")
        catalog = _catalog(pages_index, tokens)
        prompt = _build_prompt(relative, title, body, related, catalog, target)
        item.prompt_chars = len(prompt)
        if dry_run:
            if result.prompt is None:
                result.prompt = prompt
            result.items.append(item)
            continue
        snapshot = {page.relative: page.text for page in pages_index}

        notify(on_stage, f"摄入 {relative}：调模型…")
        try:
            output = api.chat(
                [{"role": "user", "content": prompt}],
                model=model,
                timeout=timeout,
                json_mode=True,
            )
        except api.ApiError as exc:
            item.error = f"调用大模型失败：{exc}"
            result.items.append(item)
            continue

        if abort is not None and abort.is_set():
            item.error = "已中断，未写盘"
            result.items.append(item)
            continue

        try:
            compiled, log_line = parse_output(output)
        except CompileError as exc:
            item.error = str(exc)
            result.items.append(item)
            continue

        if not compiled:
            item.log = log_line or "无值得沉淀的内容"
            state[key] = digest
            state_changed = True
            result.items.append(item)
            notify(on_stage, f"{relative}：没有需要沉淀的页面")
            continue

        conflicts = _detect_conflicts(wiki, snapshot, list(compiled))
        if conflicts:
            item.error = "写入前发现手工改动，已跳过本篇：" + "；".join(conflicts)
            result.items.append(item)
            notify(on_stage, f"{relative}：发现手工改动，已跳过本篇")
            continue

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        _backup(wiki, list(compiled), stamp)
        try:
            item.pages = write_compiled_pages(compiled, wiki_root=wiki)
        except OSError as exc:
            item.pages = []
            item.error = f"写入页面失败：{exc}"
            result.items.append(item)
            notify(on_stage, f"{relative}：写入页面失败")
            continue
        item.log = log_line or "写入 " + "、".join(sorted(compiled))
        try:
            append_compiled_log(
                f"- {datetime.now():%Y-%m-%d %H:%M} · 摄入 {relative} · {item.log}",
                wiki_root=wiki,
            )
        except OSError as exc:
            item.error = f"写入日志失败：{wiki / 'log.md'}：{exc}"
            result.items.append(item)
            notify(on_stage, f"{relative}：写入日志失败")
            continue
        state[key] = digest
        state_changed = True

        result.items.append(item)
        notify(on_stage, f"{relative}：写入 {len(item.pages)} 页")

    if not dry_run and result.pages:
        try:
            _prune_backups(wiki)
        except OSError as exc:
            raise IngestError(f"清理旧备份失败：{exc}") from exc
        try:
            wiki_link.refresh(root=wiki)
        except OSError as exc:
            raise IngestError(f"刷新关系页面失败：{exc}") from exc
        try:
            _refresh_metadata(wiki, target, include_index=True)
        except OSError as exc:
            raise IngestError(f"写入元数据失败：{exc}") from exc

    if not dry_run and state_changed:
        try:
            _save_state(wiki, state)
        except OSError as exc:
            raise IngestError(f"保存状态失败：{exc}") from exc

    return result


def as_json(result: IngestResult) -> str:
    """给 ``--json`` 用的稳定结构。"""
    return json.dumps(
        {
            "root": str(result.root),
            "dry_run": result.dry_run,
            "pages": [str(path) for path in result.pages],
            "items": [
                {
                    "source": item.relative,
                    "path": str(item.source.expanduser().resolve()),
                    "title": item.title,
                    "status": item.status,
                    "pages": [str(path) for path in item.pages],
                    "log": item.log,
                    "error": item.error,
                }
                for item in result.items
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


__all__ = [
    "IngestError",
    "IngestItem",
    "IngestResult",
    "as_json",
    "discover",
    "ingest",
]
