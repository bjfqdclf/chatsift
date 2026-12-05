"""wiki_map 测试：结构图、标签归档、孤岛与幂等写入。"""

from chatsift import wiki_map
from chatsift.wiki_index import WikiIndex

PAGE = """\
---
title: {title}
type: {kind}
tags: [{tags}]
sources:
  - {source}
updated: 2026-12-05
---

## 一句话

{body}
"""


def _wiki(tmp_path):
    root = tmp_path / "SiftWiki"
    rows = [
        ("concepts/a.md", "A 页", "concept", "git", "DailySiftWiki/2026-12-01.md", "见 [[b]]。"),
        ("skills/b.md", "B 页", "skill", "git, ios", "DailySiftWiki/2026-12-01.md", "正文。"),
        ("concepts/c.md", "孤岛 C", "concept", "misc", "DailySiftWiki/2026-12-02.md", "正文。"),
    ]
    for relative, title, kind, tags, source, body in rows:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            PAGE.format(title=title, kind=kind, tags=tags, source=source, body=body),
            encoding="utf-8",
        )
    return root


def test_render_map_has_frontmatter_mermaid_and_sections(tmp_path):
    text = wiki_map.render_map(WikiIndex(_wiki(tmp_path)))

    assert text.startswith("---\ntitle: SiftWiki 图谱")
    assert "type: wiki-map" in text
    assert "页面：3（概念 2 / 技能 1）" in text
    assert "```mermaid" in text and "flowchart LR" in text
    assert 'subgraph concept["概念"]' in text
    assert 'subgraph skill["技能"]' in text
    assert '["A 页"]' in text and '["B 页"]' in text
    assert "n0 --- n2" in text
    assert "## 按标签" in text and "**#git**（2）" in text
    assert "## 孤岛页面" in text and "孤岛 C" in text
    assert "sift wiki link" in text
    assert "sift wiki serve" in text


def test_render_map_without_pages(tmp_path):
    root = tmp_path / "SiftWiki"
    root.mkdir()
    text = wiki_map.render_map(WikiIndex(root))

    assert "页面：0" in text
    assert "还没有显式双链" in text  # 没有边时 mermaid 里给注释
    assert "还没有标签" in text
    assert "没有孤岛页面" in text


def test_write_map_is_idempotent_and_supports_output(tmp_path):
    root = _wiki(tmp_path)

    path, text = wiki_map.write_map(root)
    assert path == root / "map.md"
    assert path.read_text(encoding="utf-8") == text
    first_mtime = path.stat().st_mtime_ns

    again, _ = wiki_map.write_map(root)
    assert again.stat().st_mtime_ns == first_mtime

    custom = tmp_path / "out" / "graph.md"
    written, _ = wiki_map.write_map(root, output=custom)
    assert written == custom and custom.is_file()


def test_write_map_dry_run_does_not_touch_disk(tmp_path):
    root = _wiki(tmp_path)

    path, text = wiki_map.write_map(root, dry_run=True)

    assert path == root / "map.md"
    assert "flowchart LR" in text
    assert not path.exists()


def test_write_map_accepts_explicit_index_root(tmp_path):
    root = _wiki(tmp_path)
    path, _ = wiki_map.write_map(root=root)
    assert "页面：3" in path.read_text(encoding="utf-8")
