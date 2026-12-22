"""wiki_link 测试：关系打分、标记块幂等、备份与卸载。"""

import os
import stat
from datetime import datetime, timedelta

import pytest

from chatsift import vault, wiki_link
from chatsift.wiki_index import Page, WikiIndex
from chatsift.wiki_link import (
    BLOCK_END,
    BLOCK_START,
    RELATED_HEADING,
    Relation,
    apply_relations,
    build_relations,
    refresh,
)

PAGE_TMPL = """\
---
title: {title}
type: {kind}
tags: [{tags}]
sources:
  - {source}
updated: 2026-12-01
---

## 一句话

{body}
"""


def _page(title, kind, tags, source, body="正文。"):
    return PAGE_TMPL.format(title=title, kind=kind, tags=tags, source=source, body=body)


def _build(tmp_path):
    root = tmp_path / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "skills").mkdir(parents=True)
    (root / "concepts" / "a-page.md").write_text(
        _page("A 页", "concept", "git, workflow", "DailySiftWiki/2026-12-01.md"), encoding="utf-8"
    )
    (root / "skills" / "b-page.md").write_text(
        _page("B 页", "skill", "git", "DailySiftWiki/2026-12-01.md"), encoding="utf-8"
    )
    (root / "concepts" / "c-page.md").write_text(
        _page("C 页", "concept", "ios", "DailySiftWiki/2026-12-02.md"), encoding="utf-8"
    )
    (root / "skills" / "d-page.md").write_text(
        _page("D 页", "skill", "misc", "DailySiftWiki/2026-12-03.md", "见 [[a-page]]。"),
        encoding="utf-8",
    )
    (root / "concepts" / "e-page.md").write_text(
        _page("E 页", "concept", "alpha", "DailySiftWiki/2026-12-04.md"), encoding="utf-8"
    )
    (root / "concepts" / "f-page.md").write_text(
        _page("F 页", "concept", "beta", "DailySiftWiki/2026-12-04.md"), encoding="utf-8"
    )
    (root / "index.md").write_text("---\ntitle: 索引\n---\n", encoding="utf-8")
    return root


def _page_obj(relative, title="X"):
    return Page(
        relative=relative,
        title=title,
        kind="concept",
        tags=(),
        updated="2026-12-01",
        sources=(),
        text="",
        body="",
        links=(),
    )


def test_build_relations_scores_tags_links_and_ignores_source_only(tmp_path):
    relations = build_relations(WikiIndex(_build(tmp_path)))

    a_targets = {rel.page.relative for rel in relations["concepts/a-page.md"]}
    assert "skills/b-page.md" in a_targets
    assert "skills/d-page.md" in a_targets  # 反向双链
    assert "concepts/c-page.md" not in a_targets

    b_rel = {rel.page.relative: rel for rel in relations["skills/b-page.md"]}
    assert b_rel["concepts/a-page.md"].score >= 5
    assert any("共享标签" in reason for reason in b_rel["concepts/a-page.md"].reasons)

    # 只有同一天、没有共享标签的 e / f 不应互相关联
    assert "concepts/f-page.md" not in {rel.page.relative for rel in relations.get("concepts/e-page.md", [])}


def test_explicit_link_ranks_first(tmp_path):
    relations = build_relations(WikiIndex(_build(tmp_path)))
    d_targets = relations["skills/d-page.md"]
    assert d_targets[0].page.relative == "concepts/a-page.md"
    assert d_targets[0].score == 6
    assert "互链" in d_targets[0].reasons


def test_apply_relations_appends_marker_block_and_is_idempotent():
    text = _page("A 页", "concept", "git", "DailySiftWiki/2026-12-01.md")
    relation = Relation(page=_page_obj("skills/b-page.md", "B 页"), score=5, reasons=("共享标签：git",))

    new_text, status = apply_relations(text, [relation])
    assert status == "updated"
    assert RELATED_HEADING in new_text
    assert BLOCK_START in new_text and BLOCK_END in new_text
    assert "[[skills/b-page|B 页]] — 共享标签：git" in new_text

    again, status = apply_relations(new_text, [relation])
    assert status == "unchanged"
    assert again == new_text


