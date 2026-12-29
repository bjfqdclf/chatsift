"""sift ingest：raw/ Markdown → wiki 页面。"""

import json
from pathlib import Path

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


def test_ingest_refreshes_todo_overview(tmp_path, monkeypatch):
    from datetime import date

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    day = date.today().isoformat()
    (todo / f"{day}.md").write_text(
        "## 待办\n\n- [ ] 摄入时的待办｜来源：claude｜优先级：中\n", encoding="utf-8"
    )
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    wiki_ingest.ingest()

    text = (tmp_path / "wiki" / "TODO.md").read_text(encoding="utf-8")
    assert "open_count: 1\n" in text
    assert "摄入时的待办" in text
    assert f"../raw/todo/{day}.md" in text
    questions = (tmp_path / "wiki" / "QUESTIONS.md").read_text(encoding="utf-8")
    assert "摄入时的待办" not in questions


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


MANUAL_PAGE = PAGE.replace("多工作区。", "手工补充的结论。")
OTHER_PAGE = (
    "---\n"
    "title: 另一个主题\n"
    "type: concept\n"
    "tags: [other]\n"
    "sources:\n"
    "  - raw/articles/b.md\n"
    "updated: 2026-12-05\n"
    "---\n\n"
    "## 一句话\n\n另一个主题。\n"
)


def _state(wiki):
    path = wiki / ".state.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _seed_target(tmp_path, text=MANUAL_PAGE):
    wiki = tmp_path / "wiki"
    target = wiki / "concepts" / "git-worktree.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return wiki, target


def _write_docs(tmp_path, docs):
    (tmp_path / "raw" / "articles").mkdir(parents=True, exist_ok=True)
    for name, content in docs.items():
        (tmp_path / "raw" / "articles" / name).write_text(content, encoding="utf-8")


