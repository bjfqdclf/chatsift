"""sift digest：多来源合并成 DailySiftWiki / DailySiftTODO。"""

import json

import pytest

from chatsift import digest
from chatsift.digest import DigestError

DAY = "2026-11-30"

NOTE = """---
date: 2026-11-30
source: {source}
schema: 2
---

## 今日完成

- 完成：{done}｜产出：提交 abc｜验证：编译通过

## 问题与答案

- 问：worktree 是什么
  答：多工作区｜依据：对话｜标签：#git

## 学到的知识点

- 概念：worktree｜解释：一个仓库多个工作目录｜例：git worktree add

## 待办

- [ ] 验证真机｜来源：刚合入｜优先级：高
"""

OUTPUT = """# SIFT-WIKI

## 问题与答案

- 问：worktree 是什么
  答：多工作区｜依据：对话｜标签：#git

## 学到的知识点

- 概念：worktree｜解释：一个仓库多个工作目录｜例：git worktree add

## 技能与套路

无

## 代码 / 命令 / 配置

无

## 结论与决策

无

# SIFT-TODO

## 今日完成

- 完成：合并 feature｜产出：提交 abc｜验证：编译通过

## 待办

- [ ] 验证真机｜来源：刚合入｜优先级：高

## 未解决 / 待确认

无
"""


def _write_note(root, source, done):
    folder = root / "Daily" / DAY
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{source}.md"
    path.write_text(NOTE.format(source=source, done=done), encoding="utf-8")
    return path


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    return tmp_path


def test_split_output_splits_two_sections():
    wiki, todo = digest.split_output(OUTPUT)
    assert wiki.startswith("## 问题与答案")
    assert todo.startswith("## 今日完成")


def test_split_output_rejects_missing_marker():
    with pytest.raises(DigestError, match="SIFT-WIKI"):
        digest.split_output("## 今日完成\n- 完成：x\n")


def test_split_output_rejects_todo_before_wiki():
    text = "# SIFT-TODO\n## 待办\n无\n# SIFT-WIKI\n## 今日完成\n无\n"
    with pytest.raises(DigestError, match="前面"):
        digest.split_output(text)


def test_build_input_uses_mixed_feed(vault):
    claude = _write_note(vault, "claude", "做了 A")
    codex = _write_note(vault, "codex", "做了 B")
    from chatsift.parse import parse_summary

    payloads = [
        ("claude", claude.read_text(encoding="utf-8"), parse_summary(claude.read_text(encoding="utf-8"))),
        ("codex", codex.read_text(encoding="utf-8"), parse_summary(codex.read_text(encoding="utf-8"))),
    ]
    text = digest.build_input(payloads)

    # done 保留原文
    assert "【今日完成（原文）】" in text
    assert "- 完成：做了 A" in text
    # 其余板块用结构化渲染，不再带原始二级标题
    assert "【知识点】" in text
    assert "- 概念：worktree" in text
    assert "## 学到的知识点" not in text


def test_digest_writes_two_folders(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")
    _write_note(vault, "codex", "做了 B")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)

    result = digest.digest(__import__("datetime").date(2026, 11, 30))

    assert not result.skipped
    assert result.wiki_path == vault / "DailySiftWiki" / f"{DAY}.md"
    assert result.todo_path == vault / "DailySiftTODO" / f"{DAY}.md"

    wiki = result.wiki_path.read_text(encoding="utf-8")
    todo = result.todo_path.read_text(encoding="utf-8")
    assert "kind: daily-wiki" in wiki
    assert "kind: daily-todo" in todo
    assert "sources:\n  - claude\n  - codex" in wiki
    assert "input_hash: sha256:" in wiki
    assert "## 待办" not in wiki
    assert "## 今日完成" not in wiki
    assert "## 今日完成" in todo


