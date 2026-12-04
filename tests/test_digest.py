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
