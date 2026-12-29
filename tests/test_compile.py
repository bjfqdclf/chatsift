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


def test_compile_refreshes_todo_overview_on_normal_and_skipped(vault, monkeypatch):
    from datetime import date

    today = date.today()
    todo = vault / "DailySiftTODO" / f"{today.isoformat()}.md"
    todo.parent.mkdir(parents=True, exist_ok=True)
    todo.write_text("## 待办\n\n- [ ] 编译期间的待办｜优先级：高\n", encoding="utf-8")
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    wiki_compile.compile_wiki(date(2026, 11, 30))

    page = vault / "SiftWiki" / "TODO.md"
    text = page.read_text(encoding="utf-8")
    assert "open_count: 1\n" in text
    assert "编译期间的待办" in text
    assert "../DailySiftTODO/" in text

    todo.write_text("## 待办\n\n- [x] 编译期间的待办｜优先级：高\n", encoding="utf-8")
    skipped = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert skipped.skipped
    refreshed = page.read_text(encoding="utf-8")
    assert "open_count: 0\n" in refreshed
    assert "编译期间的待办" not in refreshed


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


# ---------------------------------------------------------------- 原子写与失败隔离（IDEA-0025）


def _tmp_files(root):
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def _fail_replace_for(vault_mod, failed_target):
    from pathlib import Path

    original = vault_mod.os.replace

    def flaky(source, destination):
        if Path(destination) == Path(failed_target):
            raise OSError("模拟替换失败")
        return original(source, destination)

    return original, flaky


def _seed_old_metadata(wiki):
    old = {}
    for name in ("index.md", "map.md", "overview.md", "QUESTIONS.md", "TODO.md"):
        data = f"旧 {name} 内容\n".encode("utf-8")
        (wiki / name).write_bytes(data)
        old[name] = data
    return old


def test_write_index_replace_failure_keeps_old_and_cleans_tmp(vault, monkeypatch):
    from datetime import date

    from chatsift import vault as vault_mod

    wiki = vault / "SiftWiki"
    (wiki / "concepts").mkdir(parents=True)
    (wiki / "concepts" / "git.md").write_text(
        "---\ntitle: Git\ntype: concept\nupdated: 2026-11-30\n---\n\n内容。\n",
        encoding="utf-8",
    )
    index = wiki / "index.md"
    old = "旧索引\n".encode("utf-8")
    index.write_bytes(old)
    _, flaky = _fail_replace_for(vault_mod, index)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        wiki_compile.write_index(today=date(2026, 11, 30))

    assert str(index) in str(caught.value)
    assert index.read_bytes() == old
    assert not _tmp_files(vault)


def test_save_state_replace_failure_keeps_old_and_cleans_tmp(vault, monkeypatch):
    from chatsift import vault as vault_mod

    wiki = vault / "SiftWiki"
    wiki.mkdir(parents=True)
    state = wiki / ".state.json"
    old = b'{"old": true}\n'
    state.write_bytes(old)
    _, flaky = _fail_replace_for(vault_mod, state)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(OSError, match="模拟替换失败") as caught:
        wiki_compile._save_state(wiki, {"2026-11-30": "sha256:x"})

    assert str(state) in str(caught.value)
    assert state.read_bytes() == old
    assert not _tmp_files(vault)