def test_ingest_conflict_keeps_manual_edit_and_retries(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    docs = {"git.md": DOC}
    _write_docs(tmp_path, docs)
    wiki, target = _seed_target(tmp_path)
    index = wiki / "index.md"
    index.write_text("旧索引\n", encoding="utf-8")
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.write_text(
                target.read_text(encoding="utf-8") + "\n手工追加的一行。\n",
                encoding="utf-8",
            )
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert len(result.errors) == 1
    item = result.errors[0]
    assert item.pages == []
    assert "写入前发现手工改动，已跳过本篇：" in item.error
    assert "concepts/git-worktree.md" in item.error
    assert "已修改" in item.error
    assert "手工追加的一行" in target.read_text(encoding="utf-8")
    assert not (wiki / ".backups").exists()
    assert _state(wiki) == {}
    assert index.read_text(encoding="utf-8") == "旧索引\n"

    # 冲突解除后重跑：正常写入并记录哈希
    retry = wiki_ingest.ingest()

    assert not retry.errors
    assert retry.pages == [target]
    assert "Git worktree" in target.read_text(encoding="utf-8")
    assert "手工追加的一行" not in target.read_text(encoding="utf-8")
    assert _state(wiki)["raw:raw/articles/git.md"].startswith("sha256:")
    assert len(calls) == 2


def test_ingest_conflict_detects_deleted_page(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki, target = _seed_target(tmp_path)
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.unlink()
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert len(result.errors) == 1
    assert result.errors[0].pages == []
    assert "已删除" in result.errors[0].error
    assert "concepts/git-worktree.md" in result.errors[0].error
    assert not target.exists()
    assert not (wiki / ".backups").exists()
    assert _state(wiki) == {}

    retry = wiki_ingest.ingest()

    assert not retry.errors
    assert target.is_file()
    assert _state(wiki)["raw:raw/articles/git.md"].startswith("sha256:")


def test_ingest_conflict_detects_same_name_new_page(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki = tmp_path / "wiki"
    target = wiki / "concepts" / "git-worktree.md"
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(MANUAL_PAGE, encoding="utf-8")
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert len(result.errors) == 1
    assert result.errors[0].pages == []
    assert "同名新建" in result.errors[0].error
    assert "concepts/git-worktree.md" in result.errors[0].error
    assert target.read_text(encoding="utf-8") == MANUAL_PAGE
    assert not (wiki / ".backups").exists()
    assert _state(wiki) == {}
    assert not (wiki / "index.md").exists()

    retry = wiki_ingest.ingest()

    assert not retry.errors
    assert "Git worktree" in target.read_text(encoding="utf-8")
    assert _state(wiki)["raw:raw/articles/git.md"].startswith("sha256:")


def test_ingest_conflict_passes_through_read_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki = tmp_path / "wiki"
    target = wiki / "concepts" / "git-worktree.md"

    def fake_chat(*args, **kwargs):
        target.mkdir(parents=True, exist_ok=True)
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert len(result.errors) == 1
    assert result.errors[0].pages == []
    assert "读取失败" in result.errors[0].error
    assert "concepts/git-worktree.md" in result.errors[0].error
    assert target.is_dir()
    assert _state(wiki) == {}
    assert not (wiki / ".backups").exists()


def test_ingest_mixed_batch_continues_after_conflict(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC.replace("Git worktree", "Git worktree conflict"),
            "b.md": DOC.replace("Git worktree", "Other topic"),
        },
    )
    wiki, target = _seed_target(tmp_path)

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            target.write_text(
                target.read_text(encoding="utf-8") + "\nA 等待期间的手工补充。\n",
                encoding="utf-8",
            )
            return _output()
        return _output(
            [{"path": "concepts/other.md", "content": OTHER_PAGE}],
            log="新增 concepts/other.md",
        )

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert [item.relative for item in result.errors] == ["raw/articles/a.md"]
    assert "A 等待期间的手工补充" in target.read_text(encoding="utf-8")
    other = wiki / "concepts" / "other.md"
    assert other.is_file()
    state = _state(wiki)
    assert "raw:raw/articles/a.md" not in state
    assert state["raw:raw/articles/b.md"].startswith("sha256:")
    assert (wiki / "index.md").is_file()


def test_ingest_sequential_same_target_does_not_false_conflict(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": DOC, "b.md": DOC.replace("Git worktree", "Git worktree B")})
    wiki = tmp_path / "wiki"
    target = wiki / "concepts" / "git-worktree.md"
    page_a = PAGE.replace("Git worktree", "Git worktree A")
    page_b = PAGE.replace("Git worktree", "Git worktree B")

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            return _output([{"path": "concepts/git-worktree.md", "content": page_a}])
        return _output([{"path": "concepts/git-worktree.md", "content": page_b}])

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert result.errors == []
    assert len(result.items) == 2
    assert all(item.pages == [target] for item in result.items)
    state = _state(wiki)
    assert state["raw:raw/articles/a.md"].startswith("sha256:")
    assert state["raw:raw/articles/b.md"].startswith("sha256:")
    assert "Git worktree B" in target.read_text(encoding="utf-8")


def test_ingest_dry_run_does_not_run_conflict_check(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应执行冲突检查")

    monkeypatch.setattr(wiki_ingest, "_detect_conflicts", boom)
    monkeypatch.setattr(wiki_ingest.api, "chat", boom)

    result = wiki_ingest.ingest(dry_run=True)

    assert result.prompt and "Raw 摄入" in result.prompt
    assert not (tmp_path / "wiki").exists()


def test_ingest_write_failure_reports_item_and_continues_then_retries(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
        },
    )
    wiki, target = _seed_target(tmp_path)
    old_target = target.read_text(encoding="utf-8")
    extra = wiki / "concepts" / "extra.md"

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            return _output(
                [
                    {"path": "concepts/git-worktree.md", "content": PAGE},
                    {"path": "concepts/extra.md", "content": OTHER_PAGE},
                ]
            )
        return _output(
            [{"path": "concepts/other.md", "content": OTHER_PAGE}],
            log="新增 concepts/other.md",
        )

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)
    original_replace = vault_mod.os.replace

    def flaky_replace(source, destination):
        if Path(destination) == extra:
            raise OSError("模拟替换失败")
        return original_replace(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky_replace)

    result = wiki_ingest.ingest()

    assert [item.relative for item in result.errors] == ["raw/articles/a.md"]
    failed = result.errors[0]
    assert failed.error.startswith("写入页面失败：")
    assert "concepts/extra.md" in failed.error
    assert "模拟替换失败" in failed.error
    assert failed.pages == []
    assert target.read_text(encoding="utf-8") == old_target
    assert "手工补充的结论" in target.read_text(encoding="utf-8")
    assert not extra.exists()
    other = wiki / "concepts" / "other.md"
    assert other.is_file()
    state = _state(wiki)
    assert "raw:raw/articles/a.md" not in state
    assert state["raw:raw/articles/b.md"].startswith("sha256:")
    log = (wiki / "log.md").read_text(encoding="utf-8")
    assert "raw/articles/a.md" not in log
    assert "raw/articles/b.md" in log
    assert (wiki / "index.md").is_file()
    assert (wiki / "map.md").is_file()

    monkeypatch.setattr(vault_mod.os, "replace", original_replace)
    retried = wiki_ingest.ingest()

    assert retried.errors == []
    assert [item.relative for item in retried.skipped] == ["raw/articles/b.md"]
    assert "多工作区" in target.read_text(encoding="utf-8")
    assert extra.is_file()
    state = _state(wiki)
    assert state["raw:raw/articles/a.md"].startswith("sha256:")
    assert state["raw:raw/articles/b.md"].startswith("sha256:")


def test_ingest_empty_raw_contract_message_and_exit_code(tmp_path, monkeypatch, capsys):
    """锁定客户端依赖的空原文文案：IngestError 文案、无 JSON、stderr 提示、退出 1。"""
    import os
    import subprocess
    import sys

    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    (tmp_path / "raw" / "articles").mkdir(parents=True, exist_ok=True)
    expected = "下没有可摄入的 Markdown（articles / clippings / notes / personal）"

    with pytest.raises(wiki_ingest.IngestError) as excinfo:
        wiki_ingest.ingest(dry_run=True)
    message = str(excinfo.value)
    assert expected in message
    assert (tmp_path / "raw").as_posix() in message

    monkeypatch.setattr(cli.sys, "argv", ["sift", "ingest", "--dry-run", "--json"])
    with pytest.raises(SystemExit) as excinfo_cli:
        cli.main()
    assert excinfo_cli.value.code == message
    captured = capsys.readouterr()
    assert captured.out == ""
    assert '"root"' not in captured.out
    assert "报错原文已写入 " in captured.err

    env = os.environ.copy()
    completed = subprocess.run(
        [sys.executable, "-m", "chatsift.cli", "ingest", "--dry-run", "--json"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 1
    assert completed.stdout == ""
    assert "没有可摄入的 Markdown（articles / clippings / notes / personal）" in completed.stderr


def test_cli_ingest_dry_run_json_contract_and_readonly(tmp_path, monkeypatch, capsys):
    """锁定 `--dry-run --json` 结构：不调模型、不写 state / 磁盘、不改 raw/ mtime。"""
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
            "README.md": DOC,
            ".hidden.md": DOC,
        },
    )
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    state_path = wiki / ".state.json"
    state_path.write_text('{"sentinel": "raw:raw/articles/a.md"}\n', encoding="utf-8")

    raw_files = sorted((tmp_path / "raw").rglob("*.md"))
    raw_before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }
    state_before = (state_path.read_bytes(), state_path.stat().st_mtime_ns)
    wiki_before = sorted(str(path.relative_to(wiki)) for path in wiki.rglob("*"))

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "ingest", "--dry-run", "--json"])
    cli.main()

    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"root", "dry_run", "pages", "items"}
    assert payload["root"] == str(wiki)
    assert payload["dry_run"] is True
    assert payload["pages"] == []
    assert [item["source"] for item in payload["items"]] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
    ]
    for item in payload["items"]:
        assert set(item) == {"source", "path", "title", "status", "pages", "log", "error"}
        assert item["path"] == str((tmp_path / "raw" / "articles" / Path(item["source"]).name).resolve())
        assert item["status"] == "new"
        assert item["pages"] == []
        assert item["log"] == ""
        assert item["error"] == ""
    assert payload["items"][0]["path"] == str((tmp_path / "raw" / "articles" / "a.md").resolve())
    assert payload["items"][1]["path"] == str((tmp_path / "raw" / "articles" / "b.md").resolve())
    assert "prompt" not in payload
    assert "prompt_chars" not in json.dumps(payload)

    raw_after = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }
    assert raw_after == raw_before
    assert (state_path.read_bytes(), state_path.stat().st_mtime_ns) == state_before
    assert sorted(str(path.relative_to(wiki)) for path in wiki.rglob("*")) == wiki_before
    assert not (tmp_path / "outputs").exists()