def test_apply_relations_replaces_stale_block():
    text = _page("A 页", "concept", "git", "DailySiftWiki/2026-12-01.md")
    old = Relation(page=_page_obj("concepts/old.md", "旧页"), score=9, reasons=("互链",))
    new = Relation(page=_page_obj("concepts/new.md", "新页"), score=8, reasons=("互链",))

    with_old, _ = apply_relations(text, [old])
    with_new, status = apply_relations(with_old, [new])

    assert status == "updated"
    assert "旧页" not in with_new
    assert "新页" in with_new
    assert with_new.count(RELATED_HEADING) == 1
    assert with_new.count(BLOCK_START) == 1


def test_apply_relations_removes_block_and_heading_when_empty():
    text = _page("A 页", "concept", "git", "DailySiftWiki/2026-12-01.md")
    relation = Relation(page=_page_obj("skills/b-page.md", "B 页"), score=5, reasons=("互链",))
    with_block, _ = apply_relations(text, [relation])

    cleaned, status = apply_relations(with_block, [])

    assert status == "updated"
    assert RELATED_HEADING not in cleaned
    assert BLOCK_START not in cleaned
    assert cleaned == text.rstrip() + "\n"


def test_apply_relations_never_touches_manual_section():
    manual = (
        _page("A 页", "concept", "git", "DailySiftWiki/2026-12-01.md")
        + "\n## 相关页面\n\n- 手工写的，不要动\n"
    )
    relation = Relation(page=_page_obj("skills/b-page.md", "B 页"), score=5, reasons=("互链",))

    new_text, status = apply_relations(manual, [relation])

    assert status == "manual"
    assert new_text == manual


def test_refresh_writes_backs_up_and_is_idempotent(tmp_path):
    root = _build(tmp_path)

    first = refresh(root)
    assert first.changed
    assert any(changed.startswith("concepts/") for changed in first.changed)
    a_text = (root / "concepts" / "a-page.md").read_text(encoding="utf-8")
    assert BLOCK_START in a_text and "[[skills/b-page|B 页]]" in a_text
    backups = list((root / ".backups").rglob("a-page.md"))
    assert backups

    second = refresh(root)
    assert second.changed == []
    assert second.unchanged >= 1


def test_refresh_dry_run_does_not_write(tmp_path):
    root = _build(tmp_path)
    before = (root / "concepts" / "a-page.md").read_text(encoding="utf-8")

    result = refresh(root, dry_run=True)

    assert result.changed
    assert (root / "concepts" / "a-page.md").read_text(encoding="utf-8") == before
    assert not (root / ".backups").exists()


def test_refresh_remove_strips_managed_blocks(tmp_path):
    root = _build(tmp_path)
    refresh(root)

    result = refresh(root, remove=True)

    assert result.changed
    for path in root.rglob("*.md"):
        if ".backups" in path.parts:
            continue
        assert BLOCK_START not in path.read_text(encoding="utf-8")


def test_refresh_preserves_manual_sections(tmp_path):
    root = _build(tmp_path)
    manual_path = root / "concepts" / "e-page.md"
    manual_path.write_text(
        manual_path.read_text(encoding="utf-8") + "\n## 相关页面\n\n- 手工内容\n",
        encoding="utf-8",
    )

    result = refresh(root)

    assert "concepts/e-page.md" in result.skipped
    assert "手工内容" in manual_path.read_text(encoding="utf-8")


def test_generated_links_are_visible_to_index(tmp_path):
    root = _build(tmp_path)
    refresh(root)

    links = WikiIndex(root).links("a-page")
    assert links is not None
    assert {page.relative for page in links.out} >= {"skills/b-page.md"}


def _after_relations(monkeypatch, action):
    original = wiki_link.build_relations

    def wrapped(index=None, **kwargs):
        relations = original(index, **kwargs)
        action(relations)
        return relations

    monkeypatch.setattr(wiki_link, "build_relations", wrapped)