@pytest.mark.parametrize("failed_name", ["map.md", "overview.md", "QUESTIONS.md", "TODO.md"])
def test_compile_normal_metadata_batch_failure_rolls_back_all_and_retries(
    vault, monkeypatch, failed_name
):
    from datetime import date

    from chatsift import vault as vault_mod

    target, sibling = _seed_compile_target(vault)
    old_sibling = sibling.read_text(encoding="utf-8")
    wiki = vault / "SiftWiki"
    old_meta = _seed_old_metadata(wiki)
    log = wiki / "log.md"
    old_log = "# 编译日志\n\n- 历史行\n"
    log.write_text(old_log, encoding="utf-8")
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(log="本次编译专属日志")
    )
    original, flaky = _fail_replace_for(vault_mod, wiki / failed_name)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_compile.CompileError, match="模拟替换失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    message = str(caught.value)
    assert str(wiki / failed_name) in message
    for name, data in old_meta.items():
        assert (wiki / name).read_bytes() == data
    assert state.read_bytes() == old_state
    log_text = log.read_text(encoding="utf-8")
    assert log_text.startswith(old_log)
    assert "本次编译专属日志" not in log_text
    assert not _tmp_files(vault)
    backups = {
        path.read_text(encoding="utf-8")
        for path in (wiki / ".backups").rglob("*.md")
    }
    assert backups
    assert old_sibling in backups

    monkeypatch.setattr(vault_mod.os, "replace", original)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert not result.skipped
    assert len(result.pages) == 1
    for name in old_meta:
        assert (wiki / name).read_text(encoding="utf-8") != old_meta[
            name
        ].decode("utf-8")
    assert _manual_state(vault)["2026-11-30"].startswith("sha256:")
    assert "本次编译专属日志" in log.read_text(encoding="utf-8")
    assert not _tmp_files(vault)


def test_compile_normal_refresh_failure_wraps_error_and_retries(vault, monkeypatch):
    from datetime import date

    target, sibling = _seed_compile_target(vault)
    wiki = vault / "SiftWiki"
    old_meta = _seed_old_metadata(wiki)
    log = wiki / "log.md"
    old_log = "# 编译日志\n\n- 历史行\n"
    log.write_text(old_log, encoding="utf-8")
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(log="本次编译专属日志")
    )
    original_refresh = wiki_compile.wiki_link.refresh
    failed_path = wiki / "concepts" / "git-worktree.md"

    def fail_refresh(*args, **kwargs):
        raise OSError(f"{failed_path}：模拟关系刷新失败")

    monkeypatch.setattr(wiki_compile.wiki_link, "refresh", fail_refresh)

    with pytest.raises(wiki_compile.CompileError, match="模拟关系刷新失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(failed_path) in str(caught.value)
    for name, data in old_meta.items():
        assert (wiki / name).read_bytes() == data
    assert log.read_text(encoding="utf-8") == old_log
    assert state.read_bytes() == old_state
    assert not _tmp_files(vault)
    backups = {
        path.read_text(encoding="utf-8")
        for path in (wiki / ".backups").rglob("*.md")
    }
    assert backups
    assert "Git worktree" in target.read_text(encoding="utf-8")

    monkeypatch.setattr(wiki_compile.wiki_link, "refresh", original_refresh)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert len(result.pages) == 1
    assert "sift:related:start" in target.read_text(encoding="utf-8")
    assert "sift:related:start" in sibling.read_text(encoding="utf-8")
    assert _manual_state(vault)["2026-11-30"].startswith("sha256:")
    assert not _tmp_files(vault)


def test_compile_normal_log_failure_keeps_old_log_state_and_retries(
    vault, monkeypatch
):
    from datetime import date

    _target, _sibling = _seed_compile_target(vault)
    wiki = vault / "SiftWiki"
    old_meta = _seed_old_metadata(wiki)
    log = wiki / "log.md"
    old_log = "# 编译日志\n\n- 历史行\n"
    log.write_text(old_log, encoding="utf-8")
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(log="本次编译专属日志")
    )
    original_append = wiki_compile.append_compiled_log

    def fail_append(line, **kwargs):
        if "本次编译专属日志" in line:
            raise OSError(f"{wiki / 'log.md'}：模拟日志追加失败")
        return original_append(line, **kwargs)

    monkeypatch.setattr(wiki_compile, "append_compiled_log", fail_append)

    with pytest.raises(wiki_compile.CompileError, match="模拟日志追加失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(wiki / "log.md") in str(caught.value)
    assert log.read_text(encoding="utf-8").startswith(old_log)
    assert "本次编译专属日志" not in log.read_text(encoding="utf-8")
    assert state.read_bytes() == old_state
    for name in old_meta:
        assert (wiki / name).read_text(encoding="utf-8") != old_meta[
            name
        ].decode("utf-8")
    assert not _tmp_files(vault)

    monkeypatch.setattr(wiki_compile, "append_compiled_log", original_append)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert len(result.pages) == 1
    assert "本次编译专属日志" in log.read_text(encoding="utf-8")
    assert _manual_state(vault)["2026-11-30"].startswith("sha256:")
    assert not _tmp_files(vault)


def test_compile_normal_state_failure_keeps_old_state_and_retries(vault, monkeypatch):
    from datetime import date

    from chatsift import vault as vault_mod

    _seed_compile_target(vault)
    wiki = vault / "SiftWiki"
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(log="本次编译专属日志")
    )
    original, flaky = _fail_replace_for(vault_mod, state)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_compile.CompileError, match="模拟替换失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(state) in str(caught.value)
    assert state.read_bytes() == old_state
    assert (wiki / "index.md").is_file()
    assert "本次编译专属日志" in (wiki / "log.md").read_text(encoding="utf-8")
    assert not _tmp_files(vault)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert len(result.pages) == 1
    saved = _manual_state(vault)
    assert saved["old"] == "keep"
    assert saved["2026-11-30"].startswith("sha256:")
    assert not _tmp_files(vault)