def test_ingest_all_write_failures_do_not_refresh_index(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
        },
    )

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            return _output([{"path": "concepts/a.md", "content": PAGE}])
        return _output([{"path": "concepts/b.md", "content": OTHER_PAGE}])

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    def fail_replace(source, destination):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault_mod.os, "replace", fail_replace)

    result = wiki_ingest.ingest()

    wiki = tmp_path / "wiki"
    assert len(result.errors) == 2
    assert all(item.pages == [] for item in result.items)
    assert all(item.error.startswith("写入页面失败：") for item in result.items)
    assert all("磁盘满" in item.error for item in result.items)
    assert result.pages == []
    assert _state(wiki) == {}
    assert not (wiki / "log.md").exists()
    assert not (wiki / "index.md").exists()
    assert not (wiki / "map.md").exists()
    assert not (wiki / "overview.md").exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_cli_ingest_reports_write_failure_in_json_and_exits_nonzero(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    def fail_replace(source, destination):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault_mod.os, "replace", fail_replace)

    args = cli.build_parser().parse_args(["ingest", "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["pages"] == []
    item = payload["items"][0]
    assert item["pages"] == []
    assert item["error"].startswith("写入页面失败：")
    assert "concepts/git-worktree.md" in item["error"]
    assert "磁盘满" in item["error"]


def test_cli_ingest_reports_write_failure_in_text_and_exits_nonzero(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    def fail_replace(source, destination):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault_mod.os, "replace", fail_replace)

    args = cli.build_parser().parse_args(["ingest"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "失败：raw/articles/git.md" in out
    assert "写入页面失败：" in out
    assert "磁盘满" in out


# ---------------------------------------------------------------- 日志隔离与延迟 state（IDEA-0025）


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


def test_ingest_single_log_failure_marks_item_and_continues_then_retries(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
        },
    )
    wiki, target = _seed_target(tmp_path)
    log = wiki / "log.md"
    old_log = "# 编译日志\n\n- 历史行\n"
    log.write_text(old_log, encoding="utf-8")

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            return _output(
                [{"path": "concepts/git-worktree.md", "content": PAGE}],
                log="A 专属日志",
            )
        return _output(
            [{"path": "concepts/other.md", "content": OTHER_PAGE}],
            log="B 专属日志",
        )

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)
    original = vault_mod.os.replace
    calls = {"count": 0}

    def flaky(source, destination):
        if Path(destination) == log and calls["count"] == 0:
            calls["count"] += 1
            raise OSError("模拟日志失败")
        return original(source, destination)

    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    result = wiki_ingest.ingest()

    assert [item.relative for item in result.errors] == ["raw/articles/a.md"]
    failed = result.errors[0]
    assert failed.error.startswith("写入日志失败：")
    assert str(log) in failed.error
    assert "模拟日志失败" in failed.error
    assert failed.pages == [target]
    assert "Git worktree" in target.read_text(encoding="utf-8")
    backups = {
        path.read_text(encoding="utf-8")
        for path in (wiki / ".backups").rglob("*.md")
    }
    assert MANUAL_PAGE in backups
    other = wiki / "concepts" / "other.md"
    assert other.is_file()
    assert result.items[1].error == ""
    state = _state(wiki)
    assert "raw:raw/articles/a.md" not in state
    assert state["raw:raw/articles/b.md"].startswith("sha256:")
    log_text = log.read_text(encoding="utf-8")
    assert log_text.startswith(old_log)
    assert "raw/articles/a.md" not in log_text
    assert "raw/articles/b.md" in log_text
    assert not _tmp_files(tmp_path)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    retried = wiki_ingest.ingest()

    assert retried.errors == []
    assert [item.relative for item in retried.skipped] == ["raw/articles/b.md"]
    state = _state(wiki)
    assert state["raw:raw/articles/a.md"].startswith("sha256:")
    assert state["raw:raw/articles/b.md"].startswith("sha256:")
    log_text = log.read_text(encoding="utf-8")
    assert log_text.startswith(old_log)
    assert "raw/articles/a.md" in log_text
    assert not _tmp_files(tmp_path)


def test_ingest_final_metadata_failure_keeps_old_metadata_state_and_retries(
    tmp_path, monkeypatch
):
    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki, target = _seed_target(tmp_path)
    old_meta = _seed_old_metadata(wiki)
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    log = wiki / "log.md"
    old_log = "# 编译日志\n\n- 历史行\n"
    log.write_text(old_log, encoding="utf-8")
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(log="本次摄入专属日志"),
    )
    original, flaky = _fail_replace_for(vault_mod, wiki / "map.md")
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_ingest.IngestError, match="模拟替换失败") as caught:
        wiki_ingest.ingest()

    message = str(caught.value)
    assert str(wiki / "map.md") in message
    for name, data in old_meta.items():
        assert (wiki / name).read_bytes() == data
    assert state.read_bytes() == old_state
    assert "Git worktree" in target.read_text(encoding="utf-8")
    backups = {
        path.read_text(encoding="utf-8")
        for path in (wiki / ".backups").rglob("*.md")
    }
    assert MANUAL_PAGE in backups
    assert log.read_text(encoding="utf-8").startswith(old_log)
    assert not _tmp_files(tmp_path)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    retried = wiki_ingest.ingest()

    assert retried.errors == []
    saved = _state(wiki)
    assert saved["old"] == "keep"
    assert saved["raw:raw/articles/git.md"].startswith("sha256:")
    for name in old_meta:
        assert (wiki / name).read_bytes() != old_meta[name]
    assert "本次摄入专属日志" in log.read_text(encoding="utf-8")
    assert not _tmp_files(tmp_path)


def test_ingest_state_failure_keeps_old_state_and_retries(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(log="本次摄入专属日志"),
    )
    original, flaky = _fail_replace_for(vault_mod, state)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_ingest.IngestError, match="模拟替换失败") as caught:
        wiki_ingest.ingest()

    assert str(state) in str(caught.value)
    assert state.read_bytes() == old_state
    assert (wiki / "index.md").is_file()
    assert "本次摄入专属日志" in (wiki / "log.md").read_text(encoding="utf-8")
    assert not _tmp_files(tmp_path)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    retried = wiki_ingest.ingest()

    assert retried.errors == []
    saved = _state(wiki)
    assert saved["old"] == "keep"
    assert saved["raw:raw/articles/git.md"].startswith("sha256:")
    assert not _tmp_files(tmp_path)


def test_cli_ingest_json_path_is_data_root_when_wiki_dir_separate(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    kb = tmp_path / "kb"
    wiki = tmp_path / "elsewhere" / "wiki"
    monkeypatch.setenv("SIFT_KB_DIR", str(kb))
    monkeypatch.setenv("SIFT_WIKI_DIR", str(wiki))
    _write_docs(kb, {"a.md": DOC})
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    args = cli.build_parser().parse_args(["ingest", "--json"])
    args.func(args)

    payload = json.loads(capsys.readouterr().out)
    assert payload["root"] == str(wiki)
    item = payload["items"][0]
    assert set(item) == {"source", "path", "title", "status", "pages", "log", "error"}
    assert item["source"] == "raw/articles/a.md"
    expected = str((kb / "raw" / "articles" / "a.md").resolve())
    assert item["path"] == expected
    assert item["path"].startswith(str(kb.resolve()))
    assert not item["path"].startswith(str(wiki.resolve()))


def test_ingest_explicit_subset_only_processes_selected(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
            "c.md": DOC.replace("Git worktree", "Third topic"),
        },
    )
    calls = []

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            calls.append("a")
            return _output([{"path": "concepts/a.md", "content": PAGE}])
        if "raw/articles/c.md" in prompt:
            calls.append("c")
            return _output([{"path": "concepts/c.md", "content": OTHER_PAGE}])
        calls.append("unexpected")
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)
    result = wiki_ingest.ingest(
        [
            tmp_path / "raw" / "articles" / "a.md",
            tmp_path / "raw" / "articles" / "c.md",
        ]
    )

    assert calls == ["a", "c"]
    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/c.md",
    ]
    state = _state(tmp_path / "wiki")
    assert set(state) == {"raw:raw/articles/a.md", "raw:raw/articles/c.md"}
    assert "raw:raw/articles/b.md" not in state
    assert (tmp_path / "wiki" / "concepts" / "a.md").is_file()
    assert (tmp_path / "wiki" / "concepts" / "c.md").is_file()
    assert not (tmp_path / "wiki" / "concepts" / "b.md").exists()