def test_digest_skips_when_input_unchanged(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    from datetime import date

    first = digest.digest(date(2026, 11, 30))
    assert not first.skipped

    second = digest.digest(date(2026, 11, 30))
    assert second.skipped
    assert len(calls) == 1


def test_digest_force_reruns(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    from datetime import date

    digest.digest(date(2026, 11, 30))
    digest.digest(date(2026, 11, 30), force=True)
    assert len(calls) == 2


def test_digest_dry_run_does_not_call_model(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应调用模型")

    monkeypatch.setattr(digest.api, "chat", boom)

    from datetime import date

    result = digest.digest(date(2026, 11, 30), dry_run=True)
    assert result.prompt and "# 当日整体总结" in result.prompt
    assert not (vault / "DailySiftWiki").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()


def test_digest_without_notes_raises(vault):
    from datetime import date

    with pytest.raises(DigestError, match="没有可汇总"):
        digest.digest(date(2026, 11, 30))


def test_digest_wraps_api_error(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")

    from chatsift import api

    def boom(*args, **kwargs):
        raise api.ApiError("连不上")

    monkeypatch.setattr(digest.api, "chat", boom)

    from datetime import date

    with pytest.raises(DigestError, match="调用大模型失败"):
        digest.digest(date(2026, 11, 30))


def test_digest_ignores_underscore_files(vault):
    """_summary.md 之类的程序产物不应被当成来源。"""
    _write_note(vault, "claude", "做了 A")
    (vault / "Daily" / DAY / "_summary.md").write_text("旧产物", encoding="utf-8")

    notes = digest.source_notes(__import__("datetime").date(2026, 11, 30))
    assert [path.name for path in notes] == ["claude.md"]


def test_digest_json_result_shape(vault, monkeypatch):
    """cli --json 依赖这些字段，别悄悄改名。"""
    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)

    from datetime import date

    result = digest.digest(date(2026, 11, 30))
    payload = json.loads(
        json.dumps(
            {
                "date": result.date.isoformat(),
                "sources": result.sources,
                "wiki": str(result.wiki_path),
                "todo": str(result.todo_path),
                "skipped": result.skipped,
                "input_chars": result.input_chars,
                "output_chars": result.output_chars,
            }
        )
    )
    assert payload["date"] == DAY
    assert payload["sources"] == ["claude"]
    assert payload["skipped"] is False


def test_digest_reports_stages(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")
    _write_note(vault, "codex", "做了 B")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    seen: list[str] = []

    from datetime import date

    digest.digest(date(2026, 11, 30), on_stage=seen.append)

    assert any("读笔记：2 份" in message for message in seen)
    assert any("合并 2 个来源" in message for message in seen)
    assert any("写盘" in message for message in seen)


def test_digest_reports_skip_stage(vault, monkeypatch):
    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    seen: list[str] = []

    from datetime import date

    digest.digest(date(2026, 11, 30))
    digest.digest(date(2026, 11, 30), on_stage=seen.append)

    assert seen == ["读笔记：1 份（claude）"]


def test_digest_dry_run_reports_stage(vault):
    _write_note(vault, "claude", "做了 A")
    seen: list[str] = []

    from datetime import date

    digest.digest(date(2026, 11, 30), dry_run=True, on_stage=seen.append)

    assert "只渲染提示词，不调模型" in seen


def test_digest_abort_skips_write(vault, monkeypatch):
    """界面上按 Ctrl-C 后，模型晚到的回复不该再写盘。"""
    from datetime import date
    from threading import Event

    _write_note(vault, "claude", "做了 A")
    abort = Event()

    def fake_chat(*args, **kwargs):
        abort.set()
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(DigestError, match="已中断"):
        digest.digest(date(2026, 11, 30), abort=abort)

    assert not (vault / "DailySiftWiki").exists()
    assert not (vault / "DailySiftTODO").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()


def _hash_line(markdown: str) -> str:
    return next(line for line in markdown.splitlines() if line.startswith("input_hash: "))


def test_digest_conflict_on_modified_source_note(vault, monkeypatch):
    """模型等待期间来源笔记被改：暂停写入并列出路径，不产生目标或备份。"""
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    stages: list[str] = []

    def fake_chat(*args, **kwargs):
        note.write_text(note.read_text(encoding="utf-8") + "\n补充一行\n", encoding="utf-8")
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="已修改") as caught:
        digest.digest(date(2026, 11, 30), on_stage=stages.append)

    message = str(caught.value)
    assert "Daily/2026-11-30/claude.md（已修改）" in message
    assert "未写盘" in message and "重跑" in message
    assert not (vault / "DailySiftWiki").exists()
    assert not (vault / "DailySiftTODO").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()
    assert not (vault / ".backups").exists()
    assert not any("写盘" in stage for stage in stages)


def test_digest_conflict_on_added_source_note(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")

    def fake_chat(*args, **kwargs):
        _write_note(vault, "codex", "做了 B")
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="新增") as caught:
        digest.digest(date(2026, 11, 30))

    assert "Daily/2026-11-30/codex.md（新增）" in str(caught.value)
    assert not (vault / "DailySiftWiki").exists()
    assert not (vault / "DailySiftTODO").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()


def test_digest_conflict_on_deleted_source_note(vault, monkeypatch):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")

    def fake_chat(*args, **kwargs):
        note.unlink()
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="已删除") as caught:
        digest.digest(date(2026, 11, 30))

    assert "Daily/2026-11-30/claude.md（已删除）" in str(caught.value)
    assert not (vault / "DailySiftWiki").exists()
    assert not (vault / "DailySiftTODO").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()


def test_digest_conflict_on_modified_target_summary(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    wiki_path = first.wiki_path
    manual = wiki_path.read_text(encoding="utf-8") + "\n手改一行\n"
    wiki_path.write_text(manual, encoding="utf-8")

    def fake_chat(*args, **kwargs):
        wiki_path.write_text(
            wiki_path.read_text(encoding="utf-8") + "\n等待时再改一行\n", encoding="utf-8"
        )
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="已修改") as caught:
        digest.digest(date(2026, 11, 30), force=True)

    assert "DailySiftWiki/2026-11-30.md（已修改）" in str(caught.value)
    assert wiki_path.read_text(encoding="utf-8") == manual + "\n等待时再改一行\n"
    assert _hash_line(wiki_path.read_text(encoding="utf-8")) == _hash_line(manual)
    assert not (vault / ".backups").exists()


def test_digest_conflict_on_deleted_target_summary(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    todo_before = first.todo_path.read_text(encoding="utf-8")

    def fake_chat(*args, **kwargs):
        first.wiki_path.unlink()
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="已删除") as caught:
        digest.digest(date(2026, 11, 30), force=True)

    assert "DailySiftWiki/2026-11-30.md（已删除）" in str(caught.value)
    assert not first.wiki_path.exists()
    assert first.todo_path.read_text(encoding="utf-8") == todo_before
    assert not (vault / ".backups").exists()


def test_digest_conflict_on_same_name_new_target(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    wiki_path = vault / "DailySiftWiki" / f"{DAY}.md"
    manual = "---\ntitle: 手写汇总\n---\n\n手工内容。\n"

    def fake_chat(*args, **kwargs):
        wiki_path.parent.mkdir(parents=True, exist_ok=True)
        wiki_path.write_text(manual, encoding="utf-8")
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    with pytest.raises(digest.DigestConflictError, match="同名新建") as caught:
        digest.digest(date(2026, 11, 30))

    assert "DailySiftWiki/2026-11-30.md（同名新建）" in str(caught.value)
    assert wiki_path.read_text(encoding="utf-8") == manual
    assert not (vault / "DailySiftTODO").exists()
    assert not (vault / "SiftWiki" / "TODO.md").exists()
    assert not (vault / ".backups").exists()


def test_digest_conflict_on_unreadable_target(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    blocked = vault / "DailySiftWiki" / f"{DAY}.md"
    blocked.mkdir(parents=True)
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)

    with pytest.raises(digest.DigestConflictError, match="读取失败") as caught:
        digest.digest(date(2026, 11, 30))

    assert "DailySiftWiki/2026-11-30.md（读取失败）" in str(caught.value)
    assert blocked.is_dir()
    assert not (vault / "DailySiftTODO").exists()


def test_digest_backs_up_old_summaries_and_writes_new_hash(vault, monkeypatch):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    old_wiki = first.wiki_path.read_text(encoding="utf-8")
    old_todo = first.todo_path.read_text(encoding="utf-8")
    old_hash = _hash_line(old_wiki)

    note.write_text(
        NOTE.format(source="claude", done="做了 A 并补充分支"), encoding="utf-8"
    )
    second = digest.digest(date(2026, 11, 30))

    assert not second.skipped
    new_wiki = second.wiki_path.read_text(encoding="utf-8")
    assert _hash_line(new_wiki) != old_hash
    backup_dirs = sorted((vault / ".backups" / "digest").iterdir())
    assert len(backup_dirs) == 1
    backup = backup_dirs[0]
    assert (backup / "DailySiftWiki" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_wiki
    assert (backup / "DailySiftTODO" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_todo


def test_digest_manual_target_edit_skips_until_forced(vault, monkeypatch):
    """仅手改目标汇总且输入未变时跳过并保留修改；--force 先备份再覆盖。"""
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    wiki_path = first.wiki_path
    wiki_path.write_text(
        wiki_path.read_text(encoding="utf-8") + "\n手改一行\n", encoding="utf-8"
    )
    manual = wiki_path.read_text(encoding="utf-8")
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    skipped = digest.digest(date(2026, 11, 30))
    assert skipped.skipped is True
    assert calls == []
    assert wiki_path.read_text(encoding="utf-8") == manual

    forced = digest.digest(date(2026, 11, 30), force=True)
    assert not forced.skipped
    assert calls == [1]
    backups = sorted((vault / ".backups" / "digest").iterdir())
    assert len(backups) == 1
    backed = backups[0] / "DailySiftWiki" / f"{DAY}.md"
    assert backed.read_text(encoding="utf-8") == manual
    assert "手改一行" not in wiki_path.read_text(encoding="utf-8")


def test_digest_backup_failure_keeps_previous_summaries(vault, monkeypatch):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    old_wiki = first.wiki_path.read_text(encoding="utf-8")
    old_todo = first.todo_path.read_text(encoding="utf-8")
    note.write_text(NOTE.format(source="claude", done="做了 B"), encoding="utf-8")

    def boom(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(digest, "backup_digest", boom)

    with pytest.raises(DigestError, match="备份旧汇总失败"):
        digest.digest(date(2026, 11, 30))

    assert first.wiki_path.read_text(encoding="utf-8") == old_wiki
    assert first.todo_path.read_text(encoding="utf-8") == old_todo


def test_digest_knowledge_layout_backup_paths(tmp_path, monkeypatch):
    from datetime import date

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    folder = tmp_path / "raw" / "sessions" / DAY
    folder.mkdir(parents=True)
    note = folder / "claude.md"
    note.write_text(NOTE.format(source="claude", done="做了 A"), encoding="utf-8")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)

    first = digest.digest(date(2026, 11, 30))

    assert first.wiki_path == tmp_path / "wiki" / "sources" / f"{DAY}.md"
    assert first.todo_path == tmp_path / "raw" / "todo" / f"{DAY}.md"
    old_wiki = first.wiki_path.read_text(encoding="utf-8")
    old_todo = first.todo_path.read_text(encoding="utf-8")

    note.write_text(NOTE.format(source="claude", done="做了 B"), encoding="utf-8")
    digest.digest(date(2026, 11, 30))

    backups = sorted((tmp_path / ".backups" / "digest").iterdir())
    assert len(backups) == 1
    assert (backups[0] / "wiki" / "sources" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_wiki
    assert (backups[0] / "raw" / "todo" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_todo


def _write_project_note(root, source, done, projects_block=""):
    folder = root / "Daily" / DAY
    folder.mkdir(parents=True, exist_ok=True)
    text = NOTE.format(source=source, done=done)
    if projects_block:
        text = text.replace("schema: 2\n", f"schema: 2\n{projects_block}\n", 1)
    path = folder / f"{source}.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_digest_merges_projects_in_source_order_and_stable_on_force(vault, monkeypatch):
    from datetime import date

    _write_project_note(vault, "claude", "做了 A", "projects:\n  - chatsift\n  - 无")
    _write_project_note(
        vault, "codex", "做了 B", "projects:\n  - CollectBox\n  - CHATSIFT"
    )
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    first = digest.digest(date(2026, 11, 30))
    assert not first.skipped
    assert first.projects == ["chatsift", "CollectBox"]
    wiki_text = first.wiki_path.read_text(encoding="utf-8")
    todo_text = first.todo_path.read_text(encoding="utf-8")
    expected_block = "projects:\n  - chatsift\n  - CollectBox\ninput_hash:"
    assert expected_block in wiki_text
    assert expected_block in todo_text
    from chatsift.parse import parse_frontmatter

    for path in (first.wiki_path, first.todo_path):
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert meta["projects"] == ["chatsift", "CollectBox"]
    assert calls == [1]

    # 无变化重跑：零模型调用、零写盘、跳过
    wiki_bytes = first.wiki_path.read_bytes()
    todo_bytes = first.todo_path.read_bytes()
    second = digest.digest(date(2026, 11, 30))
    assert second.skipped is True
    assert second.projects == ["chatsift", "CollectBox"]
    assert second.projects_updated is False
    assert calls == [1]
    assert first.wiki_path.read_bytes() == wiki_bytes
    assert first.todo_path.read_bytes() == todo_bytes

    # --force 重新完整汇总，项目顺序与字段一致
    forced = digest.digest(date(2026, 11, 30), force=True)
    assert not forced.skipped
    assert forced.projects == ["chatsift", "CollectBox"]
    assert calls == [1, 1]
    for path in (forced.wiki_path, forced.todo_path):
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert meta["projects"] == ["chatsift", "CollectBox"]


def test_digest_all_empty_projects_writes_empty_list(vault, monkeypatch):
    from datetime import date

    from chatsift.parse import parse_frontmatter

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)

    result = digest.digest(date(2026, 11, 30))
    assert result.projects == []
    for path in (result.wiki_path, result.todo_path):
        text = path.read_text(encoding="utf-8")
        assert "projects: []\n" in text
        meta, _ = parse_frontmatter(text)
        assert meta["projects"] == []


def test_digest_refreshes_projects_locally_with_backup_and_zero_model_calls(
    vault, monkeypatch
):
    from datetime import date


    note = _write_note(vault, "claude", "做了 A")
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)
    first = digest.digest(date(2026, 11, 30))
    assert calls == [1]
    old_wiki = first.wiki_path.read_text(encoding="utf-8")
    old_todo = first.todo_path.read_text(encoding="utf-8")
    assert "projects: []" in old_wiki and "projects: []" in old_todo
    backup_root = vault / ".backups" / "digest"

    # 只改来源笔记的项目元数据：模型输入不变，input_hash 不变
    note.write_text(
        note.read_text(encoding="utf-8").replace(
            "schema: 2\n", "schema: 2\nprojects:\n  - chatsift\n  - CollectBox\n", 1
        ),
        encoding="utf-8",
    )

    # dry-run 不写盘、不调模型、不备份
    dry = digest.digest(date(2026, 11, 30), dry_run=True)
    assert dry.prompt and not dry.skipped and dry.projects_updated is False
    assert dry.projects == ["chatsift", "CollectBox"]
    assert calls == [1]
    assert first.wiki_path.read_text(encoding="utf-8") == old_wiki
    assert first.todo_path.read_text(encoding="utf-8") == old_todo
    assert not backup_root.exists()

    updated = digest.digest(date(2026, 11, 30))
    assert not updated.skipped
    assert updated.projects_updated is True
    assert updated.projects == ["chatsift", "CollectBox"]
    assert calls == [1]

    block = "projects:\n  - chatsift\n  - CollectBox"
    new_wiki = first.wiki_path.read_text(encoding="utf-8")
    new_todo = first.todo_path.read_text(encoding="utf-8")
    assert new_wiki.replace(block, "projects: []") == old_wiki
    assert new_todo.replace(block, "projects: []") == old_todo

    backups = sorted(backup_root.iterdir())
    assert len(backups) == 1
    backed_wiki = backups[0] / "DailySiftWiki" / f"{DAY}.md"
    backed_todo = backups[0] / "DailySiftTODO" / f"{DAY}.md"
    assert backed_wiki.read_text(encoding="utf-8") == old_wiki
    assert backed_todo.read_text(encoding="utf-8") == old_todo

    # 再次运行：项目一致则跳过且零调用
    again = digest.digest(date(2026, 11, 30))
    assert again.skipped is True and again.projects_updated is False
    assert calls == [1]


def test_digest_backfills_missing_projects_and_calls_model_on_hash_change(
    vault, monkeypatch
):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)
    first = digest.digest(date(2026, 11, 30))
    assert calls == [1]

    # 模拟旧汇总：手工删掉 frontmatter 的 projects 行
    for path in (first.wiki_path, first.todo_path):
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text(
            "\n".join(line for line in lines if line.strip() != "projects: []") + "\n",
            encoding="utf-8",
        )
    note.write_text(
        note.read_text(encoding="utf-8").replace(
            "schema: 2\n", "schema: 2\nprojects:\n  - chatsift\n", 1
        ),
        encoding="utf-8",
    )
    backfilled = digest.digest(date(2026, 11, 30))
    assert not backfilled.skipped
    assert backfilled.projects_updated is True
    assert calls == [1]
    for path in (first.wiki_path, first.todo_path):
        text = path.read_text(encoding="utf-8")
        assert "projects:\n  - chatsift\ninput_hash:" in text

    # input_hash 变化才走完整模型流程
    note.write_text(
        note.read_text(encoding="utf-8").replace("做了 A", "做了 B"),
        encoding="utf-8",
    )
    full = digest.digest(date(2026, 11, 30))
    assert not full.skipped
    assert full.projects_updated is False
    assert calls == [1, 1]


def _today_todo(vault, text="## 待办\n\n- [ ] 汇总期间的待办｜来源：刚合入｜优先级：高\n"):
    from datetime import date

    folder = vault / "DailySiftTODO"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{date.today().isoformat()}.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_digest_refreshes_todo_page_and_skip_keeps_it_untouched(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    _write_note(vault, "codex", "做了 B")
    todo_source = _today_todo(vault)
    old_source = todo_source.read_bytes()
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)

    digest.digest(date(2026, 11, 30))
    page = vault / "SiftWiki" / "TODO.md"
    text = page.read_text(encoding="utf-8")
    assert "open_count: 1\n" in text
    assert "汇总期间的待办" in text
    assert "优先级：高" in text and "来源：刚合入" in text
    assert f"../DailySiftTODO/{date.today().isoformat()}.md" in text
    assert calls == [1]
    old_bytes = page.read_bytes()
    old_mtime = page.stat().st_mtime_ns

    skipped = digest.digest(date(2026, 11, 30))
    assert skipped.skipped is True
    assert page.read_bytes() == old_bytes
    assert page.stat().st_mtime_ns == old_mtime
    assert calls == [1]

    forced = digest.digest(date(2026, 11, 30), force=True)
    assert forced.skipped is False
    assert page.is_file() and calls == [1, 1]
    # 原待办文件不被回写
    assert todo_source.read_bytes() == old_source


def test_digest_projects_refresh_also_refreshes_todo_without_model_call(
    vault, monkeypatch
):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    calls: list[int] = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return OUTPUT

    monkeypatch.setattr(digest.api, "chat", fake_chat)
    digest.digest(date(2026, 11, 30))
    page = vault / "SiftWiki" / "TODO.md"
    assert "open_count: 0\n" in page.read_text(encoding="utf-8")

    _today_todo(vault)
    note.write_text(
        note.read_text(encoding="utf-8").replace(
            "schema: 2\n", "schema: 2\nprojects:\n  - chatsift\n", 1
        ),
        encoding="utf-8",
    )
    updated = digest.digest(date(2026, 11, 30))

    assert updated.projects_updated is True
    assert calls == [1]
    assert "open_count: 1\n" in page.read_text(encoding="utf-8")
    assert "汇总期间的待办" in page.read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ["full", "projects"])
def test_digest_todo_refresh_failure_keeps_two_summaries(vault, monkeypatch, mode):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    old_todo_page = None
    if mode == "projects":
        digest.digest(date(2026, 11, 30))
        old_todo_page = (vault / "SiftWiki" / "TODO.md").read_bytes()
        note.write_text(
            note.read_text(encoding="utf-8").replace(
                "schema: 2\n", "schema: 2\nprojects:\n  - chatsift\n", 1
            ),
            encoding="utf-8",
        )

    from chatsift import kb

    def fail_write(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(kb, "write_todo_overview", fail_write)

    with pytest.raises(DigestError, match="刷新待办总览失败：磁盘满"):
        digest.digest(date(2026, 11, 30))

    wiki_path = vault / "DailySiftWiki" / f"{DAY}.md"
    todo_path = vault / "DailySiftTODO" / f"{DAY}.md"
    assert wiki_path.is_file() and todo_path.is_file()
    assert "kind: daily-wiki" in wiki_path.read_text(encoding="utf-8")
    assert "kind: daily-todo" in todo_path.read_text(encoding="utf-8")
    page = vault / "SiftWiki" / "TODO.md"
    if mode == "projects":
        assert "projects:\n  - chatsift\ninput_hash:" in wiki_path.read_text(encoding="utf-8")
        assert page.read_bytes() == old_todo_page
    else:
        assert not page.exists()


def test_digest_without_notes_does_not_create_todo_page(vault):
    from datetime import date

    with pytest.raises(DigestError, match="没有可汇总"):
        digest.digest(date(2026, 11, 30))
    assert not (vault / "SiftWiki" / "TODO.md").exists()


# ---------------------------------------------------------------- 凭据扫描与打码

DIGEST_SECRET = "sk-proj-DigestSentinelValue1234567890"


def _secret_output() -> str:
    return OUTPUT.replace(
        "- 问：worktree 是什么",
        f"- 问：worktree 是什么 {DIGEST_SECRET}",
    ).replace(
        "- 完成：合并 feature",
        f"- 完成：合并 feature {DIGEST_SECRET}",
    )


def _secret_line(text: str) -> int:
    for number, line in enumerate(text.splitlines(), 1):
        if DIGEST_SECRET in line:
            return number
    raise AssertionError("secret line missing")


def test_digest_warn_keeps_written_bytes_and_reports_both_files(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: _secret_output())

    result = digest.digest(date(2026, 11, 30))

    wiki_text = result.wiki_path.read_text(encoding="utf-8")
    todo_text = result.todo_path.read_text(encoding="utf-8")
    assert DIGEST_SECRET in wiki_text
    assert DIGEST_SECRET in todo_text
    findings = result.secret_report.findings
    assert len(findings) == 2
    assert {finding.target for finding in findings} == {
        str(result.wiki_path),
        str(result.todo_path),
    }
    assert all(finding.kind == "openai_key" for finding in findings)
    assert {finding.line for finding in findings} == {
        _secret_line(wiki_text),
        _secret_line(todo_text),
    }
    assert DIGEST_SECRET not in repr(result.secret_report)


def test_digest_redact_masks_both_files_and_backup_keeps_old_bytes(vault, monkeypatch):
    from datetime import date

    from chatsift import secrets_guard

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    first = digest.digest(date(2026, 11, 30))
    old_wiki = first.wiki_path.read_text(encoding="utf-8")
    old_todo = first.todo_path.read_text(encoding="utf-8")

    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: _secret_output())
    result = digest.digest(date(2026, 11, 30), force=True, secret_mode="redact")

    wiki_text = result.wiki_path.read_text(encoding="utf-8")
    todo_text = result.todo_path.read_text(encoding="utf-8")
    assert DIGEST_SECRET not in wiki_text
    assert DIGEST_SECRET not in todo_text
    assert "[REDACTED:openai_key]" in wiki_text
    assert "[REDACTED:openai_key]" in todo_text
    assert result.secret_report.redacted == 2
    assert secrets_guard.scan(wiki_text).findings == ()
    assert secrets_guard.scan(todo_text).findings == ()

    backups = sorted((vault / ".backups" / "digest").iterdir())
    assert len(backups) == 1
    assert (backups[0] / "DailySiftWiki" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_wiki
    assert (backups[0] / "DailySiftTODO" / f"{DAY}.md").read_text(
        encoding="utf-8"
    ) == old_todo


def test_digest_allow_skips_scan(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: _secret_output())

    result = digest.digest(date(2026, 11, 30), secret_mode="allow")

    assert DIGEST_SECRET in result.wiki_path.read_text(encoding="utf-8")
    assert DIGEST_SECRET in result.todo_path.read_text(encoding="utf-8")
    assert result.secret_report.findings == ()


def test_digest_default_result_secret_report_empty_and_legacy_constructor():
    from datetime import date

    from chatsift import digest as digest_mod

    result = digest_mod.DigestResult(date=date(2026, 11, 30))
    assert result.secret_report.findings == ()


def test_digest_dry_run_does_not_scan(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应扫描")

    monkeypatch.setattr(digest.secrets_guard, "apply_secret_mode", boom)
    dry = digest.digest(date(2026, 11, 30), dry_run=True)
    assert dry.prompt
    assert dry.secret_report.findings == ()


def test_digest_skipped_branch_does_not_scan(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    digest.digest(date(2026, 11, 30))

    def boom(*args, **kwargs):
        raise AssertionError("skipped 不应扫描")

    monkeypatch.setattr(digest.secrets_guard, "apply_secret_mode", boom)
    second = digest.digest(date(2026, 11, 30))
    assert second.skipped is True
    assert second.secret_report.findings == ()


def test_digest_projects_only_refresh_does_not_scan(vault, monkeypatch):
    from datetime import date

    note = _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: OUTPUT)
    digest.digest(date(2026, 11, 30))

    def boom(*args, **kwargs):
        raise AssertionError("projects-only 不应扫描")

    note.write_text(
        note.read_text(encoding="utf-8").replace(
            "schema: 2\n", "schema: 2\nprojects:\n  - chatsift\n", 1
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(digest.secrets_guard, "apply_secret_mode", boom)
    refreshed = digest.digest(date(2026, 11, 30))
    assert refreshed.projects_updated is True
    assert refreshed.secret_report.findings == ()


def test_digest_scan_error_does_not_block_write(vault, monkeypatch):
    from datetime import date

    _write_note(vault, "claude", "做了 A")
    monkeypatch.setattr(digest.api, "chat", lambda *a, **k: _secret_output())

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(digest.secrets_guard, "scan", boom)
    result = digest.digest(date(2026, 11, 30))

    assert DIGEST_SECRET in result.wiki_path.read_text(encoding="utf-8")
    assert result.secret_report.findings == ()


def test_digest_rejects_unknown_secret_mode(vault):
    from datetime import date

    with pytest.raises(ValueError):
        digest.digest(date(2026, 11, 30), secret_mode="strict")