@pytest.mark.parametrize("failed_name", ["map.md", "overview.md", "QUESTIONS.md", "TODO.md"])
def test_compile_skipped_metadata_batch_failure_rolls_back_and_retries(
    vault, monkeypatch, failed_name
):
    from datetime import date

    from chatsift import vault as vault_mod

    _seed_other_page(vault)
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())
    wiki_compile.compile_wiki(date(2026, 11, 30))
    wiki = vault / "SiftWiki"
    old_meta = _seed_old_metadata(wiki)
    old_index = old_meta["index.md"]
    state = wiki / ".state.json"
    old_state = state.read_bytes()
    marker = wiki / ".backups" / "marker" / "keep.md"
    marker.parent.mkdir(parents=True)
    marker.write_text("历史备份\n", encoding="utf-8")
    original, flaky = _fail_replace_for(vault_mod, wiki / failed_name)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_compile.CompileError, match="模拟替换失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(wiki / failed_name) in str(caught.value)
    for name, data in old_meta.items():
        assert (wiki / name).read_bytes() == data
    assert state.read_bytes() == old_state
    assert marker.read_text(encoding="utf-8") == "历史备份\n"
    assert not _tmp_files(vault)

    # 解除故障后重跑走 skipped：只刷新 map/overview/QUESTIONS/TODO，不写 index
    monkeypatch.setattr(vault_mod.os, "replace", original)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert result.skipped
    assert (wiki / "index.md").read_bytes() == old_index
    for name in ("map.md", "overview.md", "QUESTIONS.md", "TODO.md"):
        assert (wiki / name).read_bytes() != old_meta[name]
    assert state.read_bytes() == old_state
    assert marker.read_text(encoding="utf-8") == "历史备份\n"
    assert not _tmp_files(vault)