def test_ingest_missing_explicit_path_reports_item_and_continues(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC,
            "b.md": DOC.replace("Git worktree", "Other topic"),
        },
    )
    missing = tmp_path / "raw" / "articles" / "missing.md"
    calls = []

    def fake_chat(*args, **kwargs):
        prompt = args[0][0]["content"]
        if "raw/articles/a.md" in prompt:
            calls.append("a")
            return _output([{"path": "concepts/a.md", "content": PAGE}])
        calls.append("b")
        return _output([{"path": "concepts/b.md", "content": OTHER_PAGE}])

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)
    result = wiki_ingest.ingest(
        [
            tmp_path / "raw" / "articles" / "a.md",
            missing,
            tmp_path / "raw" / "articles" / "b.md",
        ]
    )

    assert calls == ["a", "b"]
    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/missing.md",
        "raw/articles/b.md",
    ]
    assert len(result.errors) == 1
    failed = result.errors[0]
    assert failed.source == missing.resolve()
    assert failed.relative == "raw/articles/missing.md"
    assert failed.status == "failed"
    assert failed.pages == []
    assert failed.error.startswith("原文不存在或已移动：")
    assert "raw/articles/missing.md" in failed.error
    state = _state(tmp_path / "wiki")
    assert set(state) == {"raw:raw/articles/a.md", "raw:raw/articles/b.md"}
    log = (tmp_path / "wiki" / "log.md").read_text(encoding="utf-8")
    assert "raw/articles/a.md" in log
    assert "raw/articles/b.md" in log
    assert "missing.md" not in log
    payload = json.loads(wiki_ingest.as_json(result))
    missing_payload = payload["items"][1]
    assert missing_payload["path"] == str(missing.resolve())
    assert missing_payload["source"] == "raw/articles/missing.md"
    assert missing_payload["pages"] == []
    assert missing_payload["error"] == failed.error


