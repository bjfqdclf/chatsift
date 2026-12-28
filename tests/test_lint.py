"""sift wiki lint：结构检查、报告落盘与 CLI。"""

import json
from datetime import date

import pytest

from chatsift import lint as wiki_lint

TODAY = date(2026, 12, 5)


def _page(path, *, title="页面", kind="concept", tags="[git]", sources="[wiki/sources/2026-12-01.md]", updated="2026-12-01", body="正文。"):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---"]
    if title is not None:
        lines.append(f"title: {title}")
    if kind is not None:
        lines.append(f"type: {kind}")
    if tags is not None:
        lines.append(f"tags: {tags}")
    if sources is not None:
        lines.append("sources:")
        for item in sources.strip("[]").split(","):
            item = item.strip()
            if item:
                lines.append(f"  - {item}")
    if updated is not None:
        lines.append(f"updated: {updated}")
    lines.extend(["---", "", body])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _wiki(tmp_path):
    root = tmp_path / "wiki"
    _page(root / "concepts" / "good.md", title="好页")
    _page(
        root / "concepts" / "bad.md",
        title=None,
        kind=None,
        sources=None,
        updated=None,
        body="",
    )
    _page(root / "concepts" / "dup-a.md", title="重复标题")
    _page(root / "concepts" / "dup-b.md", title="重复标题")
    _page(root / "concepts" / "broken.md", title="悬空链接", body="见 [[nowhere]]。")
    _page(root / "entities" / "tool.md", title="工具", kind="entity")
    _page(root / "notes" / "misplaced.md", title="放错地方")
    return root


def test_collect_reports_structural_problems(tmp_path):
    result = wiki_lint.collect(_wiki(tmp_path), today=TODAY)
    codes = {issue.code for issue in result.issues}

    assert {"frontmatter.title", "frontmatter.type", "frontmatter.updated"} <= codes
    assert "sources.empty" in codes
    assert "body.empty" in codes
    assert "link.broken" in codes
    assert "title.duplicate" in codes
    assert "file.misplaced" in codes
    assert result.pages == 6  # notes/ 下的页面不参与索引，由 misplaced 检查单独报
    assert result.errors
    assert "frontmatter 缺少 title" in result.report
    assert "## 错误" in result.report


def test_collect_ignores_source_and_template_pages(tmp_path):
    root = tmp_path / "wiki"
    _page(root / "concepts" / "a.md", title="A", body="见 [[b]]。")
    _page(root / "entities" / "b.md", title="B", kind="entity")
    _page(root / "sources" / "2026-12-01.md", title="来源页", kind="source")
    _page(root / "templates" / "concept.md", title="模板", kind="concept")

    result = wiki_lint.collect(root, today=TODAY)

    assert result.issues == []


def test_collect_flags_unknown_type_and_bad_dates(tmp_path):
    root = tmp_path / "wiki"
    _page(root / "concepts" / "weird.md", kind="todo", updated="昨天")
    result = wiki_lint.collect(root, today=TODAY)
    codes = {issue.code for issue in result.issues}

    assert "type.unknown" in codes
    assert "updated.invalid" in codes


def test_collect_is_clean_for_healthy_pages(tmp_path):
    root = tmp_path / "wiki"
    _page(root / "concepts" / "a.md", title="A", body="见 [[b]]。")
    _page(root / "entities" / "b.md", title="B", kind="entity")
    result = wiki_lint.collect(root, today=TODAY)

    assert result.errors == []
    assert result.issues == []


def test_lint_writes_outputs_report_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _page(tmp_path / "wiki" / "concepts" / "good.md", title="好页")

    first = wiki_lint.lint(today=TODAY)

    report = tmp_path / "outputs" / "lint.md"
    assert first.path == report
    assert report.is_file()
    assert "页面：1" in report.read_text(encoding="utf-8")
    mtime = report.stat().st_mtime_ns

    wiki_lint.lint(today=TODAY)
    assert report.stat().st_mtime_ns == mtime