def test_compile_skipped_refresh_failure_wraps_and_retries(vault, monkeypatch):
    from datetime import date

    _seed_other_page(vault)
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())
    wiki_compile.compile_wiki(date(2026, 11, 30))
    wiki = vault / "SiftWiki"
    old_meta = _seed_old_metadata(wiki)
    state = wiki / ".state.json"
    old_state = state.read_bytes()
    original_refresh = wiki_compile.wiki_link.refresh
    failed_path = wiki / "concepts" / "git-worktree.md"

    def fail_refresh(*args, **kwargs):
        raise OSError(f"{failed_path}：模拟关系刷新失败")

    monkeypatch.setattr(wiki_compile.wiki_link, "refresh", fail_refresh)

    with pytest.raises(wiki_compile.CompileError, match="模拟关系刷新失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(failed_path) in str(caught.value)
    for name, data in old_meta.items():
        assert (wiki / name).read_bytes() == data
    assert state.read_bytes() == old_state
    assert not _tmp_files(vault)

    monkeypatch.setattr(wiki_compile.wiki_link, "refresh", original_refresh)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert result.skipped
    assert (wiki / "index.md").read_bytes() == old_meta["index.md"]
    for name in ("map.md", "overview.md", "QUESTIONS.md", "TODO.md"):
        assert (wiki / name).read_bytes() != old_meta[name]
    assert not _tmp_files(vault)


def test_compile_empty_pages_state_failure_keeps_old_and_retries(vault, monkeypatch):
    from datetime import date

    from chatsift import vault as vault_mod

    wiki = vault / "SiftWiki"
    wiki.mkdir(parents=True)
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_compile.api,
        "chat",
        lambda *a, **k: _output(pages=[], log="无新增页面"),
    )
    original, flaky = _fail_replace_for(vault_mod, state)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_compile.CompileError, match="模拟替换失败") as caught:
        wiki_compile.compile_wiki(date(2026, 11, 30))

    assert str(state) in str(caught.value)
    assert state.read_bytes() == old_state
    for name in ("index.md", "map.md", "overview.md", "QUESTIONS.md", "TODO.md", "log.md"):
        assert not (wiki / name).exists()
    assert not _tmp_files(vault)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    assert result.pages == []
    saved = _manual_state(vault)
    assert saved["old"] == "keep"
    assert saved["2026-11-30"].startswith("sha256:")
    for name in ("index.md", "map.md", "overview.md", "QUESTIONS.md", "TODO.md", "log.md"):
        assert not (wiki / name).exists()
    assert not _tmp_files(vault)


def _summary_with_projects(projects_block):
    return DIGEST.replace("schema: 2\n", f"schema: 2\n{projects_block}\n", 1)


def _page_with_project_fields(title, sources, projects_block=""):
    text = PAGE.replace("title: Git worktree", f"title: {title}")
    text = text.replace("  - DailySiftWiki/2026-11-30.md", f"  - {sources}")
    if projects_block:
        text = text.replace("updated:", f"{projects_block}\nupdated:", 1)
    return text


def test_compile_inherits_projects_from_source_day_summaries(vault, monkeypatch):
    from datetime import date

    from chatsift.parse import parse_frontmatter

    (vault / "DailySiftWiki" / f"{DAY}.md").write_text(
        _summary_with_projects("projects:\n  - chatsift\n  - CollectBox\n  - 无"),
        encoding="utf-8",
    )
    pages = [
        {
            "path": "concepts/from-legacy.md",
            "content": _page_with_project_fields("旧汇总来源", "DailySiftWiki/2026-11-30.md"),
        },
        {
            "path": "concepts/from-knowledge.md",
            "content": _page_with_project_fields("新布局来源", "wiki/sources/2026-11-30.md"),
        },
        {
            "path": "concepts/from-session.md",
            "content": _page_with_project_fields(
                "会话路径来源", "Daily/2026-11-30/claude.md"
            ),
        },
    ]
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        return _output(pages=pages)

    monkeypatch.setattr(wiki_compile.api, "chat", fake_chat)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert not result.skipped
    assert calls == [1]

    for name in ("from-legacy.md", "from-knowledge.md", "from-session.md"):
        path = vault / "SiftWiki" / "concepts" / name
        text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        assert meta["projects"] == ["chatsift", "CollectBox"]
        assert "projects:\n  - chatsift\n  - CollectBox\n" in text
        assert "## 一句话" in body and "多工作区。" in body


