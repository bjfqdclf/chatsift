"""sift init：建标准知识库、生成说明文件、迁移旧布局。"""

import pytest

from chatsift import config, kb


def _read(path):
    return path.read_text(encoding="utf-8")


def test_plan_init_builds_standard_structure(tmp_path):
    plan = kb.plan_init(home=tmp_path)

    root = tmp_path / "chatsift-knowledge"
    assert plan.root == root
    assert plan.home == tmp_path.resolve()
    assert root / "raw" / "sessions" in plan.dirs
    assert root / "raw" / "clippings" in plan.dirs
    assert root / "wiki" / "concepts" in plan.dirs
    assert root / "wiki" / "sources" in plan.dirs
    assert root / "outputs" in plan.dirs
    assert root / "scripts" in plan.dirs
    assert root / "README.md" in plan.files
    assert root / "AGENTS.md" in plan.files
    assert root / "wiki" / "templates" / "concept.md" in plan.files
    assert not root.exists()


def test_apply_init_writes_and_keeps_existing(tmp_path):
    root = tmp_path / "kb"
    plan = kb.plan_init(kb=root)
    (plan.root / "README.md").parent.mkdir(parents=True)
    (plan.root / "README.md").write_text("我自己写的\n", encoding="utf-8")

    result = kb.apply_init(plan)

    assert (plan.root / "README.md").read_text(encoding="utf-8") == "我自己写的\n"
    assert plan.root / "README.md" in result.kept_files
    assert (plan.root / "AGENTS.md").is_file()
    assert (plan.root / "wiki" / "concepts").is_dir()
    assert (plan.root / "wiki" / "templates" / "concept.md").is_file()
    assert (plan.root / "scripts" / "lint.sh").stat().st_mode & 0o111


def test_init_writes_home_config_and_generated_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    result = kb.init(home=tmp_path / "项目")

    cfg = tmp_path / "config" / "chatsift" / ".env"
    assert result.config_file == cfg
    assert f'SIFT_HOME="{tmp_path / "项目"}"' in _read(cfg)
    root = tmp_path / "项目" / "chatsift-knowledge"
    assert (root / "wiki" / "index.md").is_file()
    assert (root / "wiki" / "overview.md").is_file()
    assert (root / "wiki" / "QUESTIONS.md").is_file()
    assert (root / "wiki" / "TODO.md").is_file()
    assert (root / "wiki" / "map.md").is_file()
    assert config.vault_path() == root


def test_init_with_kb_only_writes_kb_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.delenv("SIFT_VAULT", raising=False)

    result = kb.init(kb=tmp_path / "自定义知识库")

    cfg = tmp_path / "config" / "chatsift" / ".env"
    assert f'SIFT_KB_DIR="{tmp_path / "自定义知识库"}"' in _read(cfg)
    assert result.plan.home is None


