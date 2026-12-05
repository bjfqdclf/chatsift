"""wiki_link 测试：关系打分、标记块幂等、备份与卸载。"""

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