def test_compile_keeps_old_page_projects_and_ignores_model_projects(vault, monkeypatch):
    from datetime import date

    from chatsift.parse import parse_frontmatter

    (vault / "DailySiftWiki" / f"{DAY}.md").write_text(
        _summary_with_projects("projects:\n  - chatsift\n  - CollectBox"),
        encoding="utf-8",
    )
    old_page = _page_with_project_fields(
        "旧页", "DailySiftWiki/2026-11-30.md", "projects:\n  - Manual\n  - chatsift"
    ).replace("updated: 2026-11-30", "updated: 2026-11-29")
    target = vault / "SiftWiki" / "concepts" / "existing.md"
    target.parent.mkdir(parents=True)
    target.write_text(old_page, encoding="utf-8")

    model_with_guess = _page_with_project_fields(
        "旧页", "DailySiftWiki/2026-11-30.md", "projects: [Guess]"
    )
    clean_model = _page_with_project_fields(
        "无来源页", "notes/no-date.md", "projects:\n  - Fake"
    )
    monkeypatch.setattr(
        wiki_compile.api,
        "chat",
        lambda *a, **k: _output(
            pages=[
                {"path": "concepts/existing.md", "content": model_with_guess},
                {"path": "concepts/clean.md", "content": clean_model},
            ]
        ),
    )
    wiki_compile.compile_wiki(date(2026, 11, 30))

    text = target.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    assert meta["projects"] == ["Manual", "chatsift", "CollectBox"]
    assert "Guess" not in text
    assert text.count("projects:") == 1
    assert meta["title"] == "旧页"
    assert meta["type"] == "concept"
    assert meta["tags"] == ["git"]
    assert meta["sources"] == ["DailySiftWiki/2026-11-30.md"]
    assert "## 一句话" in body

    clean_path = vault / "SiftWiki" / "concepts" / "clean.md"
    clean_text = clean_path.read_text(encoding="utf-8")
    clean_meta, _ = parse_frontmatter(clean_text)
    assert "projects" not in clean_meta
    assert "projects" not in clean_text
    assert "Fake" not in clean_text


def test_compile_ignores_placeholder_missing_and_invalid_source_dates(vault, monkeypatch):
    from datetime import date

    from chatsift.parse import parse_frontmatter

    (vault / "DailySiftWiki" / f"{DAY}.md").write_text(
        _summary_with_projects("projects: [无, none, ' ']"),
        encoding="utf-8",
    )
    pages = [
        {
            "path": "concepts/placeholder.md",
            "content": _page_with_project_fields("占位", "DailySiftWiki/2026-11-30.md"),
        },
        {
            "path": "concepts/missing.md",
            "content": _page_with_project_fields("缺失", "wiki/sources/2099-01-01.md"),
        },
        {
            "path": "concepts/invalid.md",
            "content": _page_with_project_fields("非法日期", "DailySiftWiki/2026-02-30.md"),
        },
        {
            "path": "concepts/nodate.md",
            "content": _page_with_project_fields("无日期", "notes/foo.md"),
        },
    ]
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(pages=pages)
    )
    result = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert len(result.pages) == 4
    for name in ("placeholder.md", "missing.md", "invalid.md", "nodate.md"):
        text = (vault / "SiftWiki" / "concepts" / name).read_text(encoding="utf-8")
        meta, _ = parse_frontmatter(text)
        assert "projects" not in meta
        assert "projects" not in text


def test_compile_caches_summary_projects_per_day_and_skip_dry_run_do_not_inject(
    vault, monkeypatch
):
    from datetime import date

    from chatsift.parse import parse_frontmatter

    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output()
    )
    wiki_compile.compile_wiki(date(2026, 11, 30))
    page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    initial = page.read_text(encoding="utf-8")
    assert "projects" not in initial

    # 汇总项目变化但条目不变：编译 skipped，历史页不被回填
    (vault / "DailySiftWiki" / f"{DAY}.md").write_text(
        _summary_with_projects("projects:\n  - chatsift"), encoding="utf-8"
    )
    calls = []

    def fail_chat(*args, **kwargs):
        calls.append(1)
        raise AssertionError("skipped 不应调模型")

    monkeypatch.setattr(wiki_compile.api, "chat", fail_chat)
    skipped = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert skipped.skipped is True
    assert calls == []
    assert page.read_text(encoding="utf-8") == initial

    # 强制重编译：批内同日汇总只读一次（另加主流程固定读取的两次）
    pages = [
        {
            "path": f"concepts/cache-{index}.md",
            "content": _page_with_project_fields(
                f"缓存页 {index}", "DailySiftWiki/2026-11-30.md"
            ),
        }
        for index in range(3)
    ]
    monkeypatch.setattr(
        wiki_compile.api, "chat", lambda *a, **k: _output(pages=pages)
    )
    real_summary_path = wiki_compile.wiki_summary_path
    calls_by_day: list[date] = []

    def counting_summary_path(target, **kwargs):
        calls_by_day.append(target)
        return real_summary_path(target, **kwargs)

    monkeypatch.setattr(wiki_compile, "wiki_summary_path", counting_summary_path)
    wiki_compile.compile_wiki(date(2026, 11, 30), force=True)
    assert calls_by_day.count(date(2026, 11, 30)) == 3
    for index in range(3):
        text = (vault / "SiftWiki" / "concepts" / f"cache-{index}.md").read_text(
            encoding="utf-8"
        )
        meta, _ = parse_frontmatter(text)
        assert meta["projects"] == ["chatsift"]

    # dry_run 不写页面、不调模型、不注入
    before = {
        path: path.read_bytes()
        for path in (vault / "SiftWiki" / "concepts").glob("*.md")
    }
    dry = wiki_compile.compile_wiki(date(2026, 11, 30), dry_run=True, force=True)
    assert dry.prompt and dry.pages == []
    after = {
        path: path.read_bytes()
        for path in (vault / "SiftWiki" / "concepts").glob("*.md")
    }
    assert before == after


