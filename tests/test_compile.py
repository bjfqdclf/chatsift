"""sift compile：DailySiftWiki → SiftWiki 概念页。"""

import json

import pytest

from chatsift import compile as wiki_compile
from chatsift.compile import CompileError

DAY = "2026-11-30"

DIGEST = """---
date: 2026-11-30
source: digest
kind: daily-wiki
schema: 2
sources:
  - claude
---

## 问题与答案

- 问：worktree 是什么
  答：多工作区｜依据：对话｜标签：#git

## 学到的知识点

- 概念：worktree｜解释：一个仓库多个工作目录｜例：git worktree add
"""

PAGE = (
    "---\n"
    "title: Git worktree\n"
    "type: concept\n"
    "tags: [git]\n"
    "sources:\n"
    "  - DailySiftWiki/2026-11-30.md\n"
    "updated: 2026-11-30\n"
    "---\n\n"
    "## 一句话\n\n多工作区。\n"
)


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


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    folder = tmp_path / "DailySiftWiki"
    folder.mkdir(parents=True)
    (folder / f"{DAY}.md").write_text(DIGEST, encoding="utf-8")
    return tmp_path


def test_parse_output_accepts_fenced_json():
    pages, log = wiki_compile.parse_output("```json\n" + _output() + "\n```")
    assert list(pages) == ["concepts/git-worktree.md"]
    assert log


def test_parse_output_rejects_invalid_json():
    with pytest.raises(CompileError, match="合法 JSON"):
        wiki_compile.parse_output("not json")


def test_parse_output_rejects_missing_pages():
    with pytest.raises(CompileError, match="pages"):
        wiki_compile.parse_output(json.dumps({"log": "x"}))


def test_validate_relative_rejects_traversal():
    with pytest.raises(CompileError, match="越界"):
        wiki_compile._validate_relative("../evil.md")


def test_validate_relative_rejects_absolute():
    with pytest.raises(CompileError, match="越界"):
        wiki_compile._validate_relative("/etc/passwd.md")


def test_validate_relative_rejects_other_folders():
    with pytest.raises(CompileError, match="concepts"):
        wiki_compile._validate_relative("notes/foo.md")


def test_validate_relative_accepts_entities_and_synthesis():
    assert wiki_compile._validate_relative("entities/anthropic.md") == "entities/anthropic.md"
    assert (
        wiki_compile._validate_relative("synthesis/ios-vs-android.md")
        == "synthesis/ios-vs-android.md"
    )


def test_validate_content_requires_frontmatter():
    with pytest.raises(CompileError, match="frontmatter"):
        wiki_compile._validate_content("concepts/x.md", "# no frontmatter")


def test_validate_content_requires_title():
    text = "---\ntype: concept\nupdated: 2026-11-30\n---\n\n## 一句话\n"
    with pytest.raises(CompileError, match="title"):
        wiki_compile._validate_content("concepts/x.md", text)


def test_compile_writes_page_and_log(vault, monkeypatch):
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert not result.skipped
    page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    assert result.pages == [page]
    assert page.is_file()
    assert "title: Git worktree" in page.read_text(encoding="utf-8")

    log = (vault / "SiftWiki" / "log.md").read_text(encoding="utf-8")
    assert "2026-11-30" in log
    assert "git-worktree" in log


def test_compile_skips_when_input_unchanged(vault, monkeypatch):
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return _output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))
    second = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert second.skipped
    assert len(calls) == 1


def test_compile_force_reruns(vault, monkeypatch):
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return _output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))
    wiki_compile.compile_wiki(date(2026, 11, 30), force=True)
    assert len(calls) == 2