def test_ingest_non_markdown_explicit_path_reports_item_error(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    raw = tmp_path / "raw" / "articles"
    raw.mkdir(parents=True)
    note = raw / "note.txt"
    note.write_text("not markdown", encoding="utf-8")

    def boom(*args, **kwargs):
        raise AssertionError("失效显式路径不应调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)
    result = wiki_ingest.ingest([note])

    assert len(result.items) == 1
    failed = result.items[0]
    assert failed.relative == "raw/articles/note.txt"
    assert failed.status == "failed"
    assert failed.pages == []
    assert failed.error.startswith("不是 Markdown 文件：")
    assert "raw/articles/note.txt" in failed.error
    assert result.pages == []
    assert not (tmp_path / "wiki").exists()


def test_cli_ingest_all_explicit_missing_outputs_json_and_exits_one(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    (tmp_path / "raw" / "articles").mkdir(parents=True)

    def boom(*args, **kwargs):
        raise AssertionError("全部失效时不应调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)
    first = tmp_path / "raw" / "articles" / "gone-a.md"
    second = tmp_path / "raw" / "articles" / "gone-b.md"
    args = cli.build_parser().parse_args(["ingest", "--json", str(first), str(second)])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["root"] == str(tmp_path / "wiki")
    assert payload["pages"] == []
    assert [item["source"] for item in payload["items"]] == [
        "raw/articles/gone-a.md",
        "raw/articles/gone-b.md",
    ]
    assert [item["path"] for item in payload["items"]] == [
        str(first.resolve()),
        str(second.resolve()),
    ]
    for item in payload["items"]:
        assert item["status"] == "failed"
        assert item["pages"] == []
        assert item["error"].startswith("原文不存在或已移动：")
    assert not (tmp_path / "wiki").exists()


def test_ingest_no_pages_updates_state_atomically_without_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(pages=[], log="无值得沉淀的内容"),
    )

    result = wiki_ingest.ingest()

    wiki = tmp_path / "wiki"
    assert result.pages == []
    assert _state(wiki)["raw:raw/articles/git.md"].startswith("sha256:")
    for name in ("index.md", "map.md", "overview.md", "QUESTIONS.md", "TODO.md", "log.md"):
        assert not (wiki / name).exists()
    assert not _tmp_files(tmp_path)


def test_ingest_no_pages_state_failure_keeps_old_state(tmp_path, monkeypatch):
    from chatsift import vault as vault_mod

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    state = wiki / ".state.json"
    old_state = b'{"old": "keep"}\n'
    state.write_bytes(old_state)
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(pages=[], log="无值得沉淀的内容"),
    )
    original, flaky = _fail_replace_for(vault_mod, state)
    monkeypatch.setattr(vault_mod.os, "replace", flaky)

    with pytest.raises(wiki_ingest.IngestError, match="模拟替换失败") as caught:
        wiki_ingest.ingest()

    assert str(state) in str(caught.value)
    assert state.read_bytes() == old_state
    for name in ("index.md", "map.md", "overview.md", "QUESTIONS.md", "TODO.md", "log.md"):
        assert not (wiki / name).exists()
    assert not _tmp_files(tmp_path)

    monkeypatch.setattr(vault_mod.os, "replace", original)
    retried = wiki_ingest.ingest()

    assert retried.errors == []
    saved = _state(wiki)
    assert saved["old"] == "keep"
    assert saved["raw:raw/articles/git.md"].startswith("sha256:")
    assert not _tmp_files(tmp_path)


# ---------------------------------------------------------------- 读取失败隔离（IDEA-0036）


def _docs_with_bad_utf8(tmp_path):
    _write_docs(tmp_path, {"a.md": DOC})
    (tmp_path / "raw" / "articles" / "b.md").write_bytes(b"\xff\xfe\x00bad bytes")


def _patch_read_failures(monkeypatch, failures):
    """按文件名注入读取异常；failures: {name: callable(path)}。"""
    original = Path.read_text

    def fake_read_text(self, *args, **kwargs):
        if self.name in failures:
            failures[self.name](self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fake_read_text)


def test_ingest_read_failures_are_isolated_and_continue(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": DOC, "c.md": DOC.replace("Git worktree", "Other topic")})
    (tmp_path / "raw" / "articles" / "b.md").write_bytes(
        b"SECRET_BODY_MARKER\xff\xfe\x00bad bytes"
    )
    _patch_read_failures(
        monkeypatch,
        {"c.md": lambda path: (_ for _ in ()).throw(PermissionError(f"denied {path}"))},
    )
    prompts = []

    def fake_chat(*args, **kwargs):
        prompts.append(args[0][0]["content"])
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
        "raw/articles/c.md",
    ]
    a, b, c = result.items
    assert a.pages and a.error == ""
    assert b.error.startswith("原文不是有效的 UTF-8 编码：raw/articles/b.md")
    assert c.error.startswith("没有权限读取原文：raw/articles/c.md")
    for item, name in ((b, "b"), (c, "c")):
        assert item.title == name
        assert item.status == "failed"
        assert item.digest == ""
        assert item.pages == []
        assert item.log == ""
        assert item.prompt_chars == 0
        assert item.error and "\n" not in item.error
        assert len(item.error) <= wiki_ingest.MAX_READ_ERROR_CHARS
        assert "SECRET_BODY_MARKER" not in item.error
        assert str(tmp_path) not in item.error
    assert [item.relative for item in result.errors] == [
        "raw/articles/b.md",
        "raw/articles/c.md",
    ]
    assert result.pages == [tmp_path / "wiki" / "concepts" / "git-worktree.md"]
    assert result.written == [a]
    assert len(prompts) == 1
    assert "Git worktree" in prompts[0]
    assert "SECRET_BODY_MARKER" not in prompts[0]
    state = _state(tmp_path / "wiki")
    assert set(state) == {"raw:raw/articles/a.md"}
    log = (tmp_path / "wiki" / "log.md").read_text(encoding="utf-8")
    assert "raw/articles/a.md" in log
    assert "raw/articles/b.md" not in log
    assert "raw/articles/c.md" not in log


def test_read_error_classification_sanitization_and_length():
    assert wiki_ingest.MAX_READ_ERROR_CHARS == 160
    relative = "raw/articles/b.md"
    assert wiki_ingest._read_error(
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"), relative
    ).startswith(f"原文不是有效的 UTF-8 编码：{relative}")
    assert wiki_ingest._read_error(FileNotFoundError("gone"), relative).startswith(
        f"原文不存在或已移动：{relative}"
    )
    assert wiki_ingest._read_error(PermissionError("denied"), relative).startswith(
        f"没有权限读取原文：{relative}"
    )
    generic = wiki_ingest._read_error(OSError("模拟读取失败"), relative)
    assert generic.startswith(f"读取原文失败：{relative}")
    assert "模拟读取失败" in generic

    with_path = wiki_ingest._read_error(
        OSError("读取失败\n细节 /tmp/secret/绝对路径/file.md"), relative
    )
    assert "\n" not in with_path
    assert "/tmp/secret" not in with_path
    assert with_path.startswith(f"读取原文失败：{relative}")
    with_filename = wiki_ingest._read_error(
        OSError(5, "系统错误", "/tmp/secret/绝对路径/file.md"), relative
    )
    assert "/tmp/secret" not in with_filename
    assert "系统错误" in with_filename

    long_relative = "raw/articles/" + "很长的路径" * 80 + ".md"
    long_error = wiki_ingest._read_error(PermissionError("denied"), long_relative)
    assert len(long_error) <= 160
    assert long_error.endswith("…")
    assert long_error.startswith("没有权限读取原文：raw/articles/")
    long_message = wiki_ingest._read_error(OSError("错" * 300), relative)
    assert len(long_message) <= 160
    assert long_message.endswith("…")
    assert long_message.startswith("读取原文失败：raw/articles/b.md")


def test_ingest_deleted_after_scan_and_generic_oserror(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": DOC, "b.md": DOC, "c.md": DOC})
    b = tmp_path / "raw" / "articles" / "b.md"
    original_discover = wiki_ingest._discover_entries

    def discover_then_delete(paths=None, *, root=None):
        entries = original_discover(paths, root=root)
        b.unlink()
        return entries

    monkeypatch.setattr(wiki_ingest, "_discover_entries", discover_then_delete)
    _patch_read_failures(
        monkeypatch, {"c.md": lambda path: (_ for _ in ()).throw(OSError("模拟读取失败"))}
    )
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    result = wiki_ingest.ingest()

    by_name = {item.relative: item for item in result.items}
    assert by_name["raw/articles/a.md"].pages
    assert by_name["raw/articles/b.md"].error.startswith(
        "原文不存在或已移动：raw/articles/b.md"
    )
    assert by_name["raw/articles/c.md"].error.startswith(
        "读取原文失败：raw/articles/c.md：模拟读取失败"
    )
    assert set(_state(tmp_path / "wiki")) == {"raw:raw/articles/a.md"}


def test_ingest_dry_run_isolates_read_failures_and_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    (tmp_path / "raw" / "articles" / "c.md").write_text(DOC, encoding="utf-8")
    _patch_read_failures(
        monkeypatch,
        {"c.md": lambda path: (_ for _ in ()).throw(PermissionError("denied"))},
    )

    def boom(*args, **kwargs):
        raise AssertionError("dry-run 不应调模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)

    result = wiki_ingest.ingest(dry_run=True)

    assert len(result.items) == 3
    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
        "raw/articles/c.md",
    ]
    assert result.items[0].error == ""
    assert result.items[1].error.startswith("原文不是有效的 UTF-8 编码：")
    assert result.items[2].error.startswith("没有权限读取原文：")
    assert all(item.pages == [] for item in result.items)
    assert result.prompt is not None
    assert "Git worktree" in result.prompt
    assert not (tmp_path / "wiki").exists()


def test_ingest_all_read_failures_leave_no_wiki_or_state(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"b.md": DOC})

    def bad_read(path):
        raise PermissionError("denied")

    _patch_read_failures(monkeypatch, {"b.md": bad_read})

    def boom(*args, **kwargs):
        raise AssertionError("全部读取失败时不应调用模型")

    monkeypatch.setattr(wiki_ingest.api, "chat", boom)

    result = wiki_ingest.ingest()

    assert len(result.items) == 1
    assert result.items[0].error.startswith("没有权限读取原文：raw/articles/b.md")
    assert result.items[0].pages == []
    assert result.pages == []
    assert not (tmp_path / "wiki").exists()

    dry = wiki_ingest.ingest(dry_run=True)
    assert dry.prompt is None
    assert len(dry.items) == 1
    assert dry.items[0].error.startswith("没有权限读取原文：")


def test_cli_ingest_dry_run_reports_read_failures_and_exits_one(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    _patch_read_failures(
        monkeypatch,
        {"c.md": lambda path: (_ for _ in ()).throw(PermissionError("denied"))},
    )
    (tmp_path / "raw" / "articles" / "c.md").write_text(DOC, encoding="utf-8")
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("dry-run 不应调模型")),
    )
    raw_files = sorted((tmp_path / "raw").rglob("*.md"))
    raw_before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }

    args = cli.build_parser().parse_args(["ingest", "--dry-run", "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"root", "dry_run", "pages", "items"}
    assert payload["dry_run"] is True
    assert payload["pages"] == []
    assert [item["source"] for item in payload["items"]] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
        "raw/articles/c.md",
    ]
    assert payload["items"][0]["error"] == ""
    assert payload["items"][1]["error"].startswith(
        "原文不是有效的 UTF-8 编码：raw/articles/b.md"
    )
    assert payload["items"][2]["error"].startswith(
        "没有权限读取原文：raw/articles/c.md"
    )
    for item in payload["items"]:
        assert set(item) == {"source", "path", "title", "status", "pages", "log", "error"}
        assert item["pages"] == []
    assert not (tmp_path / "wiki").exists()

    args = cli.build_parser().parse_args(["ingest", "--dry-run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "将摄入 1 篇原文（dry-run，不调模型）" in out
    assert "[失败] raw/articles/b.md —" in out
    assert "[失败] raw/articles/c.md —" in out
    assert "[新增] raw/articles/a.md" in out
    assert "[新增] raw/articles/b.md" not in out
    assert not (tmp_path / "wiki").exists()
    raw_after = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }
    assert raw_after == raw_before
    assert not [p for p in tmp_path.rglob("*.tmp")]


def test_cli_ingest_all_read_failures_text_and_json_exit_one(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"b.md": DOC, "c.md": DOC})
    (tmp_path / "raw" / "articles" / "b.md").write_bytes(b"\xff\xfe\x00bad")
    _patch_read_failures(
        monkeypatch,
        {"c.md": lambda path: (_ for _ in ()).throw(PermissionError("denied"))},
    )
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应调用模型")),
    )

    args = cli.build_parser().parse_args(["ingest", "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"root", "dry_run", "pages", "items"}
    assert payload["pages"] == []
    assert len(payload["items"]) == 2
    assert all(item["error"] for item in payload["items"])
    assert not (tmp_path / "wiki").exists()

    args = cli.build_parser().parse_args(["ingest"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "失败：raw/articles/b.md —" in out
    assert "失败：raw/articles/c.md —" in out
    assert "没有可摄入内容：2 篇原文读取或处理失败" in out
    assert not (tmp_path / "wiki").exists()

    args = cli.build_parser().parse_args(["ingest", "--dry-run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "将摄入 0 篇原文（dry-run，不调模型）" in out
    assert "没有可摄入内容：2 篇原文读取或处理失败" in out


def test_cli_ingest_partial_read_failures_text_and_json_exit_one(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    args = cli.build_parser().parse_args(["ingest", "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert [item["source"] for item in payload["items"]] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
    ]
    assert payload["items"][0]["error"] == ""
    assert payload["items"][0]["pages"]
    assert payload["items"][1]["error"].startswith(
        "原文不是有效的 UTF-8 编码：raw/articles/b.md"
    )
    wiki = tmp_path / "wiki"
    assert set(_state(wiki)) == {"raw:raw/articles/a.md"}
    log = (wiki / "log.md").read_text(encoding="utf-8")
    assert "raw/articles/a.md" in log
    assert "raw/articles/b.md" not in log
    assert "没有可摄入内容" not in json.dumps(payload, ensure_ascii=False)

    args = cli.build_parser().parse_args(["ingest"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    out = capsys.readouterr().out
    assert "跳过（未变化）：raw/articles/a.md" in out
    assert "失败：raw/articles/b.md —" in out
    assert "没有可摄入内容" not in out


def test_ingest_repair_bad_file_rerun_skips_done_and_force_reruns_all(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    calls = []

    def fake_chat(*args, **kwargs):
        calls.append(args[0][0]["content"])
        return _output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    first = wiki_ingest.ingest()
    assert len(first.errors) == 1
    assert first.errors[0].relative == "raw/articles/b.md"
    assert set(_state(tmp_path / "wiki")) == {"raw:raw/articles/a.md"}
    assert len(calls) == 1

    (tmp_path / "raw" / "articles" / "b.md").write_text(
        DOC.replace("Git worktree", "Other topic"), encoding="utf-8"
    )
    calls.clear()
    second = wiki_ingest.ingest()

    assert second.errors == []
    assert [item.relative for item in second.skipped] == ["raw/articles/a.md"]
    written = _state(tmp_path / "wiki")
    assert set(written) == {"raw:raw/articles/a.md", "raw:raw/articles/b.md"}
    assert len(calls) == 1
    assert "raw/articles/b.md" in calls[0]

    calls.clear()
    forced = wiki_ingest.ingest(force=True)
    assert forced.errors == []
    assert forced.skipped == []
    assert len(calls) == 2


def test_ingest_read_failure_mixed_with_model_parse_failure(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"b.md": DOC})
    (tmp_path / "raw" / "articles" / "a.md").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: "不是 JSON")

    args = cli.build_parser().parse_args(["ingest", "--json"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert [item["source"] for item in payload["items"]] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
    ]
    assert payload["items"][0]["error"].startswith(
        "原文不是有效的 UTF-8 编码：raw/articles/a.md"
    )
    assert "JSON" in payload["items"][1]["error"]
    assert all(item["pages"] == [] for item in payload["items"])


# ---------------------------------------------------------------- P1：目录 / 大小 / 编码 / 并行 / 报告


def test_ingest_directory_traversal_failure_is_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"also.md": DOC, "ok.md": DOC.replace("Git worktree", "OK")})
    bad = tmp_path / "raw" / "articles" / "bad"
    bad.mkdir()
    (bad / "b.md").write_text(DOC, encoding="utf-8")
    real_scandir = wiki_ingest.os.scandir

    def flaky_scandir(path):
        if Path(path) == bad:
            raise PermissionError("目录不可读")
        return real_scandir(path)

    monkeypatch.setattr(wiki_ingest.os, "scandir", flaky_scandir)
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("dry-run 不应调模型")),
    )

    result = wiki_ingest.ingest(dry_run=True)

    assert [item.relative for item in result.items] == [
        "raw/articles/also.md",
        "raw/articles/bad",
        "raw/articles/ok.md",
    ]
    failed = result.items[1]
    assert failed.status == "failed"
    assert failed.pages == []
    assert failed.error.startswith("读取原文目录失败：raw/articles/bad")
    assert "目录不可读" in failed.error
    assert len(failed.error) <= wiki_ingest.MAX_READ_ERROR_CHARS
    assert result.items[0].error == ""
    assert result.items[2].error == ""
    assert result.prompt is not None
    assert not (tmp_path / "wiki").exists()
    assert not (tmp_path / "outputs").exists()


def test_ingest_size_limit_preflight_isolates_large_document(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": "hi\n", "b.md": "x" * 200})
    monkeypatch.setattr(wiki_ingest, "MAX_DOC_BYTES", 32)
    raw_before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in (tmp_path / "raw").rglob("*.md")
    }

    result = wiki_ingest.ingest(dry_run=True)

    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
    ]
    assert result.items[0].error == ""
    failed = result.items[1]
    assert failed.status == "failed"
    assert failed.pages == []
    assert failed.error.startswith("原文超过大小上限：raw/articles/b.md")
    assert "32 字节" in failed.error
    assert len(failed.error) <= wiki_ingest.MAX_READ_ERROR_CHARS
    assert result.prompt is not None
    assert "hi" in result.prompt
    assert wiki_ingest.MAX_DOC_BYTES > 0
    raw_after = {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in (tmp_path / "raw").rglob("*.md")
    }
    assert raw_after == raw_before
    assert not (tmp_path / "wiki").exists()


def test_ingest_encoding_detection_is_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    raw_file = tmp_path / "raw" / "articles" / "gbk.md"
    raw_file.parent.mkdir(parents=True)
    text = "---\ntitle: 中文标题\n---\n\n# 中文标题\n\n正文标记：编码探测。\n"
    raw_file.write_bytes(text.encode("gbk"))
    before = (raw_file.read_bytes(), raw_file.stat().st_mtime_ns)

    strict = wiki_ingest.ingest(dry_run=True)
    assert strict.errors
    assert strict.errors[0].status == "failed"
    assert strict.errors[0].error.startswith("原文不是有效的 UTF-8 编码：raw/articles/gbk.md")
    assert strict.prompt is None

    detected = wiki_ingest.ingest(dry_run=True, detect_encoding=True)
    assert detected.errors == []
    assert detected.items[0].status == "new"
    assert "编码探测" in (detected.prompt or "")
    assert "中文标题" in (detected.prompt or "")
    assert (raw_file.read_bytes(), raw_file.stat().st_mtime_ns) == before
    assert not (tmp_path / "wiki").exists()


def test_ingest_parallel_read_preserves_order_and_emits_progress(tmp_path, monkeypatch):
    import threading

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(
        tmp_path,
        {
            "a.md": DOC.replace("Git worktree", "A"),
            "b.md": DOC.replace("Git worktree", "B"),
            "c.md": DOC.replace("Git worktree", "C"),
        },
    )
    original = wiki_ingest._read_doc_safe
    barrier = threading.Barrier(3)
    thread_names = set()

    def parallel_safe(path, relative, *, detect_encoding=False):
        thread_names.add(threading.current_thread().name)
        barrier.wait(timeout=5)
        return original(path, relative, detect_encoding=detect_encoding)

    monkeypatch.setattr(wiki_ingest, "_read_doc_safe", parallel_safe)
    events = []
    result = wiki_ingest.ingest(
        dry_run=True, read_workers=3, progress=events.append
    )

    assert [item.relative for item in result.items] == [
        "raw/articles/a.md",
        "raw/articles/b.md",
        "raw/articles/c.md",
    ]
    assert all(item.error == "" for item in result.items)
    assert len(thread_names) == 3
    starts = [event for event in events if event["event"] == "read_start"]
    dones = [event for event in events if event["event"] == "read_done"]
    assert [event["index"] for event in starts] == [1, 2, 3]
    assert sorted(event["index"] for event in dones) == [1, 2, 3]
    assert all(event["total"] == 3 for event in starts + dones)
    assert all(event["ok"] is True for event in dones)
    assert events[-1] == {"event": "read_complete", "total": 3, "failed": 0}


def test_cli_ingest_progress_goes_to_stderr_not_json_stdout(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("dry-run 不应调模型")),
    )
    args = cli.build_parser().parse_args(["ingest", "--dry-run", "--json", "--progress"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert set(payload) == {"root", "dry_run", "pages", "items"}
    assert "[读取 1/2]" not in captured.out
    assert "[读取 1/2]" in captured.err
    assert "[读取失败" in captured.err
    assert "原文不是有效的 UTF-8 编码" in captured.err
    assert "[读取结束]" in captured.err


def test_ingest_failure_report_written_only_on_formal_with_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _docs_with_bad_utf8(tmp_path)
    report = tmp_path / "outputs" / "ingest-failures.md"
    raw_files = sorted((tmp_path / "raw").rglob("*.md"))
    raw_before = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }

    dry = wiki_ingest.ingest(dry_run=True)
    assert dry.report_path is None
    assert not report.exists()
    assert not (tmp_path / "outputs").exists()

    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())
    formal = wiki_ingest.ingest()
    assert formal.report_path == report
    assert formal.report_error == ""
    assert report.is_file()
    report_text = report.read_text(encoding="utf-8")
    assert "失败数：1" in report_text
    assert "raw/articles/b.md" in report_text
    assert "原文不是有效的 UTF-8 编码" in report_text
    assert "raw/articles/a.md" not in report_text
    assert not (tmp_path / "wiki" / "outputs").exists()
    raw_after = {
        path: (path.read_bytes(), path.stat().st_mtime_ns) for path in raw_files
    }
    assert raw_after == raw_before

    (tmp_path / "raw" / "articles" / "b.md").write_text(
        DOC.replace("Git worktree", "Other topic"), encoding="utf-8"
    )
    clean = wiki_ingest.ingest()
    assert clean.errors == []
    assert clean.report_path is None
    assert not report.exists()


def test_ingest_all_read_failures_writes_report_without_wiki(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": DOC})
    (tmp_path / "raw" / "articles" / "a.md").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应调用模型")),
    )

    result = wiki_ingest.ingest()

    report = tmp_path / "outputs" / "ingest-failures.md"
    assert result.errors and result.report_path == report
    assert report.is_file()
    assert "raw/articles/a.md" in report.read_text(encoding="utf-8")
    assert not (tmp_path / "wiki").exists()


def test_ingest_discovery_includes_file_symlinks_and_isolates_broken_links(
    tmp_path, monkeypatch
):
    import os

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"real.md": DOC})
    articles = tmp_path / "raw" / "articles"
    os.symlink(articles / "real.md", articles / "alias.md")
    os.symlink(articles / "missing.md", articles / "broken.md")
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())

    result = wiki_ingest.ingest(dry_run=True)

    assert [item.relative for item in result.items] == [
        "raw/articles/missing.md",
        "raw/articles/real.md",
    ]
    broken, ok = result.items
    assert broken.status == "failed"
    assert broken.error == "原文不存在或已移动：raw/articles/missing.md"
    assert ok.status == "new"
    assert ok.error == ""
    assert "多工作区" in (result.prompt or "")


def test_cli_ingest_reports_failure_report_write_error_to_stderr(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"a.md": DOC})
    (tmp_path / "raw" / "articles" / "a.md").write_bytes(b"\xff\xfe\x00bad")

    def fail_write(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(wiki_ingest, "write_text_atomic", fail_write)
    args = cli.build_parser().parse_args(["ingest"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "写入失败报告失败：磁盘满" in captured.err
    assert "失败报告：" not in captured.out
    assert not (tmp_path / "outputs" / "ingest-failures.md").exists()


# ---------------------------------------------------------------- 凭据扫描与打码

INGEST_SECRET = "sk-proj-IngestSentinelValue1234567890"


def _secret_page(page: str = PAGE) -> str:
    if "多工作区。" in page:
        return page.replace("多工作区。", f"多工作区。\n\n凭据：{INGEST_SECRET}")
    return page.replace("一家人工智能公司。", f"一家人工智能公司。\n\n凭据：{INGEST_SECRET}")


def _secret_output(pages=None, log=None):
    return _output(
        pages=pages
        if pages is not None
        else [{"path": "concepts/git-worktree.md", "content": _secret_page()}],
        log=log if log is not None else f"新增 concepts/git-worktree.md {INGEST_SECRET}",
    )


def _ingest_secret_line(text: str) -> int:
    for number, line in enumerate(text.splitlines(), 1):
        if INGEST_SECRET in line:
            return number
    raise AssertionError("secret line missing")


def test_ingest_warn_reports_pages_and_log_and_json_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC, "anthropic.md": DOC.replace("Git worktree", "Anthropic")})

    def fake_chat(messages, **kwargs):
        prompt = messages[0]["content"]
        if "raw/articles/anthropic.md" in prompt:
            return _secret_output(
                [{"path": "entities/anthropic.md", "content": _secret_page(ENTITY_PAGE)}],
                log=f"新增 entities/anthropic.md {INGEST_SECRET}",
            )
        return _secret_output()

    monkeypatch.setattr(wiki_ingest.api, "chat", fake_chat)

    result = wiki_ingest.ingest()

    wiki = tmp_path / "wiki"
    page1 = wiki / "concepts" / "git-worktree.md"
    page2 = wiki / "entities" / "anthropic.md"
    log_path = wiki / "log.md"
    assert INGEST_SECRET in page1.read_text(encoding="utf-8")
    assert INGEST_SECRET in page2.read_text(encoding="utf-8")
    assert INGEST_SECRET in log_path.read_text(encoding="utf-8")
    findings = result.secret_report.findings
    by_page = {f.target: f for f in findings if f.target != str(log_path)}
    assert set(by_page) == {str(page1), str(page2)}
    assert by_page[str(page1)].line == _ingest_secret_line(
        page1.read_text(encoding="utf-8")
    )
    assert by_page[str(page2)].line == _ingest_secret_line(
        page2.read_text(encoding="utf-8")
    )
    log_findings = [f for f in findings if f.target == str(log_path)]
    assert len(log_findings) == 2
    assert all(f.line == 1 and f.kind == "openai_key" for f in log_findings)
    assert len(result.items) == 2
    assert all(item.secret_report.findings for item in result.items)

    payload = json.loads(wiki_ingest.as_json(result))
    assert payload["secret_warnings_truncated"] is False
    assert len(payload["secret_warnings"]) == 4
    assert {
        (entry["file"], entry["kind"])
        for entry in payload["secret_warnings"]
    } == {
        (str(page1), "openai_key"),
        (str(page2), "openai_key"),
        (str(log_path), "openai_key"),
    }
    assert INGEST_SECRET not in wiki_ingest.as_json(result)
    assert INGEST_SECRET not in repr(result.secret_report)
    assert INGEST_SECRET not in repr(result.items[0].secret_report)


def test_ingest_redact_masks_pages_and_log_and_backup_keeps_old_bytes(
    tmp_path, monkeypatch
):
    from chatsift import secrets_guard

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    wiki, target = _seed_target(tmp_path)
    old_page = target.read_text(encoding="utf-8")
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _secret_output())

    result = wiki_ingest.ingest(secret_mode="redact")

    page_text = target.read_text(encoding="utf-8")
    log_text = (wiki / "log.md").read_text(encoding="utf-8")
    assert INGEST_SECRET not in page_text
    assert INGEST_SECRET not in log_text
    assert "[REDACTED:openai_key]" in page_text
    assert "[REDACTED:openai_key]" in log_text
    assert result.secret_report.redacted == 2
    assert secrets_guard.scan(page_text).findings == ()
    assert secrets_guard.scan(log_text).findings == ()
    backups = list((wiki / ".backups").rglob("git-worktree.md"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == old_page


def test_ingest_allow_skips_scan_and_default_report_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _secret_output())

    result = wiki_ingest.ingest(secret_mode="allow")

    wiki = tmp_path / "wiki"
    assert INGEST_SECRET in (wiki / "concepts" / "git-worktree.md").read_text(
        encoding="utf-8"
    )
    assert INGEST_SECRET in (wiki / "log.md").read_text(encoding="utf-8")
    assert result.secret_report.findings == ()
    payload = json.loads(wiki_ingest.as_json(result))
    assert "secret_warnings" not in payload
    assert "secret_warnings_truncated" not in payload


def test_ingest_default_result_and_item_secret_report_empty():
    result = wiki_ingest.IngestResult(root=Path("/tmp/wiki"), dry_run=False)
    assert result.secret_report.findings == ()
    item = wiki_ingest.IngestItem(source=Path("/tmp/a.md"), relative="raw/a.md", title="a", digest="x")
    assert item.secret_report.findings == ()


def test_ingest_empty_pages_still_scans_model_log_line(tmp_path, monkeypatch):
    from chatsift import secrets_guard

    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(pages=[], log=f"无值得沉淀的内容 {INGEST_SECRET}"),
    )

    result = wiki_ingest.ingest(secret_mode="redact")

    item = result.items[0]
    assert "[REDACTED:openai_key]" in item.log
    assert INGEST_SECRET not in item.log
    assert len(item.secret_report.findings) == 1
    assert item.secret_report.findings[0].target == str(tmp_path / "wiki" / "log.md")
    assert secrets_guard.scan(item.log).findings == ()


