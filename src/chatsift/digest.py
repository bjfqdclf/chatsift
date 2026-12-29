"""当日整体总结：把多个 agent 同一天的结构化总结合并成两份。

输入是 ``Daily/YYYY-MM-DD/<source>.md``（原始层，不可变）；
输出是两份：

- ``DailySiftWiki/YYYY-MM-DD.md`` —— 问答 / 知识点 / 技能 / 代码 / 决策
- ``DailySiftTODO/YYYY-MM-DD.md`` —— 今日完成 / 待办 / 未解决

喂法采用「混合」：``今日完成`` 保留原文（细节多），其余板块用 ``parse.py``
解析成结构化条目后重新渲染（token 少、去重容易）。

幂等：两份文件的 frontmatter 都带 ``input_hash``，输入没变且没加 ``--force``
时直接跳过，不调模型。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from threading import Event

from chatsift import api, kb, secrets_guard, todo_ledger, todo_reconcile
from chatsift.parse import (
    parse_frontmatter,
    parse_summary,
    split_sections,
)
from chatsift.progress import StageFn, notify
from chatsift.projects import canonicalize_projects
from chatsift.schemas import (
    CodeSnippet,
    DecisionItem,
    KnowledgeItem,
    PendingItem,
    QAPair,
    SessionSummary,
    SkillItem,
    TodoItem,
)
from chatsift.skills import render_body
from chatsift.vault import (
    backup_digest,
    compiled_dir,
    data_root,
    day_dir,
    todo_summary_path,
    wiki_summary_path,
    write_digest,
    write_texts_atomic,
)

SKILL_NAME = "sift-daily-digest"

_WIKI_MARK = re.compile(r"^[ \t]*#{1,3}[ \t]*SIFT-WIKI[ \t]*$", re.MULTILINE | re.IGNORECASE)
_TODO_MARK = re.compile(r"^[ \t]*#{1,3}[ \t]*SIFT-TODO[ \t]*$", re.MULTILINE | re.IGNORECASE)
_FENCE_WRAP = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.DOTALL)
_UNREADABLE = object()


class DigestError(RuntimeError):
    """汇总失败：没素材、模型不可用、输出格式不对。"""


class DigestConflictError(DigestError):
    """模型生成期间来源笔记或目标汇总被改动：暂停写入，不备份、不记成功状态。"""

    def __init__(self, conflicts: list[str]) -> None:
        self.conflicts = conflicts
        detail = "\n".join(f"- {item}" for item in conflicts)
        super().__init__(
            "汇总期间来源笔记或目标汇总有改动，已暂停写入"
            "（未写盘、未记成功状态，重跑会按最新内容重新生成）：\n"
            f"{detail}"
        )


@dataclass
class DigestResult:
    """一次汇总的结果。"""

    date: date
    sources: list[str] = field(default_factory=list)
    wiki_path: Path | None = None
    todo_path: Path | None = None
    skipped: bool = False
    input_chars: int = 0
    output_chars: int = 0
    prompt: str | None = None
    projects: list[str] = field(default_factory=list)
    projects_updated: bool = False
    secret_report: secrets_guard.SecretReport = secrets_guard.EMPTY_REPORT


# ---------------------------------------------------------------------------
# 输入：混合喂法
# ---------------------------------------------------------------------------


def _bullets(lines: list[str]) -> list[str]:
    return [line for line in lines if line.strip().startswith("- ")]


def _render_knowledge(items: list[KnowledgeItem]) -> list[str]:
    out = []
    for item in items:
        line = f"- 概念：{item.concept}｜解释：{item.detail}"
        if item.example:
            line += f"｜例：{item.example}"
        if item.uncertain:
            line += "（待核实）"
        out.append(line)
    return out


def _render_qa(items: list[QAPair]) -> list[str]:
    out = []
    for item in items:
        head = f"- 问：{item.question}"
        answer = f"  答：{item.answer}"
        if item.basis:
            answer += f"｜依据：{item.basis}"
        if item.tags:
            answer += "｜标签：" + " ".join(item.tags)
        out.extend([head, answer])
    return out


def _render_skills(items: list[SkillItem]) -> list[str]:
    out = []
    for item in items:
        line = f"- 技能：{item.name}"
        if item.when:
            line += f"｜适用：{item.when}"
        if item.steps:
            steps = " ".join(f"{index}) {step}" for index, step in enumerate(item.steps, 1))
            line += f"｜步骤：{steps}"
        if item.output:
            line += f"｜产出：{item.output}"
        out.append(line)
    return out


def _render_decisions(items: list[DecisionItem]) -> list[str]:
    out = []
    for item in items:
        line = f"- 决策：{item.decision}"
        if item.reason:
            line += f"｜原因：{item.reason}"
        if item.impact:
            line += f"｜影响：{item.impact}"
        out.append(line)
    return out


def _render_code(items: list[CodeSnippet]) -> list[str]:
    out = []
    for item in items:
        head = f"- 用途：{item.purpose or '未注明'}"
        if item.location:
            head += f"｜位置：{item.location}"
        fence = f"```{item.language}" if item.language else "```"
        out.extend([head, fence, item.code, "```"])
    return out


def _render_todos(items: list[TodoItem]) -> list[str]:
    out = []
    for item in items:
        mark = "x" if item.done else " "
        line = f"- [{mark}] {item.text}"
        if item.source:
            line += f"｜来源：{item.source}"
        if item.priority:
            line += f"｜优先级：{item.priority}"
        out.append(line)
    return out


def _render_pending(items: list[PendingItem]) -> list[str]:
    out = []
    for item in items:
        line = f"- 问题：{item.question}"
        if item.blocker:
            line += f"｜卡点：{item.blocker}"
        if item.next_step:
            line += f"｜下一步：{item.next_step}"
        out.append(line)
    return out


def _render_source(source: str, markdown: str, summary: SessionSummary) -> str:
    """把一个来源拼成一段：done 用原文，其余用结构化条目。"""
    parts = [f"### 来源：{source}"]

    done = "\n".join(split_sections(markdown).get("今日完成", [])).strip()
    if done:
        parts.append("【今日完成（原文）】\n" + done)

    sections = (
        ("知识点", _render_knowledge(summary.knowledge)),
        ("问答", _render_qa(summary.qa)),
        ("技能", _render_skills(summary.skills)),
        ("决策", _render_decisions(summary.decisions)),
        ("代码", _render_code(summary.code_snippets)),
        ("待办", _render_todos(summary.todos)),
        ("未解决", _render_pending(summary.pending)),
    )
    for title, lines in sections:
        if lines:
            parts.append(f"【{title}】\n" + "\n".join(lines))

    return "\n\n".join(parts)


def build_input(payloads: list[tuple[str, str, SessionSummary]]) -> str:
    """把各来源拼成喂给模型的素材。"""
    return "\n\n---\n\n".join(
        _render_source(source, markdown, summary)
        for source, markdown, summary in payloads
    )


def _build_prompt(target: date, input_text: str) -> str:
    body = render_body(SKILL_NAME, date=target.isoformat())
    return f"{body}\n## 素材\n\n{input_text}\n"


# ---------------------------------------------------------------------------
# 输出：拆分与校验
# ---------------------------------------------------------------------------


def _strip_outer_fence(text: str) -> str:
    matched = _FENCE_WRAP.match(text.strip())
    return matched.group(1) if matched else text.strip()


def split_output(text: str) -> tuple[str, str]:
    """把模型输出拆成 (wiki 正文, todo 正文)。"""
    text = _strip_outer_fence(text)
    wiki_match = _WIKI_MARK.search(text)
    todo_match = _TODO_MARK.search(text)
    if not wiki_match or not todo_match:
        raise DigestError("模型输出缺少 # SIFT-WIKI / # SIFT-TODO 分段")
    if todo_match.start() < wiki_match.start():
        raise DigestError("模型把 SIFT-TODO 写在了 SIFT-WIKI 前面")

    wiki = text[wiki_match.end() : todo_match.start()].strip()
    todo = text[todo_match.end() :].strip()
    if not wiki:
        raise DigestError("SIFT-WIKI 分段为空")
    if not todo:
        raise DigestError("SIFT-TODO 分段为空")
    return wiki, todo


def _render_document(
    kind: str,
    target: date,
    sources: list[str],
    input_hash: str,
    body: str,
    *,
    projects: list[str] | None = None,
) -> str:
    lines = [
        "---",
        f"date: {target.isoformat()}",
        "source: digest",
        f"kind: {kind}",
        "schema: 2",
        "sources:",
    ]
    lines.extend(f"  - {source}" for source in sources)
    if projects:
        lines.append("projects:")
        lines.extend(f"  - {project}" for project in projects)
    else:
        lines.append("projects: []")
    lines.append(f"input_hash: {input_hash}")
    lines.append("---")
    lines.append("")
    lines.append(body)
    return "\n".join(lines)


def _summary_state(target: date, digest_hash: str, projects: list[str]) -> str:
    """比较两份目标汇总与本次输入 / 项目：``skip`` / ``projects`` / ``full``。"""
    state = "skip"
    for path in (wiki_summary_path(target), todo_summary_path(target)):
        if not path.is_file():
            return "full"
        try:
            meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return "full"
        if meta.get("input_hash") != digest_hash:
            return "full"
        if canonicalize_projects(meta.get("projects")) != projects:
            state = "projects"
    return state


def _already_done(
    target: date, digest_hash: str, projects: list[str] | None = None
) -> bool:
    """两份文件都在、且 input_hash 与归一化项目均与本次一致，才算已完成。"""
    return _summary_state(target, digest_hash, list(projects or [])) == "skip"


def _replace_projects(markdown: str, projects: list[str]) -> str:
    """只替换 / 插入 frontmatter 的 ``projects``，其余字段与正文原样保留。"""
    lines = markdown.splitlines()
    if not lines or lines[0].strip() != "---":
        return markdown
    end = next(
        (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
        None,
    )
    if end is None:
        return markdown

    block = (
        ["projects:", *(f"  - {project}" for project in projects)]
        if projects
        else ["projects: []"]
    )
    out = [lines[0]]
    index = 1
    replaced = False
    while index < end:
        if not replaced and lines[index].startswith("projects:"):
            index += 1
            while index < end and (
                lines[index].startswith((" ", "\t"))
                or lines[index].startswith("- ")
            ):
                index += 1
            out.extend(block)
            replaced = True
            continue
        out.append(lines[index])
        index += 1
    if not replaced:
        insert_at = next(
            (
                position
                for position in range(1, len(out))
                if out[position].startswith("input_hash:")
            ),
            len(out),
        )
        out[insert_at:insert_at] = block
    out.extend(lines[end:])
    trailing = "\n" if markdown.endswith("\n") else ""
    return "\n".join(out) + trailing


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def source_notes(target: date) -> list[Path]:
    """当天各来源的原始笔记（排除 ``_`` 开头的程序产物）。"""
    folder = day_dir(target)
    if not folder.is_dir():
        return []
    return [path for path in sorted(folder.glob("*.md")) if not path.name.startswith("_")]


def _display_path(path: Path) -> str:
    try:
        return path.relative_to(data_root()).as_posix()
    except (ValueError, SystemExit):
        return str(path)


def _snapshot_target(path: Path) -> object:
    """目标汇总在调模型前的状态：``None`` 表示不存在，``_UNREADABLE`` 表示读不了。"""
    if not path.exists():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return _UNREADABLE


def _detect_note_conflicts(target: date, snapshot: dict[Path, str]) -> list[str]:
    current = set(source_notes(target))
    previous = set(snapshot)
    conflicts: list[str] = []
    for path in sorted(current | previous, key=lambda item: item.as_posix()):
        display = _display_path(path)
        if path not in previous:
            conflicts.append(f"{display}（新增）")
            continue
        if path not in current:
            conflicts.append(f"{display}（已删除）")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            conflicts.append(f"{display}（读取失败）")
            continue
        if text != snapshot[path]:
            conflicts.append(f"{display}（已修改）")
    return conflicts


def _detect_target_conflicts(snapshot: dict[Path, object]) -> list[str]:
    conflicts: list[str] = []
    for path, before in snapshot.items():
        display = _display_path(path)
        if not path.exists():
            if before is None:
                continue
            if before is _UNREADABLE:
                conflicts.append(f"{display}（读取失败）")
            else:
                conflicts.append(f"{display}（已删除）")
            continue
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            conflicts.append(f"{display}（读取失败）")
            continue
        if before is None:
            conflicts.append(f"{display}（同名新建）")
        elif before is _UNREADABLE:
            conflicts.append(f"{display}（读取失败）")
        elif current != before:
            conflicts.append(f"{display}（已修改）")
    return conflicts


def _detect_conflicts(
    target: date,
    note_snapshot: dict[Path, str],
    target_snapshot: dict[Path, object],
) -> list[str]:
    """写入前核对来源笔记与两份目标汇总相对调模型前是否变化。"""
    return _detect_note_conflicts(target, note_snapshot) + _detect_target_conflicts(
        target_snapshot
    )


def _refresh_todo_overview(todo: Path) -> None:
    """汇总写入成功后同步本地账本并刷新编译层 TODO.md；失败不回滚两份汇总。"""
    try:
        todo_reconcile.sync_local(todo)
    except (OSError, todo_ledger.LedgerError) as exc:
        raise DigestError(f"同步待办账本失败：{exc}") from exc
    try:
        kb.write_todo_overview(compiled_dir(), todo)
    except OSError as exc:
        raise DigestError(f"刷新待办总览失败：{exc}") from exc


def digest(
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
) -> DigestResult:
    """把某天各来源的总结合并成 DailySiftWiki / DailySiftTODO 两份。

    ``on_stage(text)`` 报告阶段变化（读素材、调模型、写盘、完成），
    交给交互界面打日志；``on_progress(正文, 思考)`` 把流式已收字数报给进度条；
    ``abort`` 被置位时说明用户在界面上中断了，模型返回后直接放弃，不写盘。
    """
    secrets_guard.validate_secret_mode(secret_mode)
    notes = source_notes(target)
    if not notes:
        raise DigestError(f"{target.isoformat()} 没有可汇总的笔记：先让 agent 总结当天内容")

    payloads: list[tuple[str, str, SessionSummary]] = []
    note_snapshot: dict[Path, str] = {}
    for path in notes:
        try:
            markdown = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DigestError(f"读不了 {path}：{exc}") from exc
        note_snapshot[path] = markdown
        summary = parse_summary(markdown, raw_path=str(path))
        payloads.append((summary.source or path.stem, markdown, summary))

    sources = [source for source, _, _ in payloads]
    notify(on_stage, f"读笔记：{len(notes)} 份（{'、'.join(sources)}）")

    input_text = build_input(payloads)
    digest_hash = "sha256:" + hashlib.sha256(input_text.encode("utf-8")).hexdigest()
    projects = canonicalize_projects(
        [project for _, _, summary in payloads for project in summary.projects]
    )

    result = DigestResult(
        date=target,
        sources=sources,
        input_chars=len(input_text),
        projects=projects,
    )
    state = "full" if force else _summary_state(target, digest_hash, projects)
    if state == "skip":
        result.skipped = True
        result.wiki_path = wiki_summary_path(target)
        result.todo_path = todo_summary_path(target)
        return result

    prompt = _build_prompt(target, input_text)
    if dry_run:
        notify(on_stage, "只渲染提示词，不调模型")
        result.prompt = prompt
        return result

    wiki_path = wiki_summary_path(target)
    todo_path = todo_summary_path(target)
    if state == "projects":
        try:
            wiki_old = wiki_path.read_text(encoding="utf-8")
            todo_old = todo_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            state = "full"
        else:
            notify(on_stage, f"仅刷新项目元数据（{'、'.join(projects) or '空'}），不调模型")
            try:
                backup_digest([wiki_path, todo_path])
            except OSError as exc:
                raise DigestError(f"备份旧汇总失败：{exc}") from exc
            try:
                write_texts_atomic(
                    {
                        wiki_path: _replace_projects(wiki_old, projects),
                        todo_path: _replace_projects(todo_old, projects),
                    }
                )
            except OSError as exc:
                raise DigestError(f"写入汇总失败：{exc}") from exc
            _refresh_todo_overview(todo_path.parent)
            result.projects_updated = True
            result.wiki_path = wiki_path
            result.todo_path = todo_path
            return result

    target_snapshot = {path: _snapshot_target(path) for path in (wiki_path, todo_path)}
    notify(on_stage, f"合并 {len(sources)} 个来源：素材 {len(input_text):,} 字符，等模型返回…")
    try:
        output = api.chat(
            [{"role": "user", "content": prompt}],
            model=model,
            timeout=timeout,
            on_progress=on_progress,
            operation="digest",
        )
    except api.ApiError as exc:
        raise DigestError(f"调用大模型失败：{exc}") from exc

    if abort is not None and abort.is_set():
        raise DigestError("已中断，未写盘")

    wiki_body, todo_body = split_output(output)
    conflicts = _detect_conflicts(target, note_snapshot, target_snapshot)
    if conflicts:
        raise DigestConflictError(conflicts)
    notify(on_stage, "拆分 WIKI / TODO 两段，备份旧汇总并写盘…")
    wiki_markdown = _render_document(
        "daily-wiki", target, sources, digest_hash, wiki_body, projects=projects
    )
    todo_markdown = _render_document(
        "daily-todo", target, sources, digest_hash, todo_body, projects=projects
    )
    wiki_markdown, wiki_report = secrets_guard.apply_secret_mode(
        wiki_markdown, wiki_path, secret_mode
    )
    todo_markdown, todo_report = secrets_guard.apply_secret_mode(
        todo_markdown, todo_path, secret_mode
    )
    result.secret_report = secrets_guard.merge_reports(wiki_report, todo_report)
    try:
        backup_digest([wiki_path, todo_path])
    except OSError as exc:
        raise DigestError(f"备份旧汇总失败：{exc}") from exc
    try:
        wiki_path, todo_path = write_digest(target, wiki_markdown, todo_markdown)
    except OSError as exc:
        raise DigestError(f"写入汇总失败：{exc}") from exc
    _refresh_todo_overview(todo_summary_path(target).parent)

    result.wiki_path = wiki_path
    result.todo_path = todo_path
    result.output_chars = len(wiki_body) + len(todo_body)
    return result