def _backup_copies(root, filename):
    folder = root / ".backups"
    if not folder.is_dir():
        return []
    return [path for path in folder.rglob(filename) if path.is_file()]


def _temp_files(root):
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_refresh_reapplies_block_on_latest_concurrent_body_edit(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"
    original = target.read_text(encoding="utf-8")
    appended = "用户并发追加的正文。\n"
    expected_backup = original + "\n" + appended

    def append_body(relations):
        with target.open("a", encoding="utf-8") as handle:
            handle.write("\n" + appended)

    _after_relations(monkeypatch, append_body)
    result = refresh(root)

    text = target.read_text(encoding="utf-8")
    assert appended in text
    assert "[[skills/b-page|B 页]]" in text
    assert text.rstrip().endswith(BLOCK_END)
    assert text.index(appended) < text.index(RELATED_HEADING)
    assert "concepts/a-page.md" in result.changed
    assert result.conflicts == []
    copies = _backup_copies(root, "a-page.md")
    assert [path.read_text(encoding="utf-8") for path in copies] == [expected_backup]


def test_refresh_skips_page_that_gains_manual_section(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"
    manual = target.read_text(encoding="utf-8") + "\n## 相关页面\n\n- 手工写的\n"

    def add_manual(relations):
        target.write_text(manual, encoding="utf-8")

    _after_relations(monkeypatch, add_manual)
    result = refresh(root)

    assert target.read_text(encoding="utf-8") == manual
    assert "concepts/a-page.md" in result.skipped
    assert "concepts/a-page.md" not in result.changed
    assert "skills/b-page.md" in result.changed
    assert result.conflicts == []
    assert _backup_copies(root, "a-page.md") == []


def test_refresh_records_deleted_page_and_continues(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"

    _after_relations(monkeypatch, lambda relations: target.unlink())
    result = refresh(root)

    assert not target.exists()
    assert "concepts/a-page.md（已删除）" in result.conflicts
    assert "concepts/a-page.md" not in result.changed
    assert "skills/b-page.md" in result.changed
    assert _backup_copies(root, "a-page.md") == []
    assert _temp_files(root) == []


def test_refresh_records_unreadable_page_and_continues(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"

    def replace_with_directory(relations):
        target.unlink()
        target.mkdir()

    _after_relations(monkeypatch, replace_with_directory)
    result = refresh(root)

    assert target.is_dir()
    assert "concepts/a-page.md（读取失败）" in result.conflicts
    assert "concepts/a-page.md" not in result.changed
    assert "skills/b-page.md" in result.changed
    assert _backup_copies(root, "a-page.md") == []
    assert _temp_files(root) == []


def test_refresh_marks_unchanged_when_page_already_has_same_block(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"
    dry = refresh(root, dry_run=True)
    state = {}

    def add_expected_block(relations):
        expected, _ = apply_relations(
            target.read_text(encoding="utf-8"),
            relations["concepts/a-page.md"],
        )
        state["expected"] = expected
        target.write_text(expected, encoding="utf-8")

    _after_relations(monkeypatch, add_expected_block)
    result = refresh(root)

    assert target.read_text(encoding="utf-8") == state["expected"]
    assert "concepts/a-page.md" not in result.changed
    assert result.unchanged == dry.unchanged + 1
    assert result.conflicts == []
    assert _backup_copies(root, "a-page.md") == []


def test_refresh_marks_unchanged_when_page_already_stripped_for_remove(
    tmp_path, monkeypatch
):
    root = _build(tmp_path)
    refresh(root)
    target = root / "concepts" / "a-page.md"
    stripped, status = apply_relations(
        target.read_text(encoding="utf-8"), [], remove=True
    )
    assert status == "updated"
    (root / ".backups").rename(tmp_path / "old-backups")
    log_path = root / "log.md"
    before_log = log_path.read_text(encoding="utf-8")
    dry = refresh(root, dry_run=True, remove=True)

    def strip_block(relations):
        target.write_text(stripped, encoding="utf-8")

    _after_relations(monkeypatch, strip_block)
    result = refresh(root, remove=True)

    assert target.read_text(encoding="utf-8") == stripped
    assert "concepts/a-page.md" not in result.changed
    assert result.unchanged == dry.unchanged + 1
    assert result.conflicts == []
    assert _backup_copies(root, "a-page.md") == []
    new_lines = log_path.read_text(encoding="utf-8")[len(before_log):].strip().splitlines()
    assert new_lines
    assert f"移除 {len(result.changed)} 页" in new_lines[-1]


def test_refresh_all_conflicts_creates_no_backup_or_log(tmp_path, monkeypatch):
    root = _build(tmp_path)

    def delete_all_pages(relations):
        for folder in ("concepts", "skills"):
            for path in (root / folder).glob("*.md"):
                path.unlink()

    _after_relations(monkeypatch, delete_all_pages)
    result = refresh(root)

    assert result.changed == []
    assert result.conflicts
    assert all(conflict.endswith("（已删除）") for conflict in result.conflicts)
    assert not (root / ".backups").exists()
    assert not (root / "log.md").exists()


def test_refresh_all_skips_creates_no_backup_or_log(tmp_path, monkeypatch):
    root = _build(tmp_path)
    manual = "\n## 相关页面\n\n- 手工写的\n"

    def add_manual_to_all(relations):
        for folder in ("concepts", "skills"):
            for path in (root / folder).glob("*.md"):
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(manual)

    _after_relations(monkeypatch, add_manual_to_all)
    result = refresh(root)

    assert result.changed == []
    assert result.skipped
    assert not (root / ".backups").exists()
    assert not (root / "log.md").exists()


def test_refresh_keeps_latest_20_backups(tmp_path, monkeypatch):
    root = _build(tmp_path)
    tick = iter(range(1, 1000))

    class FakeDatetime:
        @classmethod
        def now(cls):
            return datetime(2026, 12, 1) + timedelta(seconds=next(tick))

    monkeypatch.setattr(wiki_link, "datetime", FakeDatetime)
    for index in range(22):
        refresh(root, remove=index % 2 == 1)

    stamps = sorted(
        path for path in (root / ".backups").iterdir() if path.is_dir()
    )
    assert len(stamps) == 20


def test_refresh_atomic_write_failure_keeps_old_content_and_cleans_temp(
    tmp_path, monkeypatch
):
    root = _build(tmp_path)
    pages = {
        path: path.read_text(encoding="utf-8")
        for path in root.rglob("*.md")
    }
    original_replace = vault.os.replace
    calls = {"count": 0}

    def flaky_replace(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault.os, "replace", flaky_replace)
    with pytest.raises(OSError, match="模拟替换失败") as caught:
        refresh(root)

    assert "skills/b-page.md" in str(caught.value)
    assert {path: path.read_text(encoding="utf-8") for path in pages} == pages
    assert _temp_files(root) == []
    assert not (root / "log.md").exists()


def test_refresh_atomic_staging_write_failure_cleans_temp(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"
    before = target.read_text(encoding="utf-8")
    real_fdopen = os.fdopen

    class FailingHandle:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.handle.close()
            return False

        def write(self, text):
            raise OSError("模拟写入失败")

    def failing_fdopen(fd, *args, **kwargs):
        return FailingHandle(real_fdopen(fd, *args, **kwargs))

    monkeypatch.setattr(vault.os, "fdopen", failing_fdopen)
    with pytest.raises(OSError, match="模拟写入失败"):
        refresh(root)

    assert target.read_text(encoding="utf-8") == before
    assert _temp_files(root) == []
    assert not (root / "log.md").exists()


def test_refresh_atomic_write_preserves_mode(tmp_path):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"
    target.chmod(0o640)

    refresh(root)

    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert _temp_files(root) == []


def test_refresh_dry_run_skips_conflict_recheck(tmp_path, monkeypatch):
    root = _build(tmp_path)
    target = root / "concepts" / "a-page.md"

    _after_relations(monkeypatch, lambda relations: target.unlink())
    result = refresh(root, dry_run=True)

    assert "concepts/a-page.md" in result.changed
    assert result.conflicts == []
    assert not target.exists()
    assert not (root / ".backups").exists()
