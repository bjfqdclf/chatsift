"""vault 写入测试：把当日总结写入 Daily/。"""

from datetime import date

import pytest

from chatsift.vault import write_daily_summary


def test_write_daily_summary(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setattr(vault, "vault_path", lambda: tmp_path)

    markdown = "---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日问题清单\n- 问题一\n"
    path = write_daily_summary(date(2026, 11, 30), "claude", markdown)

    assert path == tmp_path / "Daily" / "2026-11-30" / "claude.md"
    assert path.read_text(encoding="utf-8") == markdown.rstrip() + "\n"


def test_write_daily_summary_overwrites(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setattr(vault, "vault_path", lambda: tmp_path)

    first = write_daily_summary(date(2026, 11, 30), "claude", "# 第一次\n")
    second = write_daily_summary(date(2026, 11, 30), "claude", "# 第二次\n")

    assert first == second
    assert second.read_text(encoding="utf-8") == "# 第二次\n"


def test_note_path_groups_by_day(tmp_path):
    import chatsift.vault as vault

    assert vault.note_path(date(2026, 11, 30), "codex", root=tmp_path) == (
        tmp_path / "Daily" / "2026-11-30" / "codex.md"
    )


def test_note_day_and_source_read_both_layouts():
    from pathlib import Path

    import chatsift.vault as vault

    nested = Path("/v/Daily/2026-11-30/claude.md")
    legacy = Path("/v/Daily/2026-11-30-claude.md")

    assert vault.note_day(nested) == date(2026, 11, 30)
    assert vault.note_day(legacy) == date(2026, 11, 30)
    assert vault.note_source(nested) == "claude"
    assert vault.note_source(legacy) == "claude"


def test_note_day_returns_none_for_unknown(tmp_path):
    import chatsift.vault as vault

    assert vault.note_day(tmp_path / "Daily" / "随手记.md") is None


def test_iter_notes_orders_newest_first_and_skips_junk(tmp_path):
    import chatsift.vault as vault

    day1 = tmp_path / "Daily" / "2026-11-29"
    day2 = tmp_path / "Daily" / "2026-11-30"
    day1.mkdir(parents=True)
    day2.mkdir(parents=True)
    (day1 / "claude.md").write_text("x", encoding="utf-8")
    (day2 / "codex.md").write_text("x", encoding="utf-8")
    (day2 / "claude.md").write_text("x", encoding="utf-8")
    (tmp_path / "Daily" / "随手记.md").write_text("x", encoding="utf-8")

    notes = vault.iter_notes(tmp_path)
    assert [vault.note_label(p) for p in notes] == [
        "2026-11-30 · codex",
        "2026-11-30 · claude",
        "2026-11-29 · claude",
        "随手记",
    ]
    assert len(vault.iter_notes(tmp_path, limit=2)) == 2


def test_migrate_moves_flat_notes_into_day_folders(tmp_path):
    import chatsift.vault as vault

    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("c", encoding="utf-8")
    (daily / "2026-11-30-codex.md").write_text("x", encoding="utf-8")
    (daily / "随手记.md").write_text("n", encoding="utf-8")

    moves = vault.migrate_flat_notes(tmp_path)

    assert all(move.done for move in moves)
    assert len(moves) == 2
    assert (daily / "2026-11-30" / "claude.md").read_text(encoding="utf-8") == "c"
    assert (daily / "2026-11-30" / "codex.md").read_text(encoding="utf-8") == "x"
    assert (daily / "随手记.md").is_file()
    assert not (daily / "2026-11-30-claude.md").exists()


def test_migrate_keeps_old_file_when_target_exists(tmp_path):
    import chatsift.vault as vault

    daily = tmp_path / "Daily"
    day = daily / "2026-11-30"
    day.mkdir(parents=True)
    (day / "claude.md").write_text("新的", encoding="utf-8")
    (daily / "2026-11-30-claude.md").write_text("旧的", encoding="utf-8")

    moves = vault.migrate_flat_notes(tmp_path)

    assert len(moves) == 1
    assert moves[0].done is False
    assert "已存在" in moves[0].reason
    assert (daily / "2026-11-30-claude.md").read_text(encoding="utf-8") == "旧的"
    assert (day / "claude.md").read_text(encoding="utf-8") == "新的"


def test_migrate_dry_run_changes_nothing(tmp_path):
    import chatsift.vault as vault

    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("c", encoding="utf-8")

    moves = vault.migrate_flat_notes(tmp_path, dry_run=True)

    assert [move.done for move in moves] == [True]
    assert (daily / "2026-11-30-claude.md").is_file()
    assert not (daily / "2026-11-30").exists()


def test_migrate_is_noop_when_already_nested(tmp_path):
    import chatsift.vault as vault

    day = tmp_path / "Daily" / "2026-11-30"
    day.mkdir(parents=True)
    (day / "claude.md").write_text("c", encoding="utf-8")

    assert vault.migrate_flat_notes(tmp_path) == []


def test_paths_follow_sift_home(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    kb = tmp_path / "chatsift-knowledge"

    assert vault.vault_path() == kb
    assert vault.layout().is_knowledge
    assert vault.day_dir(date(2026, 12, 5)) == kb / "raw" / "sessions" / "2026-12-05"
    assert vault.wiki_summary_path(date(2026, 12, 5)) == kb / "wiki" / "sources" / "2026-12-05.md"
    assert vault.todo_summary_path(date(2026, 12, 5)) == kb / "raw" / "todo" / "2026-12-05.md"
    assert vault.compiled_dir() == kb / "wiki"
    assert vault.raw_dir() == kb / "raw"
    assert vault.outputs_dir() == kb / "outputs"


def test_compiled_dir_honours_wiki_override(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    monkeypatch.setenv("SIFT_WIKI_DIR", str(tmp_path / "别处"))

    assert vault.compiled_dir() == tmp_path / "别处"
    assert vault.wiki_root() == tmp_path / "别处"
    # 显式传 root 时以 root 为准（测试 / 批处理）
    assert vault.compiled_dir(root=tmp_path) == tmp_path / "wiki"


def test_iter_notes_reads_raw_sessions_in_knowledge_layout(tmp_path, monkeypatch):
    import chatsift.vault as vault

    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    folder = tmp_path / "chatsift-knowledge" / "raw" / "sessions" / "2026-12-01"
    folder.mkdir(parents=True)
    (folder / "claude.md").write_text("x", encoding="utf-8")

    notes = vault.iter_notes()

    assert [path.name for path in notes] == ["claude.md"]


def test_backup_digest_copies_existing_and_keeps_latest_20(tmp_path):
    import chatsift.vault as vault

    target = vault.wiki_summary_path(date(2026, 11, 30), root=tmp_path)
    missing = vault.todo_summary_path(date(2026, 11, 30), root=tmp_path)
    assert vault.backup_digest([target, missing], root=tmp_path, stamp="2026-01-01") is None
    assert not (tmp_path / ".backups").exists()

    target.parent.mkdir(parents=True)
    target.write_text("v1\n", encoding="utf-8")
    first = vault.backup_digest([target, missing], root=tmp_path, stamp="2026-01-01")
    assert first == tmp_path / ".backups" / "digest" / "2026-01-01"
    assert (first / "DailySiftWiki" / "2026-11-30.md").read_text(encoding="utf-8") == "v1\n"
    assert not (first / "DailySiftTODO").exists()

    for day in range(2, 24):
        target.write_text(f"v{day}\n", encoding="utf-8")
        vault.backup_digest([target], root=tmp_path, stamp=f"2026-01-{day:02d}")

    dirs = sorted((tmp_path / ".backups" / "digest").iterdir())
    assert len(dirs) == 20
    assert dirs[0].name == "2026-01-04"
    assert dirs[-1].name == "2026-01-23"


def test_write_digest_rolls_back_when_second_replace_fails(tmp_path, monkeypatch):
    import chatsift.vault as vault

    first = vault.write_digest(date(2026, 11, 30), "W1\n", "T1\n", root=tmp_path)
    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky(src, dst):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(src, dst)

    monkeypatch.setattr(vault.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败"):
        vault.write_digest(date(2026, 11, 30), "W2\n", "T2\n", root=tmp_path)

    assert first[0].read_text(encoding="utf-8") == "W1\n"
    assert first[1].read_text(encoding="utf-8") == "T1\n"
    assert not [path for path in tmp_path.rglob("*") if path.name.startswith(".")]


def test_write_digest_removes_new_files_when_second_replace_fails(tmp_path, monkeypatch):
    import chatsift.vault as vault

    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky(src, dst):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(src, dst)

    monkeypatch.setattr(vault.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败"):
        vault.write_digest(date(2026, 11, 30), "W\n", "T\n", root=tmp_path)

    assert not (tmp_path / "DailySiftWiki" / "2026-11-30.md").exists()
    assert not (tmp_path / "DailySiftTODO" / "2026-11-30.md").exists()
    assert not [path for path in tmp_path.rglob("*") if path.name.startswith(".")]