def test_compile_backs_up_before_overwrite(vault, monkeypatch):
    existing = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("old", encoding="utf-8")

    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))

    backups = list((vault / "SiftWiki" / ".backups").rglob("git-worktree.md"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "old"


def test_compile_dry_run_does_not_call_model(vault, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应调用模型")

    monkeypatch.setattr(wiki_compile.api, "chat", boom)

    from datetime import date

    result = wiki_compile.compile_wiki(date(2026, 11, 30), dry_run=True)
    assert result.prompt and "# Wiki 编译" in result.prompt
    assert not (vault / "SiftWiki").exists()


def test_compile_empty_pages_updates_state_without_writing(vault, monkeypatch):
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(pages=[], log="无新增页面")
    )

    from datetime import date

    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert result.pages == []
    assert not (vault / "SiftWiki" / "concepts").exists()
    assert (vault / "SiftWiki" / ".state.json").is_file()


def test_compile_without_source_raises(vault):
    from datetime import date

    with pytest.raises(CompileError, match="没有可编译"):
        wiki_compile.compile_wiki(date(2026, 12, 25))


def test_compile_wraps_api_error(vault, monkeypatch):
    from chatsift import api

    def boom(*args, **kwargs):
        raise api.ApiError("连不上")

    monkeypatch.setattr(wiki_compile.api, "chat", boom)

    from datetime import date

    with pytest.raises(CompileError, match="调用大模型失败"):
        wiki_compile.compile_wiki(date(2026, 11, 30))


def test_related_pages_match_by_tag(vault):
    from chatsift.parse import parse_summary

    root = vault / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "concepts" / "git.md").write_text(
        "---\ntitle: Git\ntype: concept\ntags: [git]\nupdated: 2026-11-01\n---\n\n## 一句话\n\n版本控制。\n",
        encoding="utf-8",
    )

    summary = parse_summary(DIGEST)
    pages = wiki_compile._scan_pages(root)
    related = wiki_compile._related_pages(pages, summary)
    assert [page.relative for page in related] == ["concepts/git.md"]


def test_compile_refreshes_index(vault, monkeypatch):
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))

    index = (vault / "SiftWiki" / "index.md").read_text(encoding="utf-8")
    assert "kind: wiki-index" in index
    assert "## 技能" not in index
    assert "- [[git-worktree]] — Git worktree" in index


def test_write_index_lists_both_types(vault):
    root = vault / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "skills").mkdir(parents=True)
    (root / "concepts" / "git.md").write_text(
        "---\ntitle: Git\ntype: concept\nupdated: 2026-11-01\n---\n\n## 一句话\n\n版本控制。\n",
        encoding="utf-8",
    )
    (root / "skills" / "push.md").write_text(
        "---\ntitle: 双推\ntype: skill\nupdated: 2026-11-02\n---\n\n## 一句话\n\n两个远程。\n",
        encoding="utf-8",
    )

    from datetime import date

    path = wiki_compile.write_index(today=date(2026, 11, 30))
    text = path.read_text(encoding="utf-8")
    assert "共 2 页" in text
    assert "- [[git]] — Git" in text
    assert "- [[push]] — 双推" in text
    assert "updated: 2026-11-30" in text


def test_compile_reports_stages(vault, monkeypatch):
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())
    seen: list[str] = []

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30), on_stage=seen.append)

    assert any("读条目" in message for message in seen)
    assert any("调模型编译" in message for message in seen)
    assert any("已写入 1 页" in message for message in seen)


def test_compile_reports_skip_stage(vault, monkeypatch):
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())
    seen: list[str] = []

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))
    second = wiki_compile.compile_wiki(date(2026, 11, 30), on_stage=seen.append)

    assert second.skipped
    assert any("读条目" in message for message in seen)
    assert not any("调模型" in message for message in seen)


def test_compile_abort_skips_write(vault, monkeypatch):
    """界面上按 Ctrl-C 后，模型晚到的回复不该再写盘。"""
    from datetime import date
    from threading import Event

    abort = Event()

    def fake_chat(*args, **kwargs):
        abort.set()
        return _output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    with pytest.raises(CompileError, match="已中断"):
        wiki_compile.compile_wiki(date(2026, 11, 30), abort=abort)

    assert not (vault / "SiftWiki" / "concepts").exists()


