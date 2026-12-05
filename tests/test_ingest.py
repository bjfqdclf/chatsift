"""sift ingest：raw/ Markdown → wiki 页面。"""

import json

import pytest

from chatsift import ingest as wiki_ingest

DOC = """\
---
title: Git worktree
tags: [git]
---

# Git worktree

多工作区，一个仓库多个工作目录。
"""

PAGE = """\
---
title: Git worktree
type: concept
tags: [git]
sources:
  - raw/articles/git.md
updated: 2026-12-05
---

## 一句话

多工作区。
"""

ENTITY_PAGE = """\
---
title: Anthropic
type: entity
tags: [ai]
sources:
  - raw/articles/anthropic.md
updated: 2026-12-05
---

## 是什么

一家人工智能公司。
"""


def _output(pages=None, log="新增 concepts/git-worktree.md"):
    return json.dumps(
        {
            "pages": pages
            if pages is not None
            else [{"path": "concepts/git-worktree.md", "content": PAGE}],
            "log": log,
        },
        ensure_ascii=False,
    )


def _kb(tmp_path):
    (tmp_path / "raw" / "articles").mkdir(parents=True)
    (tmp_path / "raw" / "articles" / "git.md").write_text(DOC, encoding="utf-8")
    return tmp_path


def test_discover_only_reads_ingest_folders(tmp_path):
    for relative in (
        "raw/articles/a.md",
        "raw/clippings/b.md",
        "raw/notes/c.md",
        "raw/personal/d.md",
        "raw/sessions/2026-12-01/claude.md",
        "raw/todo/2026-12-01.md",
        "raw/articles/README.md",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")

    found = wiki_ingest.discover(root=tmp_path / "raw")

    assert sorted(path.name for path in found) == ["a.md", "b.md", "c.md", "d.md"]


def test_ingest_writes_pages_and_records_state(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    result = wiki_ingest.ingest()

    page = tmp_path / "wiki" / "concepts" / "git-worktree.md"
    assert page.is_file()
    assert result.pages == [page]
    assert (tmp_path / "wiki" / "index.md").is_file()
    assert (tmp_path / "wiki" / "map.md").is_file()
    state = json.loads((tmp_path / "wiki" / ".state.json").read_text(encoding="utf-8"))
    assert state["raw:raw/articles/git.md"].startswith("sha256:")


def test_ingest_skips_unchanged_without_calling_model(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())
    wiki_ingest.ingest()

    def boom(*args, **kwargs):
        raise AssertionError("未变化的文档不应再调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)
    result = wiki_ingest.ingest()

    assert len(result.skipped) == 1
    assert result.pages == []


def test_ingest_dry_run_does_not_call_model_or_write(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)
    result = wiki_ingest.ingest(dry_run=True)

    assert result.dry_run is True
    assert result.prompt and "Raw 摄入" in result.prompt
    assert not (tmp_path / "wiki").exists()


def test_ingest_accepts_entity_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    (tmp_path / "raw" / "articles").mkdir(parents=True)
    (tmp_path / "raw" / "articles" / "anthropic.md").write_text(DOC, encoding="utf-8")
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(
            [{"path": "entities/anthropic.md", "content": ENTITY_PAGE}],
            log="新增 entities/anthropic.md",
        ),
    )

    result = wiki_ingest.ingest()

    assert (tmp_path / "wiki" / "entities" / "anthropic.md").is_file()
    assert result.pages[0].parent.name == "entities"


def test_ingest_requires_knowledge_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    (tmp_path / "raw" / "articles").mkdir(parents=True)

    with pytest.raises(wiki_ingest.IngestError, match="sift init"):
        wiki_ingest.ingest()


def test_ingest_rejects_paths_outside_raw(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    outside = tmp_path / "outside.md"
    outside.write_text(DOC, encoding="utf-8")

    with pytest.raises(wiki_ingest.IngestError, match="raw/"):
        wiki_ingest.ingest([outside])


def test_ingest_reports_bad_model_output(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: "不是 JSON")

    result = wiki_ingest.ingest()

    assert result.errors
    assert "JSON" in result.errors[0].error
    assert result.pages == []


def test_cli_ingest_json(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    args = cli.build_parser().parse_args(["ingest", "--json"])
    args.func(args)

    payload = json.loads(capsys.readouterr().out)
    assert payload["items"][0]["status"] == "new"
    assert payload["pages"] == [str(tmp_path / "wiki" / "concepts" / "git-worktree.md")]