def test_ingest_dry_run_skipped_and_conflict_do_not_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _write_docs(tmp_path, {"git.md": DOC})

    def boom(*args, **kwargs):
        raise AssertionError("不应扫描")

    monkeypatch.setattr(wiki_ingest.secrets_guard, "apply_secret_mode", boom)
    dry = wiki_ingest.ingest(dry_run=True)
    assert dry.prompt
    assert dry.secret_report.findings == ()

    monkeypatch.setattr(
        wiki_ingest.secrets_guard,
        "apply_secret_mode",
        lambda text, *a, **k: (text, wiki_ingest.secrets_guard.EMPTY_REPORT),
    )
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _output())
    wiki_ingest.ingest(secret_mode="allow")

    monkeypatch.setattr(wiki_ingest.secrets_guard, "apply_secret_mode", boom)
    skipped = wiki_ingest.ingest()
    assert len(skipped.skipped) == 1
    assert skipped.secret_report.findings == ()

    # 冲突分支不扫描
    _write_docs(tmp_path, {"new.md": DOC.replace("Git worktree", "New topic")})
    monkeypatch.setattr(
        wiki_ingest.secrets_guard,
        "apply_secret_mode",
        lambda text, *a, **k: (text, wiki_ingest.secrets_guard.EMPTY_REPORT),
    )
    monkeypatch.setattr(
        wiki_ingest.api,
        "chat",
        lambda *a, **k: _output(
            [{"path": "concepts/new-topic.md", "content": PAGE.replace("Git worktree", "New topic")}]
        ),
    )
    monkeypatch.setattr(
        wiki_ingest, "_detect_conflicts", lambda *a, **k: ["concepts/new-topic.md（已修改）"]
    )
    monkeypatch.setattr(wiki_ingest.secrets_guard, "apply_secret_mode", boom)
    conflicted = wiki_ingest.ingest()
    assert conflicted.errors
    assert conflicted.secret_report.findings == ()


def test_ingest_scan_error_does_not_block_write(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    _kb(tmp_path)
    monkeypatch.setattr(wiki_ingest.api, "chat", lambda *a, **k: _secret_output())

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(wiki_ingest.secrets_guard, "scan", boom)
    result = wiki_ingest.ingest()

    wiki = tmp_path / "wiki"
    assert INGEST_SECRET in (wiki / "concepts" / "git-worktree.md").read_text(
        encoding="utf-8"
    )
    assert result.secret_report.findings == ()


def test_ingest_rejects_unknown_secret_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        wiki_ingest.ingest(secret_mode="strict")