def _seed_other_page(vault):
    other = vault / "SiftWiki" / "concepts" / "other-git.md"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text(PAGE.replace("Git worktree", "另一个 Git 页"), encoding="utf-8")
    return other


def test_compile_refreshes_related_pages(vault, monkeypatch):
    other = _seed_other_page(vault)
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    text = page.read_text(encoding="utf-8")
    assert "<!-- sift:related:start -->" in text
    assert "[[concepts/other-git|另一个 Git 页]]" in text
    assert "concepts/other-git.md" in result.linked
    assert "[[concepts/git-worktree|Git worktree]]" in other.read_text(encoding="utf-8")


def test_compile_skip_still_refreshes_related_pages(vault, monkeypatch):
    other = _seed_other_page(vault)
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))
    page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    page.write_text(PAGE, encoding="utf-8")  # 模拟手工编辑把自动块删掉
    assert "sift:related" not in page.read_text(encoding="utf-8")

    second = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert second.skipped
    assert "concepts/git-worktree.md" in second.linked
    assert "sift:related:start" in page.read_text(encoding="utf-8")
    assert "[[concepts/other-git|另一个 Git 页]]" in page.read_text(encoding="utf-8")
    assert "[[concepts/git-worktree|Git worktree]]" in other.read_text(encoding="utf-8")


def test_compile_writes_map_page(vault, monkeypatch):
    _seed_other_page(vault)
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    from datetime import date

    wiki_compile.compile_wiki(date(2026, 11, 30))

    text = (vault / "SiftWiki" / "map.md").read_text(encoding="utf-8")
    assert "flowchart LR" in text
    assert "Git worktree" in text and "另一个 Git 页" in text
    assert "## 孤岛页面" in text


def test_compile_writes_into_knowledge_layout(tmp_path, monkeypatch):
    from datetime import date as _date

    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    kb = tmp_path / "chatsift-knowledge"
    sources = kb / "wiki" / "sources"
    sources.mkdir(parents=True)
    (sources / f"{DAY}.md").write_text(DIGEST, encoding="utf-8")
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    result = wiki_compile.compile_wiki(_date(2026, 11, 30))

    assert (kb / "wiki" / "concepts" / "git-worktree.md").is_file()
    assert (kb / "wiki" / "log.md").is_file()
    assert (kb / "wiki" / "map.md").is_file()
    assert not (kb / "SiftWiki").exists()
    assert result.pages[0].parent.parent == kb / "wiki"


def _page_info(i, *, tag="other", updated="2026-01-01"):
    return wiki_compile.PageInfo(
        relative=f"concepts/p{i:03d}.md",
        title=f"页面 {i}",
        tags=(tag,),
        text="",
        updated=updated,
    )


def test_catalog_lists_every_page_when_small():
    pages = [_page_info(0), _page_info(1)]

    text = wiki_compile._catalog(pages)

    assert text.count("\n") == 1
    assert "未列出" not in text


def test_catalog_truncates_by_relevance_and_reports_remainder(monkeypatch):
    monkeypatch.setattr(wiki_compile, "CATALOG_LIMIT", 3)
    pages = [_page_info(i) for i in range(9)]
    pages.append(_page_info(9, tag="git"))  # 只有这一页命中当天标签

    text = wiki_compile._catalog(pages, {"git"})

    assert "concepts/p009.md" in text  # 相关页优先保留
    assert "另有 7 页未列出" in text
    assert text.count("- `") == 3  # 3 条页面 + 1 条截断提示（提示不带路径反引号）


def test_catalog_prefers_newer_pages_on_ties(monkeypatch):
    monkeypatch.setattr(wiki_compile, "CATALOG_LIMIT", 1)
    pages = [
        _page_info(0, updated="2026-01-01"),
        _page_info(1, updated="2026-12-01"),
    ]

    text = wiki_compile._catalog(pages, set())

    assert "concepts/p001.md" in text
    assert "concepts/p000.md" not in text


