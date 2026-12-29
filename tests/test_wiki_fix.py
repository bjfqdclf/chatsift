"""Wiki fix / dedupe 两阶段计划测试：计划只读、校验冲突、备份与入链改写。"""

from __future__ import annotations

import json
import sys

import pytest

from chatsift import api, cli, wiki_dedupe, wiki_fix


def _page(title, body, *, tags="[]", sources="[raw/sessions/2026-12-01/claude.md]"):
    return (
        "---\n"
        f"title: {title}\n"
        "type: concept\n"
        "updated: 2026-12-01\n"
        f"tags: {tags}\n"
        f"sources: {sources}\n"
        "---\n\n"
        f"{body}\n"
    )


@pytest.fixture()
def wiki(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    root = vault / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    monkeypatch.setenv("SIFT_VAULT", str(vault))
    raw = vault / "raw" / "articles"
    raw.mkdir(parents=True)
    (raw / "keep.md").write_text("原文不能动\n", encoding="utf-8")
    return vault, root


def _write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_fix_plan_and_apply(wiki, monkeypatch):
    vault, root = wiki
    target = _write(
        root,
        "concepts/git.md",
        "---\ntitle: Git\ntype: concept\nupdated: 2026-12-01\n---\n\n正文提到 [[worktree]]。\n",
    )
    _write(
        root,
        "concepts/worktree.md",
        _page("Git worktree", "worktree 是 git 的工作树。"),
    )
    _write(root, "concepts/a.md", _page("A", "链接 [[git]]。"))
    fixed = _page("Git", "修复后的 Git 正文，提到 [[worktree]]。")
    monkeypatch.setattr(
        api,
        "chat",
        lambda *a, **k: json.dumps({"content": fixed, "summary": "补全 sources"}, ensure_ascii=False),
    )

    plan = wiki_fix.plan_fix()

    assert plan["operation"] == "fix"
    assert [item["path"] for item in plan["updates"]] == ["concepts/git.md"]
    assert plan["guards"], "入链页应写入校验清单"
    # 计划阶段不改页面
    assert target.read_text(encoding="utf-8").startswith("---\ntitle: Git\ntype: concept")
    assert (wiki_fix.plans_dir() / f"{plan['id']}.json").is_file()

    result = wiki_fix.apply_plan(plan, plan_path=wiki_fix.plans_dir() / f"{plan['id']}.json")

    assert result["updated"] == ["concepts/git.md"]
    assert "修复后的 Git 正文" in target.read_text(encoding="utf-8")
    backups = list((root / ".backups" / "wiki-fix").glob("*/concepts/git.md"))
    assert len(backups) == 1
    log = (root / "log.md").read_text(encoding="utf-8")
    assert "fix" in log
    # 不碰 raw/
    assert (vault / "raw" / "articles" / "keep.md").read_text(encoding="utf-8") == "原文不能动\n"
    assert not (wiki_fix.plans_dir() / f"{plan['id']}.json").exists()


def test_fix_apply_detects_modified_target_and_inbound(wiki, monkeypatch):
    _, root = wiki
    target = _write(
        root,
        "concepts/git.md",
        "---\ntitle: Git\ntype: concept\nupdated: 2026-12-01\n---\n\n正文。\n",
    )
    inbound = _write(root, "concepts/a.md", _page("A", "链接 [[git]]。"))
    monkeypatch.setattr(
        api,
        "chat",
        lambda *a, **k: json.dumps({"content": _page("Git", "新正文"), "summary": "x"}),
    )
    plan = wiki_fix.plan_fix()

    target.write_text(target.read_text(encoding="utf-8") + "\n手工改动\n", encoding="utf-8")
    with pytest.raises(wiki_fix.WikiFixConflictError, match="已修改"):
        wiki_fix.apply_plan(plan)
    assert "新正文" not in target.read_text(encoding="utf-8")

    # 恢复目标页，改动入链页同样冲突
    target.write_text(plan["updates"][0]["before_sha256"] and (
        "---\ntitle: Git\ntype: concept\nupdated: 2026-12-01\n---\n\n正文。\n"
    ), encoding="utf-8")
    inbound.write_text(inbound.read_text(encoding="utf-8") + "\n改\n", encoding="utf-8")
    with pytest.raises(wiki_fix.WikiFixConflictError, match="已修改"):
        wiki_fix.apply_plan(plan)


def test_dedupe_plan_merges_and_rewrites_inbound_links(wiki, monkeypatch):
    _, root = wiki
    left = _write(
        root,
        "concepts/git-worktree.md",
        _page("Git worktree", "git worktree 管理多个工作树，共享仓库历史。", tags="[git]"),
    )
    right = _write(
        root,
        "concepts/worktree.md",
        _page("Worktree", "git worktree 是多个工作树，共享历史，可并行开发。", tags="[git]"),
    )
    inbound = _write(
        root,
        "concepts/git.md",
        _page("Git", "版本控制，参见 [[worktree|工作树]] 与 [[concepts/worktree.md]]。", tags="[git]"),
    )
    merged = _page("Git worktree", "合并后的工作树说明，保留 [[worktree]]。", tags="[git]")
    monkeypatch.setattr(
        api,
        "chat",
        lambda *a, **k: json.dumps(
            {"keep": "left", "content": merged, "summary": "合并重复页"}, ensure_ascii=False
        ),
    )

    plan = wiki_dedupe.plan_dedupe(left="concepts/git-worktree.md", right="concepts/worktree.md")

    assert [item["path"] for item in plan["deletes"]] == ["concepts/worktree.md"]
    update_paths = {item["path"] for item in plan["updates"]}
    assert {"concepts/git-worktree.md", "concepts/git.md"} <= update_paths
    # 计划阶段页面保持原样
    assert right.is_file()

    result = wiki_fix.apply_plan(plan)

    assert result["deleted"] == ["concepts/worktree.md"]
    assert not right.exists()
    text = left.read_text(encoding="utf-8")
    assert "合并后的工作树说明" in text
    assert "[[worktree]]" not in text
    inbound_text = inbound.read_text(encoding="utf-8")
    assert "[[worktree|" not in inbound_text
    assert "git-worktree" in inbound_text
    backups = list((root / ".backups" / "wiki-dedupe").glob("*/concepts/worktree.md"))
    assert len(backups) == 1


def test_cli_fix_plan_json_and_conflict_exit_code(wiki, monkeypatch, capsys):
    _, root = wiki
    target = _write(
        root,
        "concepts/git.md",
        "---\ntitle: Git\ntype: concept\nupdated: 2026-12-01\n---\n\n正文。\n",
    )
    monkeypatch.setattr(
        api,
        "chat",
        lambda *a, **k: json.dumps({"content": _page("Git", "新正文"), "summary": "x"}),
    )
    parser = cli.build_parser()
    args = parser.parse_args(["wiki", "fix", "--plan", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    plan_id = payload["id"]
    assert payload["updates"][0]["path"] == "concepts/git.md"
    assert payload["updates"][0]["after_content"].startswith("---")

    target.write_text(target.read_text(encoding="utf-8") + "\n改\n", encoding="utf-8")
    args = parser.parse_args(["wiki", "fix", "--apply", plan_id, "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 4
    err_payload = json.loads(capsys.readouterr().out)
    assert err_payload["conflicts"]


def test_fix_plan_emits_page_and_stream_progress(wiki, monkeypatch, capsys):
    _, root = wiki
    for relative, title in (("concepts/a.md", "A"), ("concepts/b.md", "B")):
        _write(
            root,
            relative,
            f"---\ntitle: {title}\ntype: concept\nupdated: 2026-12-01\n---\n\n正文。\n",
        )
    fixed = _page("A", "修复后的正文")

    def fake_chat(messages, **kwargs):
        on_progress = kwargs.get("on_progress")
        if on_progress:
            on_progress(12, 3)
            on_progress(48, 3)
        return json.dumps({"content": fixed, "summary": "修好了"}, ensure_ascii=False)

    monkeypatch.setattr(api, "chat", fake_chat)
    events = []
    plan = wiki_fix.plan_fix(progress=events.append)
    assert [item["path"] for item in plan["updates"]] == [
        "concepts/a.md",
        "concepts/b.md",
    ]
    starts = [event for event in events if event["event"] == "page_start"]
    assert [event["index"] for event in starts] == [1, 2]
    assert [event["total"] for event in starts] == [2, 2]
    done = [event for event in events if event["event"] == "page_done"]
    assert [event["ok"] for event in done] == [True, True]
    stream = [event for event in events if event["event"] == "stream"]
    assert stream and stream[0]["page"] == "concepts/a.md"
    assert stream[0]["content_chars"] == 12
    assert stream[0]["thinking_chars"] == 3

    parser = cli.build_parser()
    args = parser.parse_args(["wiki", "fix", "--plan", "--json", "--progress"])
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["updates"]
    assert "\n[修复 1/2] concepts/a.md" in "\n" + captured.err
    assert "[模型输出 1/2] concepts/a.md · 已收 12 字（思考 3 字）" in captured.err
    assert "[修复完成 2/2] concepts/b.md" in captured.err

    # 桌面端通过环境变量开启进度，旧 CLI 会忽略该变量。
    monkeypatch.setenv("SIFT_WIKI_PROGRESS", "1")
    args = parser.parse_args(["wiki", "fix", "--plan", "--json"])
    args.func(args)
    env_captured = capsys.readouterr()
    assert json.loads(env_captured.out)["updates"]
    assert "[修复 1/2] concepts/a.md" in env_captured.err


def test_dedupe_plan_emits_progress_and_cli_prints_to_stderr(wiki, monkeypatch, capsys):
    _, root = wiki
    _write(
        root,
        "concepts/git-worktree.md",
        _page("Git worktree", "git worktree 管理多个工作树，共享仓库历史。", tags="[git]"),
    )
    _write(
        root,
        "concepts/worktree.md",
        _page("Worktree", "git worktree 是多个工作树，共享历史，可并行开发。", tags="[git]"),
    )
    merged = _page("Git worktree", "合并后的工作树说明。", tags="[git]")

    def fake_chat(messages, **kwargs):
        on_progress = kwargs.get("on_progress")
        if on_progress:
            on_progress(100, 0)
        return json.dumps(
            {"keep": "left", "content": merged, "summary": "合并重复页"},
            ensure_ascii=False,
        )

    monkeypatch.setattr(api, "chat", fake_chat)
    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "wiki",
            "dedupe",
            "--plan",
            "--json",
            "--progress",
            "--left",
            "concepts/git-worktree.md",
            "--right",
            "concepts/worktree.md",
        ]
    )
    args.func(args)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["deletes"]
    assert "[合并 1/1] concepts/git-worktree.md ↔ concepts/worktree.md" in captured.err
    assert "已收 100 字" in captured.err
    assert "[合并完成 1/1] concepts/git-worktree.md ↔ concepts/worktree.md" in captured.err


def test_cli_requires_plan_or_apply():
    parser = cli.build_parser()
    args = parser.parse_args(["wiki", "dedupe"])
    with pytest.raises(SystemExit):
        args.func(args)
