"""``sift wiki lint``：静态检查知识库，报告写到 ``outputs/lint.md``。

只读页面 + 写一份报告，不调模型、不改页面。检查项分三档：

- **error**：结构坏了（frontmatter 缺字段、类型不认识），脚本应判失败；
- **warn**：能跑但会拖累检索（悬空双链、重复标题、文件名不规范）；
- **info**：建议关注（孤岛页、很久没更新）。

``sift doctor`` 管「环境是否可用」，``sift wiki lint`` 管「页面是否健康」。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from chatsift import wiki_similarity
from chatsift.parse import parse_frontmatter
from chatsift.vault import outputs_dir
from chatsift.wiki_index import (
    ALLOWED_PREFIXES,
    KIND_LABELS,
    WikiIndex,
    wiki_root,
)
from chatsift.wiki_view import build_graph

ERROR = "error"
WARN = "warn"
INFO = "info"
LEVELS = (ERROR, WARN, INFO)
LEVEL_LABELS = {ERROR: "错误", WARN: "警告", INFO: "提示"}
LEVEL_ORDER = {level: position for position, level in enumerate(LEVELS)}

REPORT_NAME = "lint.md"
STALE_DAYS = 180
ALLOWED_TYPES = {"concept", "entity", "skill", "synthesis"}
META_FILES = {
    "index.md",
    "log.md",
    "map.md",
    "overview.md",
    "QUESTIONS.md",
    "TODO.md",
    "REVIEW.md",
}
TODO_PAGE_PATTERN = re.compile(r"^TODO-\d+\.md$")
TODO_STALE_DAYS = 7
# sources/ 是输入侧来源页，本来就不参与检索；templates/ 是骨架
SKIP_DIRS = (".backups", "templates", "sources")


@dataclass(frozen=True)
class Issue:
    """一条检查结果。"""

    level: str
    code: str
    page: str
    message: str


@dataclass
class LintResult:
    """一次检查的结果与报告。"""

    root: Path
    pages: int
    issues: list[Issue] = field(default_factory=list)
    report: str = ""
    path: Path | None = None
    dry_run: bool = False
    near_duplicates: list[wiki_similarity.NearDuplicate] | None = None

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == WARN]

    @property
    def infos(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == INFO]

    def counts(self) -> dict[str, int]:
        return {level: sum(1 for issue in self.issues if issue.level == level) for level in LEVELS}


# ---------------------------------------------------------------------------
# 单页检查
# ---------------------------------------------------------------------------


def _parse_day(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def _slug_ok(stem: str) -> bool:
    if not stem:
        return False
    return all(char.islower() or char.isdigit() or char in "-_" for char in stem)


def _check_page(page, index: WikiIndex, today: date) -> list[Issue]:
    """检查一页；``page`` 是 ``wiki_index.Page``。"""
    issues: list[Issue] = []
    relative = page.relative
    meta, body = parse_frontmatter(page.text)

    for key in ("title", "type", "updated"):
        if not str(meta.get(key) or "").strip():
            issues.append(Issue(ERROR, f"frontmatter.{key}", relative, f"frontmatter 缺少 {key}"))

    kind = str(meta.get("type") or "").strip().lower()
    if kind and kind not in ALLOWED_TYPES:
        allowed = " / ".join(sorted(ALLOWED_TYPES))
        issues.append(
            Issue(ERROR, "type.unknown", relative, f"type 是 {kind}，只允许 {allowed}")
        )

    if not page.sources:
        issues.append(Issue(WARN, "sources.empty", relative, "sources 为空，页面无法追溯出处"))

    if not body.strip():
        issues.append(Issue(WARN, "body.empty", relative, "正文为空"))

    if not _slug_ok(Path(relative).stem):
        issues.append(
            Issue(WARN, "slug.style", relative, "文件名建议全小写、用连字符（拼音或英文）")
        )

    missing = [link for link in page.links if index.get(link, refresh=False) is None]
    for link in dict.fromkeys(missing):
        issues.append(Issue(WARN, "link.broken", relative, f"双链指向不存在的页面：{link}"))

    stamp = _parse_day(page.updated)
    if page.updated and stamp is None:
        issues.append(Issue(WARN, "updated.invalid", relative, f"updated 不是日期：{page.updated}"))
    elif stamp is not None:
        if stamp > today:
            issues.append(Issue(WARN, "updated.future", relative, f"updated 在未来：{stamp}"))
        elif (today - stamp).days > STALE_DAYS:
            issues.append(
                Issue(INFO, "page.stale", relative, f"已经 {(today - stamp).days} 天没更新")
            )

    return issues


# ---------------------------------------------------------------------------
# 全库检查
# ---------------------------------------------------------------------------


def _check_duplicate_titles(pages: list) -> list[Issue]:
    owners: dict[str, list[str]] = {}
    for page in pages:
        title = page.title.strip()
        if title:
            owners.setdefault(title, []).append(page.relative)
    issues: list[Issue] = []
    for title, relatives in owners.items():
        if len(relatives) < 2:
            continue
        others = "、".join(relatives)
        for relative in relatives:
            issues.append(
                Issue(WARN, "title.duplicate", relative, f"标题「{title}」重复：{others}")
            )
    return issues


def _check_misplaced(root: Path) -> list[Issue]:
    """wiki/ 下不属于四种页面、也不是已知元文件的 Markdown。"""
    if not root.is_dir():
        return []
    issues: list[Issue] = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        if relative in META_FILES or TODO_PAGE_PATTERN.match(relative):
            continue
        if relative.startswith(ALLOWED_PREFIXES):
            continue
        if any(part in SKIP_DIRS for part in Path(relative).parts):
            continue
        issues.append(
            Issue(
                WARN,
                "file.misplaced",
                relative,
                "不在 concepts / entities / skills / synthesis 下，不会被检索到",
            )
        )
    return issues



def _check_todo_freshness(root: Path, today: date) -> list[Issue]:
    """提示过期的 `TODO.md`（P1）：超过 7 天未刷新时给出 info，不改页面。"""
    page = root / "TODO.md"
    if not page.is_file():
        return []
    try:
        text = page.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    meta, _ = parse_frontmatter(text)
    updated = _parse_day(str(meta.get("updated") or ""))
    if updated is not None and (today - updated).days <= TODO_STALE_DAYS:
        return []
    days_text = f"{(today - updated).days} 天" if updated is not None else "未知天数"
    return [
        Issue(
            INFO,
            "todo.stale",
            "TODO.md",
            f"待办总览已过期（{days_text}未刷新），运行 sift todo build 或 sift compile 更新",
        )
    ]


def collect(
    root: Path | None = None,
    *,
    today: date | None = None,
    near_duplicates: bool = False,
) -> LintResult:
    """扫描整个知识库，返回检查结果（不写盘）。"""
    base = Path(root) if root is not None else wiki_root()
    anchor = today or date.today()
    index = WikiIndex(base)
    pages = index.pages()

    issues: list[Issue] = []
    for page in pages:
        issues.extend(_check_page(page, index, anchor))

    graph = build_graph(index)
    orphans = set(graph["orphans"])
    for page in pages:
        if page.relative in orphans:
            issues.append(
                Issue(INFO, "page.orphan", page.relative, "没有任何关系，考虑补双链或标签")
            )

    issues.extend(_check_duplicate_titles(pages))
    issues.extend(_check_misplaced(base))
    issues.extend(_check_todo_freshness(base, anchor))

    issues.sort(key=lambda issue: (LEVEL_ORDER[issue.level], issue.page, issue.code))
    candidates = (
        wiki_similarity.find_near_duplicates(pages) if near_duplicates else None
    )
    report = render_report(pages, issues, today=anchor, near_duplicates=candidates)
    return LintResult(
        root=base,
        pages=len(pages),
        issues=issues,
        report=report,
        near_duplicates=candidates,
    )


def _render_near_duplicates(
    candidates: list[wiki_similarity.NearDuplicate], *, page_count: int
) -> list[str]:
    lines = ["", f"## 近义重复候选（{len(candidates)}）", ""]
    if not candidates:
        if page_count == 0:
            lines.append("知识库不存在或无页面，未发现候选。")
        else:
            lines.append("未发现候选。")
        return lines
    for item in candidates:
        lines.append(
            f"- `{item.left}`（{item.left_title}） ↔ `{item.right}`（{item.right_title}）"
            f" — 相似度 {item.score:.2f}"
        )
        lines.append(f"  - 依据：{item.signals.describe()}")
    return lines


def render_report(
    pages: list,
    issues: list[Issue],
    *,
    today: date | None = None,
    near_duplicates: list[wiki_similarity.NearDuplicate] | None = None,
) -> str:
    """生成 ``outputs/lint.md`` 的完整文本。"""
    stamp = (today or date.today()).isoformat()
    counts = {level: sum(1 for issue in issues if issue.level == level) for level in LEVELS}
    lines = [
        "---",
        "title: 知识库检查",
        "type: wiki-lint",
        f"updated: {stamp}",
        "---",
        "",
        "# 知识库检查",
        "",
        f"- 页面：{len(pages)}",
        f"- 问题：{counts[ERROR]} 个错误 · {counts[WARN]} 个警告 · {counts[INFO]} 个提示",
    ]

    kinds: dict[str, int] = {}
    for page in pages:
        kinds[page.kind] = kinds.get(page.kind, 0) + 1
    if kinds:
        text = " / ".join(
            f"{KIND_LABELS.get(kind, kind)} {count}"
            for kind, count in kinds.items()
            if kind in KIND_LABELS
        )
        if text:
            lines.append(f"- 类型：{text}")

    if not issues:
        lines.extend(["", "没有发现问题 ✅"])
    else:
        for level in LEVELS:
            items = [issue for issue in issues if issue.level == level]
            if not items:
                continue
            lines.extend(["", f"## {LEVEL_LABELS[level]}（{len(items)}）", ""])
            for issue in items:
                lines.append(f"- `{issue.page}` — {issue.message}")
    if near_duplicates is not None:
        lines.extend(_render_near_duplicates(near_duplicates, page_count=len(pages)))
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def lint(
    root: Path | None = None,
    *,
    output: Path | None = None,
    dry_run: bool = False,
    today: date | None = None,
    near_duplicates: bool = False,
) -> LintResult:
    """检查并写报告；内容没变就不写盘。"""
    result = collect(root, today=today, near_duplicates=near_duplicates)
    result.dry_run = dry_run
    target = (
        Path(output).expanduser()
        if output is not None
        else outputs_dir() / REPORT_NAME
    )
    result.path = target
    if dry_run:
        return result

    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_text(encoding="utf-8") != result.report:
        target.write_text(result.report, encoding="utf-8")
    return result


def as_json(result: LintResult) -> str:
    """给 ``--json`` 用的稳定结构。"""
    payload: dict[str, object] = {
        "root": str(result.root),
        "pages": result.pages,
        "counts": result.counts(),
        "issues": [
            {
                "level": issue.level,
                "code": issue.code,
                "page": issue.page,
                "message": issue.message,
            }
            for issue in result.issues
        ],
        "path": str(result.path) if result.path else None,
    }
    if result.near_duplicates is not None:
        payload["near_duplicates"] = [
            item.to_dict() for item in result.near_duplicates
        ]
    return json.dumps(payload, ensure_ascii=False, indent=2)