# ---------------------------------------------------------------- 凭据扫描与打码

COMPILE_SECRET = "sk-proj-CompileSentinelValue1234567890"

PAGE2 = (
    "---\n"
    "title: Anthropic\n"
    "type: entity\n"
    "tags: [ai]\n"
    "sources:\n"
    "  - DailySiftWiki/2026-11-30.md\n"
    "updated: 2026-11-30\n"
    "---\n\n"
    "## 是什么\n\n一家人工智能公司。\n"
)


def _secret_page(page: str = PAGE) -> str:
    if "多工作区。" in page:
        return page.replace("多工作区。", f"多工作区。\n\n凭据：{COMPILE_SECRET}")
    return page.replace("一家人工智能公司。", f"一家人工智能公司。\n\n凭据：{COMPILE_SECRET}")


def _secret_output(pages=None, log=None):
    return _output(
        pages=pages
        if pages is not None
        else [{"path": "concepts/git-worktree.md", "content": _secret_page()}],
        log=log if log is not None else f"新增 concepts/git-worktree.md {COMPILE_SECRET}",
    )


def _compile_secret_line(text: str) -> int:
    for number, line in enumerate(text.splitlines(), 1):
        if COMPILE_SECRET in line:
            return number
    raise AssertionError("secret line missing")


def test_compile_warn_reports_multi_pages_and_log_with_lines(vault, monkeypatch):
    from datetime import date

    output = _secret_output(
        pages=[
            {"path": "concepts/git-worktree.md", "content": _secret_page()},
            {"path": "entities/anthropic.md", "content": _secret_page(PAGE2)},
        ]
    )
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: output)

    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    root = vault / "SiftWiki"
    page1 = root / "concepts" / "git-worktree.md"
    page2 = root / "entities" / "anthropic.md"
    log_path = root / "log.md"
    assert COMPILE_SECRET in page1.read_text(encoding="utf-8")
    assert COMPILE_SECRET in page2.read_text(encoding="utf-8")
    assert COMPILE_SECRET in log_path.read_text(encoding="utf-8")
    by_target = {finding.target: finding for finding in result.secret_report.findings}
    assert set(by_target) == {str(page1), str(page2), str(log_path)}
    assert by_target[str(page1)].line == _compile_secret_line(
        page1.read_text(encoding="utf-8")
    )
    assert by_target[str(page2)].line == _compile_secret_line(
        page2.read_text(encoding="utf-8")
    )
    assert by_target[str(log_path)].line == 1
    assert by_target[str(log_path)].kind == "openai_key"
    assert all(finding.kind == "openai_key" for finding in result.secret_report.findings)
    assert COMPILE_SECRET not in repr(result.secret_report)