def test_lint_dry_run_does_not_write(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _page(tmp_path / "wiki" / "concepts" / "good.md", title="好页")

    result = wiki_lint.lint(dry_run=True, today=TODAY)

    assert result.dry_run is True
    assert not (tmp_path / "outputs" / "lint.md").exists()
    assert "知识库检查" in result.report


def test_cli_wiki_lint_json_exits_nonzero_on_error(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _page(tmp_path / "wiki" / "concepts" / "bad.md", title=None)

    args = cli.build_parser().parse_args(["wiki", "lint", "--json", "--dry-run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["error"] >= 1


def test_cli_wiki_lint_dry_run_failure_does_not_write_anything(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _page(tmp_path / "wiki" / "concepts" / "bad.md", title=None)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "wiki", "lint", "--json", "--dry-run"])

    with pytest.raises(SystemExit) as excinfo:
        cli.main()

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["counts"]["error"] >= 1
    assert "报错原文已写入" not in captured.err
    assert not (tmp_path / "outputs").exists()


def test_cli_wiki_lint_ok_on_healthy_kb(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _page(tmp_path / "wiki" / "concepts" / "a.md", title="A", body="见 [[b]]。")
    _page(tmp_path / "wiki" / "entities" / "b.md", title="B", kind="entity")

    args = cli.build_parser().parse_args(["wiki", "lint"])
    args.func(args)

    out = capsys.readouterr().out
    assert "0 错误" in out
    assert (tmp_path / "outputs" / "lint.md").is_file()


def _near_duplicate_wiki(tmp_path):
    root = tmp_path / "wiki"
    body = "git rebase rewrites commit history safely and keeps patches linear"
    _page(
        root / "concepts" / "git-rebase.md",
        title="Git Rebase",
        tags="[git]",
        sources="[wiki/sources/2026-12-01.md]",
        body=body,
    )
    _page(
        root / "concepts" / "rebase-usage.md",
        title="Rebase 用法",
        tags="[git]",
        sources="[wiki/sources/2026-12-01.md]",
        body=body,
    )
    return root


def test_collect_near_duplicates_off_by_default(tmp_path):
    root = _near_duplicate_wiki(tmp_path)

    default = wiki_lint.collect(root, today=TODAY)
    enabled = wiki_lint.collect(root, today=TODAY, near_duplicates=True)

    assert default.near_duplicates is None
    assert "近义重复候选" not in default.report
    default_payload = json.loads(wiki_lint.as_json(default))
    assert "near_duplicates" not in default_payload

    assert enabled.near_duplicates is not None
    assert len(enabled.near_duplicates) == 1
    assert "## 近义重复候选（1）" in enabled.report
    assert "`concepts/git-rebase.md`" in enabled.report
    assert "依据：" in enabled.report

    payload = json.loads(wiki_lint.as_json(enabled))
    entries = payload["near_duplicates"]
    assert len(entries) == 1
    assert set(entries[0]) >= {"left", "right", "score", "signals"}
    assert entries[0]["left"] < entries[0]["right"]


def test_collect_near_duplicates_reports_no_candidates(tmp_path):
    root = tmp_path / "wiki"
    _page(
        root / "concepts" / "alpha.md",
        title="Alpha",
        tags="[tag-a]",
        sources="[s1]",
        body="alpha one two three",
    )
    _page(
        root / "concepts" / "beta.md",
        title="Beta",
        tags="[tag-b]",
        sources="[s2]",
        body="beta four five six",
    )

    result = wiki_lint.collect(root, today=TODAY, near_duplicates=True)

    assert result.near_duplicates == []
    assert "## 近义重复候选（0）" in result.report
    assert "未发现候选。" in result.report


def test_collect_near_duplicates_notes_missing_kb(tmp_path):
    result = wiki_lint.collect(tmp_path / "missing", today=TODAY, near_duplicates=True)

    assert result.near_duplicates == []
    assert "知识库不存在或无页面，未发现候选。" in result.report


def test_lint_near_duplicates_dry_run_does_not_write(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _near_duplicate_wiki(tmp_path)

    result = wiki_lint.lint(dry_run=True, today=TODAY, near_duplicates=True)

    assert result.near_duplicates is not None and len(result.near_duplicates) == 1
    assert "近义重复候选" in result.report
    assert not (tmp_path / "outputs" / "lint.md").exists()


def test_lint_near_duplicates_writes_report_section(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _near_duplicate_wiki(tmp_path)

    wiki_lint.lint(today=TODAY, near_duplicates=True)

    report = (tmp_path / "outputs" / "lint.md").read_text(encoding="utf-8")
    assert "## 近义重复候选（1）" in report
    assert "Git Rebase" in report
    assert "Rebase 用法" in report


def test_cli_wiki_lint_json_adds_near_duplicates_only_with_flag(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _near_duplicate_wiki(tmp_path)

    default_args = cli.build_parser().parse_args(["wiki", "lint", "--json", "--dry-run"])
    default_args.func(default_args)
    default_payload = json.loads(capsys.readouterr().out)
    assert "near_duplicates" not in default_payload

    args = cli.build_parser().parse_args(
        ["wiki", "lint", "--json", "--dry-run", "--near-duplicates"]
    )
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["near_duplicates"]) == 1
    entry = payload["near_duplicates"][0]
    assert set(entry) >= {"left", "right", "score", "signals"}


def test_cli_wiki_lint_near_duplicates_prints_and_writes_section(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _near_duplicate_wiki(tmp_path)

    args = cli.build_parser().parse_args(["wiki", "lint", "--near-duplicates"])
    args.func(args)

    out = capsys.readouterr().out
    assert "近义重复候选：1 对" in out
    assert "依据：" in out
    report = (tmp_path / "outputs" / "lint.md").read_text(encoding="utf-8")
    assert "近义重复候选" in report


def test_collect_ignores_generated_todo_page(tmp_path):
    root = _wiki(tmp_path)
    (root / "TODO.md").write_text(
        "---\ntitle: 跨天未完成待办\ntype: wiki-todo\nupdated: 2026-12-05\n"
        "window_days: 14\nopen_count: 0\n---\n\n# 跨天未完成待办\n",
        encoding="utf-8",
    )

    result = wiki_lint.collect(root, today=TODAY)

    assert result.pages == 6
    assert "notes/misplaced.md" in {issue.page for issue in result.issues}
    assert all(
        not (issue.code == "file.misplaced" and issue.page == "TODO.md")
        for issue in result.issues
    )