def test_compile_forwards_progress_callback(vault, monkeypatch):
    """编译要把流式进度回调透给 api.chat，界面才能显示思考 / 正文进度。"""
    seen = {}

    def fake_chat(*args, **kwargs):
        seen.update(kwargs)
        return _output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    from datetime import date

    def progress(content: int, thinking: int) -> None:
        pass

    wiki_compile.compile_wiki(date(2026, 11, 30), on_progress=progress)

    assert seen.get("on_progress") is progress


def _seed_compile_target(vault):
    target = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\ntitle: Git worktree\ntype: concept\nupdated: 2026-11-29\n---\n\n旧正文。\n", encoding="utf-8")
    sibling = vault / "SiftWiki" / "concepts" / "git.md"
    sibling.write_text(
        "---\ntitle: Git\ntype: concept\ntags: [git]\nupdated: 2026-11-29\n---\n\n版本控制。\n",
        encoding="utf-8",
    )
    return target, sibling


def _two_page_output(*, first=PAGE):
    return _output(
        pages=[
            {"path": "concepts/git-worktree.md", "content": first},
            {"path": "concepts/git.md", "content": PAGE.replace("Git worktree", "Git 基础")},
        ]
    )


def _manual_state(vault):
    state = vault / "SiftWiki" / ".state.json"
    return json.loads(state.read_text(encoding="utf-8")) if state.is_file() else {}


def test_compile_detects_manual_edit_before_write(vault, monkeypatch):
    """模型等待期间用户改了目标页：整批暂停、保留人工内容、可重跑。"""
    from datetime import date

    target, sibling = _seed_compile_target(vault)
    before_sibling = sibling.read_text(encoding="utf-8")
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.write_text(
                target.read_text(encoding="utf-8") + "\n手工补充的一行。\n", encoding="utf-8"
            )
        return _two_page_output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    with pytest.raises(wiki_compile.CompileConflictError, match="已修改") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert "concepts/git-worktree.md" in str(caught.value)
    # 人工改动保留，同批其它页也没被半写
    assert "手工补充的一行" in target.read_text(encoding="utf-8")
    assert sibling.read_text(encoding="utf-8") == before_sibling
    assert _manual_state(vault) == {}
    assert not (vault / "SiftWiki" / ".backups").exists()

    # 重跑可执行，写入成功并记录状态
    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert not result.skipped
    assert len(calls) == 2
    assert "Git worktree" in target.read_text(encoding="utf-8")
    assert "手工补充的一行" not in target.read_text(encoding="utf-8")
    assert _manual_state(vault).get("2026-11-30", "").startswith("sha256:")


def test_compile_detects_same_name_new_page(vault, monkeypatch):
    """模型等待期间同名新建了目标页：不覆盖新建内容，整批暂停。"""
    from datetime import date

    target, sibling = _seed_compile_target(vault)
    target.unlink()  # 扫描时不存在
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.write_text(
                "---\ntitle: 手工新页\ntype: concept\nupdated: 2026-11-30\n---\n\n手写内容。\n",
                encoding="utf-8",
            )
        return _two_page_output()

    sibling_before = sibling.read_text(encoding="utf-8")
    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    with pytest.raises(wiki_compile.CompileConflictError, match="同名新建"):
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert "手写内容" in target.read_text(encoding="utf-8")
    assert sibling.read_text(encoding="utf-8") == sibling_before
    assert _manual_state(vault) == {}

    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert not result.skipped
    assert "Git worktree" in target.read_text(encoding="utf-8")


def test_compile_detects_deleted_page(vault, monkeypatch):
    """模型等待期间目标页被删除：不落盘、不记成功状态，重跑可重建。"""
    from datetime import date

    target, sibling = _seed_compile_target(vault)
    sibling_before = sibling.read_text(encoding="utf-8")
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.unlink()
        return _two_page_output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    with pytest.raises(wiki_compile.CompileConflictError, match="已删除"):
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert not target.exists()
    assert sibling.read_text(encoding="utf-8") == sibling_before
    assert _manual_state(vault) == {}

    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert not result.skipped
    assert target.is_file()