def test_compile_redact_masks_page_and_log_and_backup_keeps_old_bytes(
    vault, monkeypatch
):
    from datetime import date

    from chatsift import secrets_guard

    old_page = vault / "SiftWiki" / "concepts" / "git-worktree.md"
    old_page.parent.mkdir(parents=True)
    old_page.write_text("旧页面原字节\n", encoding="utf-8")
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _secret_output())

    result = wiki_compile.compile_wiki(date(2026, 11, 30), secret_mode="redact")

    root = vault / "SiftWiki"
    page_text = old_page.read_text(encoding="utf-8")
    log_text = (root / "log.md").read_text(encoding="utf-8")
    assert COMPILE_SECRET not in page_text
    assert COMPILE_SECRET not in log_text
    assert "[REDACTED:openai_key]" in page_text
    assert "[REDACTED:openai_key]" in log_text
    assert result.secret_report.redacted == 2
    assert secrets_guard.scan(page_text).findings == ()
    assert secrets_guard.scan(log_text).findings == ()
    backups = list((root / ".backups").rglob("git-worktree.md"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "旧页面原字节\n"


def test_compile_allow_skips_scan(vault, monkeypatch):
    from datetime import date

    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _secret_output())

    result = wiki_compile.compile_wiki(date(2026, 11, 30), secret_mode="allow")

    root = vault / "SiftWiki"
    assert COMPILE_SECRET in (root / "concepts" / "git-worktree.md").read_text(
        encoding="utf-8"
    )
    assert COMPILE_SECRET in (root / "log.md").read_text(encoding="utf-8")
    assert result.secret_report.findings == ()


def test_compile_empty_pages_still_scans_model_log_line(vault, monkeypatch):
    from datetime import date

    from chatsift import secrets_guard

    output = _output(pages=[], log=f"无新增页面 {COMPILE_SECRET}")
    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: output)

    result = wiki_compile.compile_wiki(date(2026, 11, 30), secret_mode="redact")

    root = vault / "SiftWiki"
    assert result.pages == []
    assert "[REDACTED:openai_key]" in result.log
    assert COMPILE_SECRET not in result.log
    assert len(result.secret_report.findings) == 1
    assert result.secret_report.findings[0].target == str(root / "log.md")
    assert secrets_guard.scan(result.log).findings == ()


def test_compile_default_result_secret_report_empty():
    from datetime import date

    from chatsift import compile as compile_mod

    result = compile_mod.CompileResult(date=date(2026, 11, 30))
    assert result.secret_report.findings == ()


def test_compile_skipped_dry_run_and_conflict_do_not_scan(vault, monkeypatch):
    from datetime import date

    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _output())

    def boom(*args, **kwargs):
        raise AssertionError("不应扫描")

    monkeypatch.setattr(wiki_compile.secrets_guard, "apply_secret_mode", boom)
    dry = wiki_compile.compile_wiki(date(2026, 11, 30), dry_run=True)
    assert dry.prompt
    assert dry.secret_report.findings == ()

    monkeypatch.setattr(
        wiki_compile.secrets_guard, "apply_secret_mode", lambda text, *a, **k: (text, wiki_compile.secrets_guard.EMPTY_REPORT)
    )
    wiki_compile.compile_wiki(date(2026, 11, 30), secret_mode="allow")
    monkeypatch.setattr(wiki_compile.secrets_guard, "apply_secret_mode", boom)
    second = wiki_compile.compile_wiki(date(2026, 11, 30))
    assert second.skipped is True
    assert second.secret_report.findings == ()

    monkeypatch.setattr(
        wiki_compile, "_detect_conflicts", lambda *a, **k: ["concepts/git-worktree.md（已修改）"]
    )
    with pytest.raises(wiki_compile.CompileConflictError):
        wiki_compile.compile_wiki(date(2026, 11, 30), force=True)


def test_compile_scan_error_does_not_block_write(vault, monkeypatch):
    from datetime import date

    monkeypatch.setattr(wiki_compile.api, "chat", lambda *a, **k: _secret_output())

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(wiki_compile.secrets_guard, "scan", boom)
    result = wiki_compile.compile_wiki(date(2026, 11, 30))

    root = vault / "SiftWiki"
    assert COMPILE_SECRET in (root / "concepts" / "git-worktree.md").read_text(
        encoding="utf-8"
    )
    assert result.secret_report.findings == ()


def test_compile_rejects_unknown_secret_mode(vault):
    from datetime import date

    with pytest.raises(ValueError):
        wiki_compile.compile_wiki(date(2026, 11, 30), secret_mode="strict")
