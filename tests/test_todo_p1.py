"""IDEA-0022 P1：待办配置、过滤、去重、置顶、多窗口、联合总览、CLI 与 lint。"""

import json
from datetime import date

import pytest

from chatsift import cli, kb, lint as wiki_lint

TODAY = date(2026, 12, 25)


def _seed(tmp_path):
    base = tmp_path / "kb"
    todo = base / "raw" / "todo"
    todo.mkdir(parents=True)
    (todo / "2026-12-25.md").write_text(
        "\n".join(
            [
                "## 待办",
                "",
                "- [ ] 今天高优｜优先级：高｜来源：claude｜项目：ChatSift",
                "- [ ] 重复事项｜优先级：低｜来源：codex",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (todo / "2026-12-24.md").write_text(
        "## 待办\n\n- [ ] 重复事项｜优先级：低｜来源：claude｜项目：ChatSift\n- [ ] 昨天中优｜优先级：中｜来源：codex\n",
        encoding="utf-8",
    )
    (todo / "2026-12-10.md").write_text(
        "## 待办\n\n- [ ] 旧事项｜优先级：高\n", encoding="utf-8"
    )
    (todo / "2026-12-01.md").write_text(
        "## 待办\n\n- [ ] 更旧事项｜优先级：高\n", encoding="utf-8"
    )
    wiki = base / "wiki"
    wiki.mkdir()
    return base, todo, wiki


def _cli(monkeypatch, base, argv):
    monkeypatch.setenv("SIFT_KB_DIR", str(base))
    args = cli.build_parser().parse_args(argv)
    args.func(args)


def test_todo_config_roundtrip_and_invalid_fallback(tmp_path):
    _, todo, _ = _seed(tmp_path)

    settings = kb.TodoSettings()
    assert settings.window_days == 14 and settings.review is False
    assert kb.load_todo_settings(todo) == settings

    custom = kb.TodoSettings(
        window_days=30,
        windows=(7, 30),
        priority="高",
        high_only=False,
        group_by="week",
        dedupe=True,
        title="我的待办",
        pinned=("今天高优",),
        review=True,
    )
    path = kb.save_todo_settings(kb.todo_config_root(todo), custom)
    assert path == tmp_path / "kb" / ".chatsift-todo.json"
    assert kb.load_todo_settings(todo) == custom

    path.write_text(
        json.dumps(
            {
                "window_days": 0,
                "windows": ["x", 7, 7, 999],
                "priority": 3,
                "high_only": "yes",
                "group_by": "bad",
                "title": " ",
                "pinned": [" a ", "a", ""],
                "review": True,
            }
        ),
        encoding="utf-8",
    )
    loaded = kb.load_todo_settings(todo)
    assert loaded.window_days == 14
    assert loaded.windows == (7,)
    assert loaded.priority == ""
    assert loaded.high_only is False
    assert loaded.group_by == "day"
    assert loaded.title == kb.TODO_TITLE
    assert loaded.pinned == ("a",)
    assert loaded.review is True

    path.write_text("{broken", encoding="utf-8")
    assert kb.load_todo_settings(todo) == kb.TodoSettings()


def test_filter_dedupe_merge_pins_and_project_field(tmp_path):
    _, todo, _ = _seed(tmp_path)
    items = kb.scan_open_todos(todo, today=TODAY)
    assert any(item.project == "ChatSift" for item in items)

    high = kb.scan_open_todos(todo, today=TODAY, high_only=True)
    assert [item.text for item in high] == ["今天高优"]
    medium = kb.scan_open_todos(todo, today=TODAY, priority="中")
    assert [item.text for item in medium] == ["昨天中优"]

    deduped = kb.scan_open_todos(todo, today=TODAY, dedupe=True)
    repeated = [item for item in deduped if item.text == "重复事项"]
    assert len(repeated) == 1
    assert repeated[0].day == "2026-12-25"
    assert repeated[0].source == "codex"
    assert repeated[0].project == "ChatSift"
    assert repeated[0].duplicate_days == ("2026-12-24",)

    pinned = kb.scan_open_todos(todo, today=TODAY, pinned=("昨天中优",))
    assert pinned[0].text == "昨天中优" and pinned[0].pinned
    assert not pinned[1].pinned
    pinned_deduped = kb.scan_open_todos(
        todo, today=TODAY, dedupe=True, pinned=("昨天中优", "重复事项")
    )
    assert [item.text for item in pinned_deduped[:2]] == ["昨天中优", "重复事项"]
    assert all(item.pinned for item in pinned_deduped[:2])
    assert not pinned_deduped[2].pinned

    window7 = kb.scan_open_todos(todo, today=TODAY, days=7)
    assert all(item.day != "2026-12-10" for item in window7)
    window30 = kb.scan_open_todos(todo, today=TODAY, days=30)
    assert any(item.day == "2026-12-01" for item in window30)


def test_render_custom_title_groups_windows_and_review(tmp_path):
    base, todo, wiki = _seed(tmp_path)
    settings = kb.TodoSettings(
        window_days=14,
        windows=(7, 30),
        title="项目待办",
        group_by="month",
        dedupe=True,
        pinned=("昨天中优",),
        review=True,
    )
    pages = kb.render_todo_pages(todo, wiki, today=TODAY, settings=settings)
    assert set(pages) == {
        wiki / "TODO.md",
        wiki / "TODO-7.md",
        wiki / "TODO-30.md",
        wiki / "REVIEW.md",
    }
    main = pages[wiki / "TODO.md"]
    assert "title: 项目待办" in main
    assert "# 项目待办" in main
    assert "## 置顶" in main
    assert "## 2026-12" in main
    assert "另见：2026-12-24" in main
    assert "项目：ChatSift" in main
    assert "重复事项" in main
    assert main.count("重复事项") == 1
    assert "open_count: 3" in main
    assert "window_days: 7" in pages[wiki / "TODO-7.md"]
    assert "window_days: 30" in pages[wiki / "TODO-30.md"]
    review = pages[wiki / "REVIEW.md"]
    assert "type: wiki-review" in review
    assert "待办与问题总览" in review
    assert "跨天未完成待办" in review and "开放问题" in review
    assert "昨天中优" in review

    week = kb.render_todo_overview(
        todo, wiki, today=TODAY, settings=kb.TodoSettings(group_by="week")
    )
    assert "2026-W52" in week
    by_source = kb.render_todo_overview(
        todo, wiki, today=TODAY, settings=kb.TodoSettings(group_by="source")
    )
    assert "## 来源：claude" in by_source and "## 来源：codex" in by_source
    by_project = kb.render_todo_overview(
        todo, wiki, today=TODAY, settings=kb.TodoSettings(group_by="project")
    )
    assert "## 项目：ChatSift" in by_project and "## 项目：未标注项目" in by_project

    # 默认不生成 REVIEW / 多窗口页，保持 P0 文件集合
    written = kb.write_todo_overview(wiki, todo, today=TODAY)
    assert written == wiki / "TODO.md"
    assert not (wiki / "REVIEW.md").exists()
    assert not (wiki / "TODO-7.md").exists()


def test_complete_open_todo_backs_up_and_writes_only_matching_line(tmp_path):
    _, todo, _ = _seed(tmp_path)
    target = todo / "2026-12-25.md"
    before = target.read_text(encoding="utf-8")

    stamp = kb.datetime(2026, 12, 25, 10, 30, 0)
    path = kb.complete_open_todo(todo, "2026-12-25", "重复事项", now=stamp)
    assert path == target
    after = target.read_text(encoding="utf-8")
    assert "- [x] 重复事项｜优先级：低｜来源：codex" in after
    assert "- [ ] 今天高优｜优先级：高｜来源：claude｜项目：ChatSift" in after
    backup = (
        tmp_path
        / "kb"
        / ".backups"
        / "todo"
        / "20261225-103000"
        / "raw"
        / "todo"
        / "2026-12-25.md"
    )
    assert backup.read_text(encoding="utf-8") == before

    with pytest.raises(ValueError, match="未找到未完成待办"):
        kb.complete_open_todo(todo, "2026-12-25", "重复事项")
    with pytest.raises(ValueError, match="日期格式"):
        kb.complete_open_todo(todo, "2026/12/25", "今天高优")
    with pytest.raises(FileNotFoundError):
        kb.complete_open_todo(todo, "2026-12-23", "不存在")


def test_cli_todo_list_config_pin_build_complete_json(monkeypatch, capsys, tmp_path):
    base, todo, wiki = _seed(tmp_path)

    _cli(monkeypatch, base, ["todo", "list", "--today", "2026-12-25", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["open_count"] == 4
    assert payload["items"][0]["project"] == "ChatSift"
    assert payload["groups"]["2026-12-25"]

    _cli(
        monkeypatch,
        base,
        [
            "todo",
            "list",
            "--today",
            "2026-12-25",
            "--high-only",
            "--dedupe",
            "--group-by",
            "source",
            "--json",
        ],
    )
    filtered = json.loads(capsys.readouterr().out)
    assert filtered["high_only"] is True
    assert filtered["dedupe"] is True
    assert filtered["group_by"] == "source"
    assert filtered["open_count"] == 1
    assert "claude" in filtered["groups"]

    _cli(
        monkeypatch,
        base,
        [
            "todo",
            "config",
            "--days",
            "7",
            "--windows",
            "7,30",
            "--priority",
            "高",
            "--group-by",
            "week",
            "--dedupe",
            "--title",
            "自定义待办",
            "--review",
            "--remind",
            "--json",
        ],
    )
    cfg = json.loads(capsys.readouterr().out)
    assert cfg["changed"] is True
    assert cfg["window_days"] == 7 and cfg["windows"] == [7, 30]
    assert cfg["priority"] == "高" and cfg["group_by"] == "week"
    assert cfg["title"] == "自定义待办" and cfg["review"] is True
    assert cfg["remind"] is True
    assert (base / ".chatsift-todo.json").is_file()

    _cli(monkeypatch, base, ["todo", "pin", "重复事项", "--json"])
    pinned = json.loads(capsys.readouterr().out)
    assert pinned["pinned"] == ["重复事项"]
    _cli(monkeypatch, base, ["todo", "unpin", "重复事项", "--json"])
    assert json.loads(capsys.readouterr().out)["pinned"] == []
    _cli(monkeypatch, base, ["todo", "config", "--priority", "clear", "--json"])
    assert json.loads(capsys.readouterr().out)["priority"] == ""

    _cli(monkeypatch, base, ["todo", "build", "--today", "2026-12-25", "--json"])
    built = json.loads(capsys.readouterr().out)
    assert built["path"] == str(wiki / "TODO.md")
    assert built["review_generated"] is True
    assert (wiki / "TODO-7.md").is_file() and (wiki / "TODO-30.md").is_file()
    assert (wiki / "REVIEW.md").is_file()
    assert "title: 自定义待办" in (wiki / "TODO.md").read_text(encoding="utf-8")

    _cli(monkeypatch, base, ["todo", "complete", "2026-12-25", "重复事项", "--dry-run"])
    assert "将把" in capsys.readouterr().out
    _cli(monkeypatch, base, ["todo", "complete", "2026-12-25", "重复事项", "--json"])
    done = json.loads(capsys.readouterr().out)
    assert done["path"] == str(todo / "2026-12-25.md")
    assert "- [x] 重复事项" in (todo / "2026-12-25.md").read_text(encoding="utf-8")


def test_lint_reports_stale_todo_page(tmp_path):
    root = tmp_path / "wiki"
    (root / "concepts").mkdir(parents=True)
    (root / "concepts" / "good.md").write_text(
        "---\ntitle: 好页\ntype: concept\ntags: [git]\nsources: [DailySiftWiki/2026-12-01.md]\nupdated: 2026-12-01\n---\n\n正文。\n",
        encoding="utf-8",
    )
    (root / "TODO.md").write_text(
        "---\ntitle: 跨天未完成待办\ntype: wiki-todo\nupdated: 2026-12-01\nwindow_days: 14\nopen_count: 0\n---\n\n# 跨天未完成待办\n",
        encoding="utf-8",
    )
    (root / "TODO-7.md").write_text(
        "---\ntitle: 最近 7 天\ntype: wiki-todo\nupdated: 2026-12-20\nwindow_days: 7\nopen_count: 0\n---\n",
        encoding="utf-8",
    )
    (root / "REVIEW.md").write_text(
        "---\ntitle: 待办与问题总览\ntype: wiki-review\nupdated: 2026-12-20\n---\n",
        encoding="utf-8",
    )

    result = wiki_lint.collect(root, today=TODAY)
    stale = [issue for issue in result.issues if issue.code == "todo.stale"]
    assert len(stale) == 1 and stale[0].page == "TODO.md"
    assert stale[0].level == wiki_lint.INFO
    assert "7 天" not in stale[0].message and "24 天" in stale[0].message
    assert not any(
        issue.code == "file.misplaced" and issue.page in {"TODO.md", "TODO-7.md", "REVIEW.md"}
        for issue in result.issues
    )

    fresh = wiki_lint.collect(root, today=date(2026, 12, 5))
    assert not [issue for issue in fresh.issues if issue.code == "todo.stale"]
