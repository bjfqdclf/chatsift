"""Wiki ``fix``：两阶段 AI 修复页面检查问题（先出计划，再校验后写盘）。

* ``plan_fix``：只读扫描页面与 lint 问题，调模型生成修复后的完整页面内容，
  把计划写到 ``<数据根>/outputs/.wiki-plans/<id>.json``；不改任何 Wiki 页面。
* ``apply_plan``：读取计划，获取公共操作锁（由 CLI 负责），校验目标页与入链页
  SHA-256（冲突抛 ``WikiFixConflictError``，CLI 退出码 4），备份到
  ``.backups/wiki-fix/<时间戳>/``，批量原子写入，刷新相关页面 / 索引 / 日志。
  始终不碰 ``raw/``。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift import api, compile as wiki_compile, usage_log, wiki_link
from chatsift.config import user_config_path
from chatsift.parse import parse_frontmatter
from chatsift.vault import (
    append_compiled_log,
    outputs_dir,
    write_text_atomic,
    write_texts_atomic,
)
from chatsift.wiki_index import (
    ALLOWED_PREFIXES,
    WikiIndex,
    _clean_ref,
    wiki_root,
    wikilinks,
)

TZ = ZoneInfo("Asia/Shanghai")
PLAN_DIRNAME = ".wiki-plans"
MAX_BACKUPS = 20
STREAM_PROGRESS_INTERVAL = 1.0
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(#[^\]|]*)?(\|[^\]]*)?\]\]")

ProgressFn = Callable[[dict[str, object]], None]


def _emit_progress(progress: ProgressFn | None, event: dict[str, object]) -> None:
    if progress is not None:
        progress(event)


def _stream_progress_callback(
    progress: ProgressFn | None,
    *,
    operation: str,
    index: int,
    total: int,
    page: str,
) -> Callable[[int, int], None] | None:
    """把模型流式已收字数节流转成进度事件，避免每个 token 都打一行。"""
    if progress is None:
        return None
    state = {"last": 0.0}

    def report(content_chars: int, thinking_chars: int) -> None:
        now = time.monotonic()
        if now - state["last"] < STREAM_PROGRESS_INTERVAL:
            return
        state["last"] = now
        _emit_progress(
            progress,
            {
                "event": "stream",
                "operation": operation,
                "index": index,
                "total": total,
                "page": page,
                "content_chars": content_chars,
                "thinking_chars": thinking_chars,
            },
        )

    return report


class WikiFixError(RuntimeError):
    """Wiki fix / dedupe 的普通错误（参数、模型输出、写盘失败等）。"""


class WikiFixConflictError(WikiFixError):
    """应用计划前发现目标页 / 入链页已被修改或删除。"""

    def __init__(self, conflicts: list[str]) -> None:
        self.conflicts = conflicts
        detail = "\n".join(f"- {item}" for item in conflicts)
        super().__init__(
            "应用计划前发现页面已被改动或删除，已中止（未写盘，请重新生成计划）：\n"
            f"{detail}"
        )


def _now() -> datetime:
    return datetime.now(TZ)


def plans_dir() -> Path:
    try:
        return outputs_dir() / PLAN_DIRNAME
    except SystemExit:
        return user_config_path().parent / "wiki-plans"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _new_id(operation: str, moment: datetime) -> str:
    return f"{operation}-{moment:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


def save_plan(plan: dict) -> Path:
    """把计划原子写到 ``outputs/.wiki-plans/<id>.json``。"""
    folder = plans_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{plan['id']}.json"
    try:
        write_text_atomic(path, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        raise WikiFixError(f"写入计划失败：{path}：{exc}") from exc
    return path


def load_plan(plan_id: str, *, operation: str) -> tuple[dict, Path]:
    """按 id / 路径 / ``latest`` 读取计划。"""
    folder = plans_dir()
    value = (plan_id or "").strip()
    if not value or value == "latest":
        candidates = (
            sorted(folder.glob(f"{operation}-*.json")) if folder.is_dir() else []
        )
        if not candidates:
            raise WikiFixError(f"没有可应用的 {operation} 计划，请先运行 --plan")
        path = candidates[-1]
    else:
        raw = Path(value).expanduser()
        if raw.is_file():
            path = raw
        else:
            path = folder / (value if value.endswith(".json") else f"{value}.json")
        if not path.is_file():
            raise WikiFixError(f"找不到计划：{value}")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WikiFixError(f"读取计划失败：{path}：{exc}") from exc
    if not isinstance(plan, dict) or plan.get("operation") != operation:
        raise WikiFixError(f"计划类型不匹配（需要 {operation}）：{path}")
    return plan, path


def _validate_relative(relative: object) -> str:
    try:
        return wiki_compile._validate_relative(relative)
    except Exception as exc:  # noqa: BLE001
        raise WikiFixError(str(exc)) from exc


def _validate_content(relative: str, content: object) -> str:
    try:
        return wiki_compile._validate_content(relative, content)
    except Exception as exc:  # noqa: BLE001
        raise WikiFixError(str(exc)) from exc


def _parse_json_object(text: str) -> dict:
    raw = (text or "").strip()
    fence = re.match(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WikiFixError(f"模型返回的不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise WikiFixError("模型返回的 JSON 不是对象")
    return payload


def _extract_content(payload: dict, relative: str) -> tuple[str, str]:
    content = payload.get("content")
    if not isinstance(content, str):
        pages = payload.get("pages")
        if isinstance(pages, list) and pages:
            first = pages[0]
            if isinstance(first, dict):
                content = first.get("content")
                summary = first.get("summary")
            else:
                summary = None
        else:
            summary = None
    else:
        summary = payload.get("summary")
    return (
        _validate_content(relative, content),
        str(summary).strip() if isinstance(summary, str) else "",
    )


def _inbound_pages(index: WikiIndex, targets: list[str]) -> dict[str, str]:
    """返回链接到任一目标页的其它页面（相对路径 -> 当前文本）。"""
    pages = index.pages(refresh=False)
    wanted = {index.get(target, refresh=False).stem.lower() for target in targets if index.get(target, refresh=False)}
    inbound: dict[str, str] = {}
    for page in pages:
        if page.relative in targets:
            continue
        for link in page.links:
            resolved = index.get(link, refresh=False)
            if resolved is not None and resolved.relative in targets:
                inbound[page.relative] = page.text
                break
        else:
            # 链接写法不规范（只写文件名）时也按 stem 兜底
            if wanted and any(
                link.split("/")[-1].split("#")[0].strip().lower() in wanted
                for link in page.links
            ):
                inbound[page.relative] = page.text
    return inbound


def _build_guard_entries(root: Path, paths: list[str]) -> list[dict]:
    guards: list[dict] = []
    for relative in sorted(set(paths)):
        path = root / relative
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        guards.append({"path": relative, "before_sha256": sha256_text(text)})
    return guards


def _resolve_pages(root: Path, pages: list[str] | None) -> list[str]:
    index = WikiIndex(root)
    index.refresh()
    if not pages:
        return []
    resolved: list[str] = []
    for raw in pages:
        ref = _clean_ref(raw)
        if not ref or ".." in Path(ref).parts or not ref.startswith(ALLOWED_PREFIXES):
            raise WikiFixError(f"页面路径只能落在 concepts / entities / skills / synthesis 下：{raw}")
        if index.get(ref, refresh=False) is None:
            raise WikiFixError(f"页面不存在：{raw}")
        if ref not in resolved:
            resolved.append(ref)
    return resolved


def _fix_prompt(relative: str, text: str, issues: list[dict]) -> str:
    issue_lines = "\n".join(
        f"- [{item.get('level')}] {item.get('code')}: {item.get('message')}"
        for item in issues
    ) or "- （没有具体 lint 条目，请做最小必要修正）"
    return (
        "你在修复一篇 SiftWiki 页面，使其通过静态检查。\n"
        f"页面路径：{relative}\n"
        "只做最小必要修改：保留原有事实与结构，不编造新内容；frontmatter 必须有 title / type / updated。\n"
        "检查问题：\n"
        f"{issue_lines}\n\n"
        "原页面：\n"
        "```markdown\n"
        f"{text}\n"
        "```\n\n"
        "只返回一个 JSON 对象，格式："
        '{"content":"修复后的完整页面 Markdown（含 frontmatter）","summary":"一句话说明改了什么"}'
    )


def plan_fix(
    pages: list[str] | None = None,
    *,
    model: str | None = None,
    timeout: float = api.DEFAULT_CHAT_TIMEOUT,
    today: date | None = None,
    progress: ProgressFn | None = None,
) -> dict:
    """生成修复计划（只读页面 + 写计划文件，不改 Wiki）。"""
    from chatsift import lint as wiki_lint

    root = wiki_root()
    if not root.is_dir():
        raise WikiFixError(f"Wiki 目录不存在：{root}")
    index = WikiIndex(root)
    all_pages = index.pages()
    by_relative = {page.relative: page for page in all_pages}

    result = wiki_lint.collect(root, today=today)
    issues_by_page: dict[str, list[dict]] = {}
    for issue in result.issues:
        if issue.level == wiki_lint.INFO:
            continue
        issues_by_page.setdefault(issue.page, []).append(
            {"level": issue.level, "code": issue.code, "message": issue.message}
        )

    selected = _resolve_pages(root, pages) if pages else sorted(
        relative for relative in issues_by_page if relative in by_relative
    )
    if not selected:
        raise WikiFixError("没有需要修复的页面（可指定 --page <相对路径>）")

    updates: list[dict] = []
    total = len(selected)
    for position, relative in enumerate(selected, 1):
        page = by_relative.get(relative)
        if page is None:
            raise WikiFixError(f"页面不存在：{relative}")
        issues = issues_by_page.get(relative, [])
        prompt = _fix_prompt(relative, page.text, issues)
        _emit_progress(
            progress,
            {
                "event": "page_start",
                "operation": "fix",
                "index": position,
                "total": total,
                "page": relative,
            },
        )
        try:
            output = api.chat(
                [{"role": "user", "content": prompt}],
                model=model,
                timeout=timeout,
                json_mode=True,
                operation="wiki-fix",
                on_progress=_stream_progress_callback(
                    progress,
                    operation="fix",
                    index=position,
                    total=total,
                    page=relative,
                ),
            )
        except api.ApiError as exc:
            message = f"调用模型修复 {relative} 失败：{exc}"
            _emit_progress(
                progress,
                {
                    "event": "page_done",
                    "operation": "fix",
                    "index": position,
                    "total": total,
                    "page": relative,
                    "ok": False,
                    "error": message,
                },
            )
            raise WikiFixError(message) from exc
        try:
            content, summary = _extract_content(_parse_json_object(output), relative)
        except WikiFixError as exc:
            _emit_progress(
                progress,
                {
                    "event": "page_done",
                    "operation": "fix",
                    "index": position,
                    "total": total,
                    "page": relative,
                    "ok": False,
                    "error": str(exc),
                },
            )
            raise
        _emit_progress(
            progress,
            {
                "event": "page_done",
                "operation": "fix",
                "index": position,
                "total": total,
                "page": relative,
                "ok": True,
                "error": "",
            },
        )
        updates.append(
            {
                "path": relative,
                "action": "fix",
                "before_sha256": sha256_text(page.text),
                "after_content": content,
                "summary": summary,
                "issues": issues,
            }
        )

    inbound = _inbound_pages(index, selected)
    guards = _build_guard_entries(
        root, [relative for relative in inbound if relative not in selected]
    )
    moment = _now()
    plan = {
        "version": 1,
        "id": _new_id("fix", moment),
        "operation": "fix",
        "created_at": moment.isoformat(timespec="seconds"),
        "root": str(root),
        "model": (model or api.current().get("model") or ""),
        "updates": updates,
        "deletes": [],
        "guards": guards,
    }
    save_plan(plan)
    return plan


def _verify_hashes(root: Path, plan: dict) -> list[str]:
    conflicts: list[str] = []
    seen: set[str] = set()
    entries: list[tuple[str, str, str]] = []
    for item in plan.get("updates") or []:
        entries.append(("update", item.get("path"), item.get("before_sha256")))
    for item in plan.get("deletes") or []:
        entries.append(("delete", item.get("path"), item.get("before_sha256")))
    for item in plan.get("guards") or []:
        entries.append(("guard", item.get("path"), item.get("before_sha256")))
    for kind, relative, expected in entries:
        try:
            relative = _validate_relative(relative)
        except WikiFixError:
            conflicts.append(f"{relative}（非法路径）")
            continue
        if relative in seen and kind != "guard":
            continue
        seen.add(relative)
        path = root / relative
        if not path.is_file():
            conflicts.append(f"{relative}（已删除）")
            continue
        try:
            actual = sha256_file(path)
        except OSError:
            conflicts.append(f"{relative}（读取失败）")
            continue
        if actual != expected:
            conflicts.append(f"{relative}（已修改）")
    return conflicts


def _backup(root: Path, relatives: list[str], *, operation: str, stamp: str) -> list[Path]:
    folder_root = root / ".backups" / f"wiki-{operation}"
    folder = folder_root / stamp
    if folder.exists():
        index = 2
        while (folder_root / f"{stamp}-{index}").exists():
            index += 1
        folder = folder_root / f"{stamp}-{index}"
    backups: list[Path] = []
    for relative in relatives:
        source = root / relative
        if not source.is_file():
            continue
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        backups.append(target)
    if folder_root.is_dir():
        stamps = sorted(path for path in folder_root.iterdir() if path.is_dir())
        for old in stamps[:-MAX_BACKUPS]:
            shutil.rmtree(old, ignore_errors=True)
    return backups


def _refresh_after_apply(root: Path, operation: str, changed: list[str], deleted: list[str]) -> None:
    try:
        wiki_link.refresh(root=root)
    except OSError as exc:
        raise WikiFixError(f"刷新相关页面失败：{exc}") from exc
    try:
        wiki_compile._refresh_metadata(root, date.today())
    except Exception as exc:  # noqa: BLE001
        raise WikiFixError(f"刷新索引 / 元数据失败：{exc}") from exc
    stamp = _now()
    parts = [f"更新 {len(changed)} 页"]
    if deleted:
        parts.append(f"删除 {len(deleted)} 页")
    append_compiled_log(
        f"- {stamp:%Y-%m-%d %H:%M} · {operation} · {'，'.join(parts)}",
        wiki_root=root,
    )


def apply_plan(plan: dict, *, plan_path: Path | None = None) -> dict:
    """校验并应用计划；调用方负责持有公共操作锁。"""
    operation = str(plan.get("operation") or "fix")
    root = Path(plan.get("root") or wiki_root())
    if not root.is_dir():
        raise WikiFixError(f"Wiki 目录不存在：{root}")
    conflicts = _verify_hashes(root, plan)
    if conflicts:
        raise WikiFixConflictError(conflicts)

    updates = plan.get("updates") or []
    deletes = plan.get("deletes") or []
    texts: dict[Path, str] = {}
    changed: list[str] = []
    for item in updates:
        relative = _validate_relative(item.get("path"))
        content = _validate_content(relative, item.get("after_content"))
        texts[root / relative] = content
        changed.append(relative)
    deleted: list[str] = []
    for item in deletes:
        relative = _validate_relative(item.get("path"))
        deleted.append(relative)

    stamp = _now().strftime("%Y%m%d-%H%M%S")
    affected = list(dict.fromkeys([*changed, *deleted]))
    _backup(root, affected, operation=operation, stamp=stamp)

    if texts:
        try:
            write_texts_atomic(texts)
        except OSError as exc:
            raise WikiFixError(f"写入页面失败：{exc}") from exc
    for relative in deleted:
        path = root / relative
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            raise WikiFixError(f"删除页面失败：{path}：{exc}") from exc

    _refresh_after_apply(root, operation, changed, deleted)
    if plan_path is not None:
        try:
            plan_path.unlink()
        except OSError:
            pass
    return {
        "plan_id": plan.get("id"),
        "operation": operation,
        "updated": changed,
        "deleted": deleted,
        "backups": str(root / ".backups" / f"wiki-{operation}" / stamp),
    }


def rewrite_links(
    text: str,
    *,
    deleted_relative: str,
    deleted_title: str,
    kept_relative: str,
    kept_title: str,
) -> str:
    """把指向被删除页面的双链改写到保留页面（保留别名 / 标题锚点）。"""
    deleted_stem = Path(deleted_relative).stem
    kept_stem = Path(kept_relative).stem
    deleted_targets = {
        deleted_stem.lower(),
        deleted_relative.lower(),
        deleted_relative[:-3].lower() if deleted_relative.endswith(".md") else deleted_relative.lower(),
        deleted_title.lower(),
    }

    def replace(match: re.Match[str]) -> str:
        target = match.group(1).strip()
        anchor = match.group(2) or ""
        alias = match.group(3) or ""
        key = target.lower()
        if key.startswith("siftwiki/"):
            key = key[len("siftwiki/") :]
        key = key[:-3] if key.endswith(".md") else key
        if key not in deleted_targets and target.lower() not in deleted_targets:
            return match.group(0)
        if "/" in target:
            new_target = kept_relative[:-3] if kept_relative.endswith(".md") else kept_relative
        else:
            new_target = kept_stem
        if not alias and kept_title and target.lower() == deleted_title.lower():
            alias = f"|{kept_title}"
        return f"[[{new_target}{anchor}{alias}]]"

    return _LINK_RE.sub(replace, text)


def links_to(index: WikiIndex, deleted_relative: str, deleted_title: str) -> list:
    """返回所有链接到指定页面的其它页面。"""
    deleted = index.get(deleted_relative, refresh=False)
    stem = (deleted.stem if deleted else Path(deleted_relative).stem).lower()
    title = (deleted.title if deleted else deleted_title).lower()
    result = []
    for page in index.pages(refresh=False):
        if page.relative == deleted_relative:
            continue
        matched = False
        for link in page.links:
            resolved = index.get(link, refresh=False)
            if resolved is not None and resolved.relative == deleted_relative:
                matched = True
                break
            key = link.split("/")[-1].lower()
            key = key[:-3] if key.endswith(".md") else key
            if key in (stem, title):
                matched = True
                break
        if matched:
            result.append(page)
    return result


def plan_dedupe(
    *,
    left: str | None = None,
    right: str | None = None,
    model: str | None = None,
    timeout: float = api.DEFAULT_CHAT_TIMEOUT,
    progress: ProgressFn | None = None,
) -> dict:
    """生成近义重复合并计划（只读页面 + 写计划文件，不改 Wiki）。"""
    from chatsift import wiki_similarity

    root = wiki_root()
    if not root.is_dir():
        raise WikiFixError(f"Wiki 目录不存在：{root}")
    index = WikiIndex(root)
    pages = index.pages()
    by_relative = {page.relative: page for page in pages}

    if left or right:
        if not (left and right):
            raise WikiFixError("同时指定 --left 与 --right")
        resolved = _resolve_pages(root, [left, right])
        if len(resolved) != 2 or resolved[0] == resolved[1]:
            raise WikiFixError("--left 与 --right 必须是两个不同的页面")
        pairs = [(resolved[0], resolved[1])]
    else:
        candidates = wiki_similarity.find_near_duplicates(pages, max_candidates=20)
        pairs = [(item.left, item.right) for item in candidates]
    if not pairs:
        raise WikiFixError("未发现近义重复候选")

    updates: list[dict] = []
    deletes: list[dict] = []
    used: set[str] = set()
    touched_text: dict[str, str] = {}

    total = len(pairs)
    for position, (left_rel, right_rel) in enumerate(pairs, 1):
        if left_rel in used or right_rel in used:
            continue
        left_page = by_relative.get(left_rel)
        right_page = by_relative.get(right_rel)
        if left_page is None or right_page is None:
            continue
        page_label = f"{left_rel} ↔ {right_rel}"
        prompt = (
            "你在合并 SiftWiki 中的两篇近义重复页面。\n"
            f"左页：{left_rel}（标题：{left_page.title}）\n"
            f"右页：{right_rel}（标题：{right_page.title}）\n"
            "请把两页事实合并成一篇完整页面：保留 frontmatter（title / type / updated / tags / sources 等），"
            "去掉重复表述，不编造新事实。\n\n"
            "左页：\n```markdown\n"
            f"{left_page.text}\n```\n\n右页：\n```markdown\n"
            f"{right_page.text}\n```\n\n"
            "只返回一个 JSON 对象，格式："
            '{"keep":"left"或"right","content":"合并后的完整页面 Markdown（含 frontmatter）","summary":"一句话说明"}'
        )
        _emit_progress(
            progress,
            {
                "event": "page_start",
                "operation": "dedupe",
                "index": position,
                "total": total,
                "page": page_label,
            },
        )
        try:
            output = api.chat(
                [{"role": "user", "content": prompt}],
                model=model,
                timeout=timeout,
                json_mode=True,
                operation="wiki-dedupe",
                on_progress=_stream_progress_callback(
                    progress,
                    operation="dedupe",
                    index=position,
                    total=total,
                    page=page_label,
                ),
            )
        except api.ApiError as exc:
            message = f"调用模型合并 {left_rel} / {right_rel} 失败：{exc}"
            _emit_progress(
                progress,
                {
                    "event": "page_done",
                    "operation": "dedupe",
                    "index": position,
                    "total": total,
                    "page": page_label,
                    "ok": False,
                    "error": message,
                },
            )
            raise WikiFixError(message) from exc
        try:
            payload = _parse_json_object(output)
            keep_side = str(payload.get("keep") or "left").strip().lower()
            if keep_side == "right":
                kept_rel, kept_page = right_rel, right_page
                deleted_rel, deleted_page = left_rel, left_page
            else:
                kept_rel, kept_page = left_rel, left_page
                deleted_rel, deleted_page = right_rel, right_page
            content, summary = _extract_content(payload, kept_rel)
            content = rewrite_links(
                content,
                deleted_relative=deleted_rel,
                deleted_title=deleted_page.title,
                kept_relative=kept_rel,
                kept_title=kept_page.title,
            )
            # 合并后的页面里可能还残留指向被删页面的链接，重写后重新校验一次
            content = _validate_content(kept_rel, content)
            updates.append(
                {
                    "path": kept_rel,
                    "action": "merge",
                    "before_sha256": sha256_text(kept_page.text),
                    "after_content": content,
                    "summary": summary,
                }
            )
            deletes.append(
                {"path": deleted_rel, "before_sha256": sha256_text(deleted_page.text)}
            )
            used.update({left_rel, right_rel})
            touched_text[kept_rel] = content

            # 改写全库指向被删页面的入链
            for page in links_to(index, deleted_rel, deleted_page.title):
                if page.relative == deleted_rel:
                    continue
                base_text = touched_text.get(page.relative, page.text)
                rewritten = rewrite_links(
                    base_text,
                    deleted_relative=deleted_rel,
                    deleted_title=deleted_page.title,
                    kept_relative=kept_rel,
                    kept_title=kept_page.title,
                )
                if rewritten == base_text:
                    continue
                touched_text[page.relative] = rewritten
                # 已作为 merge 更新的页面不重复加入
                existing = next(
                    (item for item in updates if item["path"] == page.relative), None
                )
                if existing is not None:
                    existing["after_content"] = rewritten
                    existing["before_sha256"] = sha256_text(page.text)
                else:
                    updates.append(
                        {
                            "path": page.relative,
                            "action": "link",
                            "before_sha256": sha256_text(page.text),
                            "after_content": rewritten,
                            "summary": f"入链改写：{deleted_rel} → {kept_rel}",
                        }
                    )
        except WikiFixError as exc:
            _emit_progress(
                progress,
                {
                    "event": "page_done",
                    "operation": "dedupe",
                    "index": position,
                    "total": total,
                    "page": page_label,
                    "ok": False,
                    "error": str(exc),
                },
            )
            raise
        _emit_progress(
            progress,
            {
                "event": "page_done",
                "operation": "dedupe",
                "index": position,
                "total": total,
                "page": page_label,
                "ok": True,
                "error": "",
            },
        )

    if not updates or not deletes:
        raise WikiFixError("没有可合并的页面")

    moment = _now()
    plan = {
        "version": 1,
        "id": _new_id("dedupe", moment),
        "operation": "dedupe",
        "created_at": moment.isoformat(timespec="seconds"),
        "root": str(root),
        "model": (model or api.current().get("model") or ""),
        "updates": updates,
        "deletes": deletes,
        "guards": [],
    }
    save_plan(plan)
    return plan


def plan_as_dict(plan: dict) -> dict:
    """给 CLI ``--json`` 的精简计划摘要（不重复巨大正文可保留内容给客户端预览）。"""
    return {
        "id": plan.get("id"),
        "operation": plan.get("operation"),
        "created_at": plan.get("created_at"),
        "root": plan.get("root"),
        "model": plan.get("model"),
        "updates": [
            {
                "path": item.get("path"),
                "action": item.get("action"),
                "summary": item.get("summary", ""),
                "issues": item.get("issues", []),
                "after_content": item.get("after_content", ""),
                "before_sha256": item.get("before_sha256"),
            }
            for item in plan.get("updates") or []
        ],
        "deletes": [
            {"path": item.get("path"), "before_sha256": item.get("before_sha256")}
            for item in plan.get("deletes") or []
        ],
        "guards": plan.get("guards") or [],
    }
