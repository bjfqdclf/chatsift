"""sift init：建标准知识库、生成说明文件、迁移旧布局。"""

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
    assert "concept 1" in text
    assert "#git" in text