def test_migrate_moves_legacy_tree_and_keeps_backup(tmp_path, monkeypatch):
    old = tmp_path / "老库"
    (old / "Daily" / "2026-12-01").mkdir(parents=True)
    (old / "Daily" / "2026-12-01" / "claude.md").write_text("会话原文", encoding="utf-8")
    (old / "Daily" / "2026-11-30-codex.md").write_text("旧扁平", encoding="utf-8")
    (old / "DailySiftWiki").mkdir()
    (old / "DailySiftWiki" / "2026-12-01.md").write_text("来源页", encoding="utf-8")
    (old / "DailySiftTODO").mkdir()
    (old / "DailySiftTODO" / "2026-12-01.md").write_text(
        "## 未解决 / 待确认\n\n- 还要不要支持 PDF？\n", encoding="utf-8"
    )
    (old / "SiftWiki" / "concepts").mkdir(parents=True)
    (old / "SiftWiki" / "concepts" / "git.md").write_text("概念页", encoding="utf-8")
    (old / "SiftWiki" / ".state.json").write_text("{}", encoding="utf-8")
    (old / ".obsidian").mkdir()
    (old / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("SIFT_VAULT", str(old))
    monkeypatch.delenv("SIFT_HOME", raising=False)

    result = kb.init(home=tmp_path / "项目", migrate_old=True)

    root = tmp_path / "项目" / "chatsift-knowledge"
    assert (root / "raw" / "sessions" / "2026-12-01" / "claude.md").read_text(
        encoding="utf-8"
    ) == "会话原文"
    # 旧版扁平笔记在迁移后按日期归位
    assert (root / "raw" / "sessions" / "2026-11-30" / "codex.md").is_file()
    assert (root / "wiki" / "sources" / "2026-12-01.md").is_file()
    assert (root / "raw" / "todo" / "2026-12-01.md").is_file()
    assert (root / "wiki" / "concepts" / "git.md").is_file()
    assert (root / "wiki" / ".state.json").is_file()
    assert (root / ".obsidian" / "app.json").is_file()
    assert not (old / "Daily").exists()
    assert result.backup is not None and result.backup.is_dir()
    assert (result.backup / "Daily" / "2026-12-01" / "claude.md").is_file()
    # 开放问题进了 QUESTIONS
    questions = (root / "wiki" / "QUESTIONS.md").read_text(encoding="utf-8")
    assert "还要不要支持 PDF" in questions


def test_migrate_skips_existing_target_files(tmp_path):
    old = tmp_path / "old"
    (old / "DailySiftWiki").mkdir(parents=True)
    (old / "DailySiftWiki" / "2026-12-01.md").write_text("旧内容", encoding="utf-8")
    root = tmp_path / "kb"
    target = root / "wiki" / "sources" / "2026-12-01.md"
    target.parent.mkdir(parents=True)
    target.write_text("新内容", encoding="utf-8")

    moves, _ = kb.migrate(old, root)

    assert target.read_text(encoding="utf-8") == "新内容"
    assert any(not move.done for move in moves)


def test_init_dry_run_touches_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "老库"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    (tmp_path / "老库" / "Daily").mkdir(parents=True)
    (tmp_path / "老库" / "Daily" / "2026-12-01-claude.md").write_text("x", encoding="utf-8")

    result = kb.init(home=tmp_path / "项目", migrate_old=True, dry_run=True)

    assert not (tmp_path / "项目" / "chatsift-knowledge").exists()
    assert not (tmp_path / "config" / "chatsift" / ".env").exists()
    assert (tmp_path / "老库" / "Daily" / "2026-12-01-claude.md").is_file()
    assert all(move.done for move in result.moves)
    assert result.config_file is None


def test_render_questions_lists_pending(tmp_path):
    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    (todo / "2026-12-01.md").write_text(
        "## 待办\n\n- [ ] 不该出现\n\n## 未解决 / 待确认\n\n- 问题 A\n- 问题 B\n",
        encoding="utf-8",
    )

    text = kb.render_questions(todo)

    assert "问题 A" in text and "问题 B" in text
    assert "不该出现" not in text


def test_render_overview_counts_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    wiki = tmp_path / "wiki" / "concepts"
    wiki.mkdir(parents=True)
    (wiki / "git.md").write_text(
        "---\ntitle: Git\ntype: concept\ntags: [git]\nupdated: 2026-12-01\n---\n\n多工作区。\n",
        encoding="utf-8",
    )

    text = kb.render_overview(tmp_path / "wiki")

    assert "页面：1" in text
    assert "概念 1" in text
    assert "#git" in text


# ---------------------------------------------------------------- 元数据原子写（IDEA-0025）


def _tmp_files(root):
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def _seed_wiki(tmp_path):
    wiki = tmp_path / "wiki"
    concept = wiki / "concepts" / "git.md"
    concept.parent.mkdir(parents=True)
    concept.write_text(
        "---\ntitle: Git\ntype: concept\ntags: [git]\nupdated: 2026-12-01\n---\n\n多工作区。\n",
        encoding="utf-8",
    )
    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    (todo / "2026-12-01.md").write_text(
        "## 未解决 / 待确认\n\n- 问题 A\n", encoding="utf-8"
    )
    return wiki, todo


def test_write_meta_success_content_and_order(tmp_path):
    wiki, todo = _seed_wiki(tmp_path)

    written = kb.write_meta(wiki, todo)

    assert written == [wiki / "overview.md", wiki / "QUESTIONS.md", wiki / "TODO.md"]
    assert _read(written[0]) == kb.render_overview(wiki)
    assert _read(written[1]) == kb.render_questions(todo)
    assert _read(written[2]) == kb.render_todo_overview(todo, wiki)
    assert "页面：1" in _read(written[0])
    assert "问题 A" in _read(written[1])
    assert "open_count:" in _read(written[2])
    assert not _tmp_files(tmp_path)


def test_write_meta_second_replace_failure_rolls_back_existing(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    wiki, todo = _seed_wiki(tmp_path)
    overview = wiki / "overview.md"
    questions = wiki / "QUESTIONS.md"
    todo_page = wiki / "TODO.md"
    overview.write_text("旧 overview\n", encoding="utf-8")
    questions.write_text("旧 QUESTIONS\n", encoding="utf-8")
    todo_page.write_text("旧 TODO\n", encoding="utf-8")
    original_replace = vault_mod.os.replace
    calls = {"count": 0}

    def flaky_replace(source, destination):
        calls["count"] += 1
        if destination == questions:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        kb.write_meta(wiki, todo)

    assert str(questions) in str(caught.value)
    assert _read(overview) == "旧 overview\n"
    assert _read(questions) == "旧 QUESTIONS\n"
    assert _read(todo_page) == "旧 TODO\n"
    assert not _tmp_files(tmp_path)


def test_write_meta_third_replace_failure_rolls_back_existing(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    wiki, todo = _seed_wiki(tmp_path)
    overview = wiki / "overview.md"
    questions = wiki / "QUESTIONS.md"
    todo_page = wiki / "TODO.md"
    overview.write_text("旧 overview\n", encoding="utf-8")
    questions.write_text("旧 QUESTIONS\n", encoding="utf-8")
    todo_page.write_text("旧 TODO\n", encoding="utf-8")
    original_replace = vault_mod.os.replace

    def flaky_replace(source, destination):
        if destination == todo_page:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        kb.write_meta(wiki, todo)

    assert str(todo_page) in str(caught.value)
    assert _read(overview) == "旧 overview\n"
    assert _read(questions) == "旧 QUESTIONS\n"
    assert _read(todo_page) == "旧 TODO\n"
    assert not _tmp_files(tmp_path)


def test_write_meta_second_replace_failure_deletes_new_files(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    wiki, todo = _seed_wiki(tmp_path)
    questions = wiki / "QUESTIONS.md"
    original_replace = vault_mod.os.replace

    def flaky_replace(source, destination):
        if destination == questions:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    with pytest.raises(OSError, match="模拟替换失败"):
        kb.write_meta(wiki, todo)

    assert not (wiki / "overview.md").exists()
    assert not questions.exists()
    assert not (wiki / "TODO.md").exists()
    assert not _tmp_files(tmp_path)


def test_write_meta_render_failure_does_not_touch_disk(tmp_path, monkeypatch):
    wiki, todo = _seed_wiki(tmp_path)
    overview = wiki / "overview.md"
    overview.write_text("旧 overview\n", encoding="utf-8")

    def fail_questions(todo_path):
        raise RuntimeError("模拟渲染失败")

    monkeypatch.setattr(kb, "render_questions", fail_questions)

    with pytest.raises(RuntimeError, match="模拟渲染失败"):
        kb.write_meta(wiki, todo)

    assert _read(overview) == "旧 overview\n"
    assert not (wiki / "QUESTIONS.md").exists()
    assert not (wiki / "TODO.md").exists()
    assert not _tmp_files(tmp_path)


def test_write_meta_todo_render_failure_does_not_touch_disk(tmp_path, monkeypatch):
    wiki, todo = _seed_wiki(tmp_path)
    overview = wiki / "overview.md"
    overview.write_text("旧 overview\n", encoding="utf-8")
    questions = wiki / "QUESTIONS.md"
    questions.write_text("旧 QUESTIONS\n", encoding="utf-8")
    todo_page = wiki / "TODO.md"
    todo_page.write_text("旧 TODO\n", encoding="utf-8")

    def fail_todo(todo_path, wiki_path, *, today=None):
        raise RuntimeError("模拟 TODO 渲染失败")

    monkeypatch.setattr(kb, "render_todo_overview", fail_todo)

    with pytest.raises(RuntimeError, match="模拟 TODO 渲染失败"):
        kb.write_meta(wiki, todo)

    assert _read(overview) == "旧 overview\n"
    assert _read(questions) == "旧 QUESTIONS\n"
    assert _read(todo_page) == "旧 TODO\n"
    assert not _tmp_files(tmp_path)


def test_write_generated_order_and_failure_path(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    wiki, _ = _seed_wiki(tmp_path)
    old_overview = wiki / "overview.md"
    old_overview.write_text("旧 overview\n", encoding="utf-8")
    old_map = wiki / "map.md"
    old_map.write_text("旧 map\n", encoding="utf-8")

    written = kb.write_generated(tmp_path)

    assert written == [
        wiki / "index.md",
        wiki / "overview.md",
        wiki / "QUESTIONS.md",
        wiki / "TODO.md",
        wiki / "map.md",
    ]
    assert "共 1 页" in _read(wiki / "index.md")
    assert "flowchart LR" in _read(wiki / "map.md")
    todo_page = wiki / "TODO.md"
    assert todo_page.is_file()
    old_todo = todo_page.read_text(encoding="utf-8")

    old_overview.write_text("旧 overview\n", encoding="utf-8")
    old_map.write_text("旧 map\n", encoding="utf-8")
    old_todo_bytes = todo_page.read_bytes()
    original_replace = vault_mod.os.replace

    def flaky_replace(source, destination):
        if destination == old_overview:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        kb.write_generated(tmp_path)

    assert str(old_overview) in str(caught.value)
    assert _read(old_overview) == "旧 overview\n"
    assert _read(old_map) == "旧 map\n"
    assert todo_page.read_bytes() == old_todo_bytes
    assert not _tmp_files(tmp_path)
    assert old_todo  # 初次生成非空


# ---------------------------------------------------------------- 跨天未完成待办（IDEA-0022）

TODAY = __import__("datetime").date(2026, 12, 25)


def _seed_todo_window(base):
    todo = base / "raw" / "todo"
    todo.mkdir(parents=True, exist_ok=True)
    (todo / "2026-12-25.md").write_text(
        "\n".join(
            [
                "## 今日完成",
                "",
                "- [ ] 今日完成里的不收集",
                "",
                "## 待办",
                "",
                "- [ ] 未完成｜来源：刚合入｜优先级：高",
                "- [x] 已完成",
                "- [X] 大写完成",
                "- [-] 横线标记",
                "  - [ ] 缩进不算",
                "* [ ] 星号不算",
                "- [ ]紧贴不算",
                "- [ ] 无字段",
                "- [ ] 半角字段｜来源:codex｜优先级: 低",
                "- [ ] 多字段｜来源：a｜优先级：高｜来源：b｜优先级：低",
                "- [ ] 空值字段｜优先级：｜来源：",
                "- [ ] （暂无）",
                "- [ ] 无",
                "- [ ] ｜来源：空文本",
                "- [ ]\t制表符缩进",
                "```text",
                "## 今日完成",
                "- [ ] 围栏里不算",
                "```",
                "- [ ] 围栏后仍收集",
                "~~~",
                "- [ ] 波浪围栏里不算",
                "~~~",
                "",
                "## 未解决 / 待确认",
                "",
                "- [ ] 其他小节不算",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (todo / "2026-12-24.md").write_text(
        "## 待办\n\n- [ ] 昨天第二条\n- [ ] 昨天第一条\n", encoding="utf-8"
    )
    (todo / "2026-12-12.md").write_text(
        "## 待办\n\n- [ ] 边界日\n", encoding="utf-8"
    )
    (todo / "2026-12-11.md").write_text("## 待办\n\n- [ ] 太早\n", encoding="utf-8")
    (todo / "2026-12-26.md").write_text("## 待办\n\n- [ ] 未来\n", encoding="utf-8")
    (todo / "bad.md").write_text("## 待办\n\n- [ ] 文件名不对\n", encoding="utf-8")
    (todo / "_summary.md").write_text("## 待办\n\n- [ ] 下划线\n", encoding="utf-8")
    (todo / "notes.md").write_text("## 待办\n\n- [ ] 说明\n", encoding="utf-8")
    (todo / "2026-02-30.md").write_text("## 待办\n\n- [ ] 非法日期\n", encoding="utf-8")
    (todo / ".2026-12-20.md").write_text("## 待办\n\n- [ ] 隐藏\n", encoding="utf-8")
    (todo / "2026-12-20.md").mkdir()
    (todo / "2026-12-21.md").write_bytes(b"\xff\xfe\x00bad utf8")
    target = todo / "2026-12-24.md"
    (todo / "2026-12-19.md").symlink_to(target)
    return todo


def test_scan_open_todos_window_rules_fields_and_order(tmp_path):
    todo = _seed_todo_window(tmp_path)
    before = {
        path.name: path.read_bytes()
        for path in todo.iterdir()
        if path.is_file() and not path.is_symlink()
    }

    items = kb.scan_open_todos(todo, today=TODAY)

    assert [(item.day, item.text) for item in items] == [
        ("2026-12-25", "未完成"),
        ("2026-12-25", "无字段"),
        ("2026-12-25", "半角字段"),
        ("2026-12-25", "多字段"),
        ("2026-12-25", "空值字段"),
        ("2026-12-25", "制表符缩进"),
        ("2026-12-25", "围栏后仍收集"),
        ("2026-12-24", "昨天第二条"),
        ("2026-12-24", "昨天第一条"),
        ("2026-12-12", "边界日"),
    ]
    first = items[0]
    assert first.priority == "高" and first.source == "刚合入"
    assert first.file == todo / "2026-12-25.md"
    assert items[1].priority == "" and items[1].source == ""
    assert items[2].priority == "低" and items[2].source == "codex"
    assert items[3].priority == "高" and items[3].source == "a"
    assert items[4].priority == "" and items[4].source == ""
    # 不跨天去重：同一事项在不同日期各保留
    assert items[0].text == "未完成"
    # 夹具原文件字节在扫描前后不变
    after = {
        path.name: path.read_bytes()
        for path in todo.iterdir()
        if path.is_file() and not path.is_symlink()
    }
    assert after == before


def test_render_todo_overview_content_links_and_determinism(tmp_path):
    todo = _seed_todo_window(tmp_path)
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    before = {
        path.name: path.read_bytes()
        for path in todo.iterdir()
        if path.is_file() and not path.is_symlink()
    }

    text = kb.render_todo_overview(todo, wiki, today=TODAY)
    again = kb.render_todo_overview(todo, wiki, today=TODAY)

    assert text == again
    assert "\r" not in text and text.endswith("\n") and not text.endswith("\n\n")
    assert str(tmp_path) not in text
    assert "title: 跨天未完成待办\n" in text
    assert "type: wiki-todo\n" in text
    assert "updated: 2026-12-25\n" in text
    assert "window_days: 14\n" in text
    assert "open_count: 10\n" in text
    assert "2026-12-12 ~ 2026-12-25" in text
    assert "# 跨天未完成待办" in text
    assert text.index("## 2026-12-25") < text.index("## 2026-12-24")
    assert text.index("## 2026-12-24") < text.index("## 2026-12-12")
    assert "- [ ] 未完成｜优先级：高｜来源：刚合入｜[原待办](../raw/todo/2026-12-25.md)" in text
    assert "- [ ] 无字段｜[原待办](../raw/todo/2026-12-25.md)" in text
    assert "- [ ] 半角字段｜优先级：低｜来源：codex｜[原待办](../raw/todo/2026-12-25.md)" in text
    assert "围栏里不算" not in text and "其他小节不算" not in text
    assert "已完成" not in text
    after = {
        path.name: path.read_bytes()
        for path in todo.iterdir()
        if path.is_file() and not path.is_symlink()
    }
    assert after == before


def test_render_todo_overview_legacy_links_and_empty_state(tmp_path):
    legacy = tmp_path / "legacy"
    todo = legacy / "DailySiftTODO"
    todo.mkdir(parents=True)
    file = todo / "2026-12-25.md"
    file.write_text("## 待办\n\n- [ ] 老布局待办\n", encoding="utf-8")
    wiki = legacy / "SiftWiki"
    wiki.mkdir()
    text = kb.render_todo_overview(todo, wiki, today=TODAY)
    assert "open_count: 1\n" in text
    assert "- [ ] 老布局待办｜[原待办](../DailySiftTODO/2026-12-25.md)" in text

    file.write_text("## 待办\n\n- [x] 已勾选\n", encoding="utf-8")
    empty = kb.render_todo_overview(todo, wiki, today=TODAY)
    assert "open_count: 0\n" in empty
    assert "window_days: 14\n" in empty
    assert "没有未完成的待办" in empty
    assert "## 2026-" not in empty

    missing = kb.render_todo_overview(tmp_path / "missing", wiki, today=TODAY)
    assert missing == kb.render_todo_overview(tmp_path / "missing", wiki, today=TODAY)
    assert "open_count: 0\n" in missing
    assert "没有未完成的待办" in missing


def test_render_todo_overview_reflects_checked_changes(tmp_path):
    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    file = todo / "2026-12-25.md"
    file.write_text(
        "## 待办\n\n- [ ] 事项 A\n- [ ] 事项 B\n", encoding="utf-8"
    )
    wiki = tmp_path / "wiki"
    first = kb.render_todo_overview(todo, wiki, today=TODAY)
    assert "open_count: 2\n" in first and "事项 A" in first and "事项 B" in first

    file.write_text("## 待办\n\n- [x] 事项 A\n- [ ] 事项 B\n", encoding="utf-8")
    second = kb.render_todo_overview(todo, wiki, today=TODAY)
    assert "open_count: 1\n" in second
    assert "事项 A" not in second and "事项 B" in second


def test_write_todo_overview_writes_atomically_and_keeps_old_on_failure(
    tmp_path, monkeypatch
):
    from chatsift import vault as vault_mod

    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    (todo / "2026-12-25.md").write_text("## 待办\n\n- [ ] 事项\n", encoding="utf-8")
    wiki = tmp_path / "wiki"
    target = wiki / "TODO.md"

    written = kb.write_todo_overview(wiki, todo, today=TODAY)
    assert written == target
    assert target.read_text(encoding="utf-8") == kb.render_todo_overview(
        todo, wiki, today=TODAY
    )
    assert not _tmp_files(tmp_path)

    old = target.read_bytes()
    original_replace = vault_mod.os.replace

    def flaky(source, destination):
        if destination == target:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky)
    with pytest.raises(OSError, match="模拟替换失败"):
        kb.write_todo_overview(wiki, todo, today=TODAY)
    assert target.read_bytes() == old
    assert not _tmp_files(tmp_path)