def test_detect_conflicts_reports_read_failure(tmp_path):
    root = tmp_path / "wiki"
    (root / "concepts" / "broken.md").mkdir(parents=True)

    conflicts = wiki_compile._detect_conflicts(
        root, {"concepts/broken.md": "old"}, ["concepts/broken.md"]
    )

    assert conflicts == ["concepts/broken.md（读取失败）"]


def test_compile_conflict_keeps_existing_backups(vault, monkeypatch):
    """冲突前已有的历史备份不被清理，本批也不产生新备份。"""
    from datetime import date

    target, _ = _seed_compile_target(vault)
    old_backup = vault / "SiftWiki" / ".backups" / "20261129-120000" / "concepts" / "git-worktree.md"
    old_backup.parent.mkdir(parents=True)
    old_backup.write_text("历史备份", encoding="utf-8")

    def fake_chat(*args, **kwargs):
        target.write_text("---\ntitle: 改过\ntype: concept\nupdated: 2026-11-30\n---\n\n手工。\n", encoding="utf-8")
        return _output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    with pytest.raises(wiki_compile.CompileConflictError):
        wiki_compile.compile_wiki(date(2026, 11, 30))

    backups = sorted(p.relative_to(vault / "SiftWiki" / ".backups").as_posix() for p in (vault / "SiftWiki" / ".backups").rglob("*") if p.is_file())
    assert backups == ["20261129-120000/concepts/git-worktree.md"]
    assert old_backup.read_text(encoding="utf-8") == "历史备份"


def test_compile_without_conflict_writes_all_pages_and_skips_second_run(vault, monkeypatch):
    from datetime import date

    target, sibling = _seed_compile_target(vault)
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return _two_page_output()

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)

    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert not result.skipped
    assert len(result.pages) == 2
    assert "Git worktree" in target.read_text(encoding="utf-8")
    assert "Git 基础" in sibling.read_text(encoding="utf-8")
    assert _manual_state(vault).get("2026-11-30", "").startswith("sha256:")

    second = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert second.skipped
    assert len(calls) == 1


def test_compile_write_failure_rolls_back_and_keeps_metadata_then_retries(
    vault, monkeypatch
):
    from datetime import date

    from chatsift import vault as vault_mod

    target, sibling = _seed_compile_target(vault)
    old_target = target.read_text(encoding="utf-8")
    old_sibling = sibling.read_text(encoding="utf-8")
    wiki = vault / "SiftWiki"
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _two_page_output())

    original_replace = vault_mod.os.replace
    calls = {"count": 0}

    def flaky_replace(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    with pytest.raises(wiki_compile.CompileError, match="模拟替换失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert "concepts/git.md" in str(caught.value)
    assert target.read_text(encoding="utf-8") == old_target
    assert sibling.read_text(encoding="utf-8") == old_sibling
    assert _manual_state(vault) == {}
    assert not (wiki / "log.md").exists()
    assert not (wiki / "index.md").exists()
    assert not (wiki / "map.md").exists()
    assert not [
        path
        for path in wiki.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]
    backups = list((wiki / ".backups").rglob("*.md"))
    assert {path.read_text(encoding="utf-8") for path in backups} == {
        old_target,
        old_sibling,
    }

    monkeypatch.setattr(vault_mod.os, "replace", original_replace)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert not result.skipped
    assert len(result.pages) == 2
    assert "Git worktree" in target.read_text(encoding="utf-8")
    assert "Git 基础" in sibling.read_text(encoding="utf-8")
    assert _manual_state(vault)["2026-11-30"].startswith("sha256:")
    assert (wiki / "log.md").is_file()
    assert (wiki / "index.md").is_file()
    assert (wiki / "map.md").is_file()
