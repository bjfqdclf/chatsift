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


# ---------------------------------------------------------------- 原子写（IDEA-0025）


def _tmp_files(root):
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_write_map_replace_failure_keeps_old_and_cleans_tmp(tmp_path, monkeypatch):
    import stat

    import pytest

    from chatsift import vault as vault_mod

    root = _wiki(tmp_path)
    target = root / "map.md"
    old = "旧 map 内容\n"
    target.write_text(old, encoding="utf-8")
    target.chmod(0o600)

    def fail_replace(source, destination):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(vault_mod.os, "replace", fail_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        wiki_map.write_map(root)

    assert str(target) in str(caught.value)
    assert target.read_text(encoding="utf-8") == old
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not _tmp_files(tmp_path)


def test_write_map_preserves_mode_on_update_and_cleans_tmp(tmp_path):
    import stat

    root = _wiki(tmp_path)
    custom = tmp_path / "custom" / "graph.md"
    custom.parent.mkdir(parents=True)
    custom.write_text("旧内容\n", encoding="utf-8")
    custom.chmod(0o600)

    written, text = wiki_map.write_map(root, output=custom)

    assert written == custom
    assert custom.read_text(encoding="utf-8") == text
    assert stat.S_IMODE(custom.stat().st_mode) == 0o600
    assert not _tmp_files(tmp_path)


def test_write_map_failure_does_not_create_missing_target_or_dirs(tmp_path, monkeypatch):
    import pytest

    from chatsift import vault as vault_mod

    root = _wiki(tmp_path)
    target = tmp_path / "out" / "nested" / "graph.md"

    def fail_replace(source, destination):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(vault_mod.os, "replace", fail_replace)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        wiki_map.write_map(root, output=target)

    assert str(target) in str(caught.value)
    assert not target.exists()
    assert not [p for p in tmp_path.rglob("*") if p.name.endswith(".tmp")]


def test_write_map_dry_run_custom_output_creates_nothing(tmp_path):
    root = _wiki(tmp_path)
    target = tmp_path / "not-created" / "deep" / "graph.md"

    path, text = wiki_map.write_map(root, output=target, dry_run=True)

    assert path == target
    assert "flowchart LR" in text
    assert not target.exists()
    assert not (tmp_path / "not-created").exists()
