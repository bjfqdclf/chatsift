"""vault 写入测试：把当日总结写入 Daily/。"""

import stat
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
    backups = list(tmp_path.glob(".backups/daily/*/Daily/2026-11-30/claude.md"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "# 第一次\n"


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


def test_write_text_atomic_new_file_mode_and_existing_mode_preserved(tmp_path):
    import chatsift.vault as vault

    target = tmp_path / "wiki" / "concepts" / "new.md"
    written = vault.write_text_atomic(target, "第一版\n")

    assert written == target
    assert target.read_text(encoding="utf-8") == "第一版\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o644

    target.chmod(0o600)
    vault.write_text_atomic(target, "第二版\n")

    assert target.read_text(encoding="utf-8") == "第二版\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_write_texts_atomic_rolls_back_existing_on_second_replace_failure(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("旧一\n", encoding="utf-8")
    first.chmod(0o640)
    second.write_text("旧二\n", encoding="utf-8")
    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        vault.write_texts_atomic({first: "新一\n", second: "新二\n"})

    assert str(second) in str(caught.value)
    assert isinstance(caught.value.__cause__, OSError)
    assert "模拟替换失败" in str(caught.value.__cause__)
    assert first.read_text(encoding="utf-8") == "旧一\n"
    assert second.read_text(encoding="utf-8") == "旧二\n"
    assert stat.S_IMODE(first.stat().st_mode) == 0o640
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_write_texts_atomic_removes_new_files_on_second_replace_failure(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    first = tmp_path / "nested" / "a.md"
    second = tmp_path / "nested" / "b.md"
    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败"):
        vault.write_texts_atomic({first: "A\n", second: "B\n"})

    assert not first.exists()
    assert not second.exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_write_texts_atomic_cleans_staged_files_when_later_staging_fails(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("旧\n", encoding="utf-8")
    original_staging = vault._write_staging
    calls = {"count": 0}

    def failing_staging(path, text):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟临时文件写入失败")
        return original_staging(path, text)

    monkeypatch.setattr(vault, "_write_staging", failing_staging)

    with pytest.raises(OSError, match="模拟临时文件写入失败") as caught:
        vault.write_texts_atomic({first: "新\n", second: "新二\n"})

    assert str(second) in str(caught.value)
    assert first.read_text(encoding="utf-8") == "旧\n"
    assert not second.exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_write_texts_atomic_reports_unrecovered_paths_when_rollback_fails(
    tmp_path, monkeypatch
):
    from pathlib import Path

    import chatsift.vault as vault

    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("旧一\n", encoding="utf-8")
    second.write_text("旧二\n", encoding="utf-8")
    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    original_write_bytes = Path.write_bytes

    def failing_write_bytes(self, data):
        if self == first:
            raise OSError("模拟回滚失败")
        return original_write_bytes(self, data)

    monkeypatch.setattr(vault.os, "replace", flaky)
    monkeypatch.setattr(Path, "write_bytes", failing_write_bytes)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        vault.write_texts_atomic({first: "新一\n", second: "新二\n"})

    message = str(caught.value)
    assert "回滚失败" in message
    assert str(first) in message
    assert first.read_text(encoding="utf-8") == "新一\n"
    assert second.read_text(encoding="utf-8") == "旧二\n"


def test_write_compiled_pages_normalizes_and_uses_atomic_write(tmp_path):
    import chatsift.vault as vault

    wiki = tmp_path / "wiki"
    paths = vault.write_compiled_pages(
        {"concepts/a.md": "正文\n\n", "entities/b.md": "无换行"},
        wiki_root=wiki,
    )

    assert paths == [wiki / "concepts" / "a.md", wiki / "entities" / "b.md"]
    assert paths[0].read_text(encoding="utf-8") == "正文\n"
    assert paths[1].read_text(encoding="utf-8") == "无换行\n"
    assert stat.S_IMODE(paths[1].stat().st_mode) == 0o644
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


# ---------------------------------------------------------------- 每日笔记备份与原子写


def test_save_daily_summary_first_write_has_no_backup(tmp_path):
    import chatsift.vault as vault

    result = vault.save_daily_summary(
        date(2026, 11, 30), "claude", "# 第一版\n", root=tmp_path
    )

    assert result.path == tmp_path / "Daily" / "2026-11-30" / "claude.md"
    assert result.path.read_text(encoding="utf-8") == "# 第一版\n"
    assert result.backup is None
    assert not (tmp_path / ".backups").exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_save_daily_summary_backs_up_old_note_before_overwrite(tmp_path):
    import chatsift.vault as vault

    first = vault.save_daily_summary(
        date(2026, 11, 30), "claude", "# 第一版\n", root=tmp_path, stamp="20261222-101500"
    )
    assert first.backup is None

    second = vault.save_daily_summary(
        date(2026, 11, 30), "claude", "# 第二版\n", root=tmp_path, stamp="20261222-101501"
    )

    assert second.path == first.path
    assert second.path.read_text(encoding="utf-8") == "# 第二版\n"
    assert second.backup == (
        tmp_path
        / ".backups"
        / "daily"
        / "20261222-101501"
        / "Daily"
        / "2026-11-30"
        / "claude.md"
    )
    assert second.backup.read_text(encoding="utf-8") == "# 第一版\n"


def test_save_daily_summary_appends_suffix_for_repeated_timestamp(tmp_path):
    import chatsift.vault as vault

    day = date(2026, 11, 30)
    stamp = "20261222-101500"
    vault.save_daily_summary(day, "claude", "# v1\n", root=tmp_path, stamp=stamp)
    second = vault.save_daily_summary(day, "claude", "# v2\n", root=tmp_path, stamp=stamp)
    third = vault.save_daily_summary(day, "claude", "# v3\n", root=tmp_path, stamp=stamp)

    backup_root = tmp_path / ".backups" / "daily"
    assert second.backup == backup_root / stamp / "Daily" / "2026-11-30" / "claude.md"
    assert third.backup == backup_root / f"{stamp}-2" / "Daily" / "2026-11-30" / "claude.md"
    assert second.backup.read_text(encoding="utf-8") == "# v1\n"
    assert third.backup.read_text(encoding="utf-8") == "# v2\n"


def test_save_daily_summary_keeps_latest_20_backups(tmp_path):
    import chatsift.vault as vault

    day = date(2026, 11, 30)
    vault.save_daily_summary(day, "claude", "# v0\n", root=tmp_path)
    for index in range(1, 24):
        vault.save_daily_summary(
            day,
            "claude",
            f"# v{index}\n",
            root=tmp_path,
            stamp=f"20261222-{index:02d}0000",
        )

    folder_root = tmp_path / ".backups" / "daily"
    dirs = sorted(folder_root.iterdir())
    assert len(dirs) == vault.DAILY_BACKUP_KEEP == 20
    assert dirs[0].name == "20261222-040000"
    assert dirs[-1].name == "20261222-230000"
    assert (
        dirs[-1] / "Daily" / "2026-11-30" / "claude.md"
    ).read_text(encoding="utf-8") == "# v22\n"


def test_save_daily_summary_new_layout_backup_uses_raw_sessions_relative_path(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    root = tmp_path / "chatsift-knowledge"
    day = date(2026, 11, 30)
    vault.save_daily_summary(day, "claude", "# v1\n", stamp="20261222-101500")
    result = vault.save_daily_summary(day, "claude", "# v2\n", stamp="20261222-101501")

    assert result.path == root / "raw" / "sessions" / "2026-11-30" / "claude.md"
    assert result.path.read_text(encoding="utf-8") == "# v2\n"
    assert result.backup == (
        root
        / ".backups"
        / "daily"
        / "20261222-101501"
        / "raw"
        / "sessions"
        / "2026-11-30"
        / "claude.md"
    )
    assert result.backup.read_text(encoding="utf-8") == "# v1\n"


def test_save_daily_summary_backup_failure_keeps_original_and_cleans_folder(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    first = vault.save_daily_summary(
        date(2026, 11, 30), "claude", "# 原笔记\n", root=tmp_path, stamp="20261222-101500"
    )
    first.path.chmod(0o640)

    def fail_copy(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault.shutil, "copy2", fail_copy)

    with pytest.raises(OSError, match="备份旧每日笔记失败") as caught:
        vault.save_daily_summary(
            date(2026, 11, 30), "claude", "# 新笔记\n", root=tmp_path, stamp="20261222-101501"
        )

    assert "磁盘满" in str(caught.value)
    assert first.path.read_text(encoding="utf-8") == "# 原笔记\n"
    assert stat.S_IMODE(first.path.stat().st_mode) == 0o640
    assert not (tmp_path / ".backups" / "daily" / "20261222-101501").exists()
    assert not (tmp_path / ".backups").exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_save_daily_summary_replace_failure_keeps_original_and_cleans_tmp(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    first = vault.save_daily_summary(
        date(2026, 11, 30), "claude", "# 原笔记\n", root=tmp_path, stamp="20261222-101500"
    )
    first.path.chmod(0o640)
    before_mtime = first.path.stat().st_mtime_ns

    def fail_replace(src, dst):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(vault.os, "replace", fail_replace)

    with pytest.raises(OSError, match="写入每日笔记失败") as caught:
        vault.save_daily_summary(
            date(2026, 11, 30), "claude", "# 新笔记\n", root=tmp_path, stamp="20261222-101501"
        )

    assert "模拟替换失败" in str(caught.value)
    assert first.path.read_text(encoding="utf-8") == "# 原笔记\n"
    assert stat.S_IMODE(first.path.stat().st_mode) == 0o640
    assert first.path.stat().st_mtime_ns == before_mtime
    backup = (
        tmp_path
        / ".backups"
        / "daily"
        / "20261222-101501"
        / "Daily"
        / "2026-11-30"
        / "claude.md"
    )
    assert backup.read_text(encoding="utf-8") == "# 原笔记\n"
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


# ---------------------------------------------------------------- 编译日志原子追加（IDEA-0025）


def _tmp_files(root):
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_append_compiled_log_creates_with_header(tmp_path):
    import chatsift.vault as vault

    root = tmp_path / "SiftWiki"
    path = vault.append_compiled_log("- 第一行\n", wiki_root=root)

    assert path == root / "log.md"
    assert path.read_text(encoding="utf-8") == "# 编译日志\n\n- 第一行\n"
    assert not _tmp_files(tmp_path)


def test_append_compiled_log_preserves_history_crlf_and_missing_trailing_newline(
    tmp_path,
):
    import chatsift.vault as vault

    root = tmp_path / "SiftWiki"
    root.mkdir()
    log = root / "log.md"
    old = "# 编译日志\r\n\r\n- 旧行  保留空格\r\n特殊 | 历史"
    log.write_bytes(old.encode("utf-8"))
    log.chmod(0o600)

    path = vault.append_compiled_log("- 新行  \n\n", wiki_root=root)

    assert path == log
    assert log.read_bytes() == (old + "- 新行\n").encode("utf-8")
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert not _tmp_files(tmp_path)


def test_append_compiled_log_replace_failure_keeps_old_and_cleans_tmp(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    root = tmp_path / "SiftWiki"
    root.mkdir()
    log = root / "log.md"
    old = b"# \xe7\xbc\x96\xe8\xaf\x91\xe6\x97\xa5\xe5\xbf\x97\n\n\xe6\x97\xa7\xe8\xa1\x8c"
    log.write_bytes(old)

    def fail_replace(source, destination):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(vault.os, "replace", fail_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        vault.append_compiled_log("- 新行", wiki_root=root)

    assert str(log) in str(caught.value)
    assert log.read_bytes() == old
    assert not _tmp_files(tmp_path)

    log.unlink()
    with pytest.raises(OSError, match="模拟替换失败"):
        vault.append_compiled_log("- 新行", wiki_root=root)
    assert not log.exists()
    assert not _tmp_files(tmp_path)


def test_append_compiled_log_read_failure_keeps_old_and_cleans_tmp(
    tmp_path, monkeypatch
):
    import chatsift.vault as vault

    root = tmp_path / "SiftWiki"
    root.mkdir()
    log = root / "log.md"
    log.write_text("# 编译日志\n\n旧行\n", encoding="utf-8")
    old = log.read_bytes()

    def fail_open(self, *args, **kwargs):
        if self == log:
            raise OSError("模拟读取失败")
        return Path.open(self, *args, **kwargs)

    from pathlib import Path

    monkeypatch.setattr(Path, "open", fail_open)

    with pytest.raises(OSError, match="模拟读取失败") as caught:
        vault.append_compiled_log("- 新行", wiki_root=root)

    monkeypatch.undo()
    assert str(log) in str(caught.value)
    assert log.read_bytes() == old
    assert not _tmp_files(tmp_path)
