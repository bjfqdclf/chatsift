"""search 模块测试：范围 / 布局 / 解析 / 排序 / 缓存 / 限额 / 只读。"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest

from chatsift import locking, search as search_mod


@pytest.fixture(autouse=True)
def _clear_search_cache():
    search_mod.clear_cache()
    yield
    search_mod.clear_cache()


def _env_keys(monkeypatch):
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)


def _knowledge(tmp_path, monkeypatch):
    _env_keys(monkeypatch)
    home = tmp_path / "home"
    monkeypatch.setenv("SIFT_HOME", str(home))
    base = home / "chatsift-knowledge"
    return base


def _write(path: Path, text: str, mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def _build_new_layout(base: Path):
    _write(
        base / "wiki" / "concepts" / "git-worktree.md",
        "---\ntitle: Git Worktree 多分支\ntype: concept\ntags: [git]\nupdated: 2026-12-05\n---\n\n"
        "## 一句话\n\n用 git worktree 同时开多个分支。\n",
    )
    _write(
        base / "wiki" / "sources" / "2026-12-01.md",
        "---\ntitle: 12 月 1 日汇总\nupdated: 2026-12-01\n---\n\n"
        "# 来源页标题\n\n每日汇总关键词 sharedterm 在这里。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "claude.md",
        "---\ntitle: Claude 会话\nupdated: 2026-12-02\n---\n\n"
        "# 会话一级标题\n\n讨论了 sharedterm 和 sessionkeyword，内容包含中文检索词。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "my-custom-source.md",
        "# 自定义来源\n\nsharedterm 自定义来源内容。\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-02.md",
        "---\nupdated: 2026-12-02\n---\n\n# 今日待办\n\n- [ ] sharedterm todo 待办关键词\n",
    )
    # 干扰项
    _write(
        base / "raw" / "sessions" / ".hidden" / "claude.md",
        "hiddenmarker",
    )
    _write(base / "raw" / "todo" / ".hidden.md", "hiddenmarker")
    _write(base / "raw" / "articles" / "2026-12-01.md", "articlemarker")
    _write(base / "raw" / "clippings" / "a.md", "articlemarker")
    _write(base / "wiki" / ".backups" / "concepts" / "old.md", "---\ntitle: 旧\n---\n\nhiddenmarker")
    _write(base / "raw" / "sessions" / "2026-12-03" / ".backups.md", "hiddenmarker")
    bad = base / "raw" / "sessions" / "2026-12-03" / "bad.md"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"\xff\xfe invalid utf8 sharedterm")
    _write(base / "raw" / "sessions" / "2026-12-03" / "skipped.txt", "sharedterm")


def test_wiki_scope_fields_and_isolation(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)

    payload = search_mod.search("git worktree", scope="wiki", limit=20)
    assert payload["query"] == "git worktree"
    assert payload["scope"] == "wiki"
    assert payload["truncated"] is False
    assert len(payload["hits"]) == 1
    hit = payload["hits"][0]
    assert set(hit) == {
        "scope",
        "path",
        "title",
        "kind",
        "source",
        "day",
        "updated",
        "score",
        "snippet",
        "projects",
    }
    assert hit["scope"] == "wiki"
    assert hit["kind"] == "concept"
    assert hit["source"] == ""
    assert hit["day"] == ""
    assert hit["updated"] == "2026-12-05"
    assert hit["path"] == str((base / "wiki" / "concepts" / "git-worktree.md").absolute())
    assert Path(hit["path"]).is_file()
    assert isinstance(hit["score"], int) and hit["score"] > 0
    assert "\n" not in hit["snippet"]
    assert len(hit["snippet"]) <= 160

    # wiki 范围不包含每日笔记
    daily_only = search_mod.search("sharedterm", scope="wiki", limit=20)
    assert daily_only["hits"] == []


def test_wiki_missing_dir_returns_empty(tmp_path, monkeypatch):
    _knowledge(tmp_path, monkeypatch)
    # 不创建 wiki 目录
    payload = search_mod.search("anything", scope="wiki")
    assert payload["hits"] == []
    assert payload["truncated"] is False


def test_wiki_root_override(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _write(base / "raw" / "todo" / "2026-12-02.md", "todo sharedterm")
    separate = tmp_path / "external-wiki"
    _write(
        separate / "concepts" / "x.md",
        "---\ntitle: 外部 Wiki\ntype: skill\nupdated: 2026-12-04\n---\n\n外部 wiki 内容 externalterm\n",
    )
    monkeypatch.setenv("SIFT_WIKI_DIR", str(separate))

    wiki = search_mod.search("externalterm", scope="wiki")
    assert len(wiki["hits"]) == 1
    assert wiki["hits"][0]["path"] == str((separate / "concepts" / "x.md").absolute())
    assert wiki["hits"][0]["kind"] == "skill"

    daily = search_mod.search("sharedterm", scope="daily")
    assert len(daily["hits"]) == 1
    assert daily["hits"][0]["kind"] == "todo"


def test_daily_scope_parses_three_kinds_and_fields(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)

    payload = search_mod.search("sharedterm", scope="daily", limit=50)
    kinds = {hit["kind"]: hit for hit in payload["hits"]}
    assert set(kinds) == {"daily-source", "session", "todo"}
    assert payload["truncated"] is False

    source = kinds["daily-source"]
    assert source["scope"] == "daily"
    assert source["day"] == "2026-12-01"
    assert source["source"] == ""
    assert source["title"] == "12 月 1 日汇总"
    assert source["updated"] == "2026-12-01"
    assert source["path"] == str((base / "wiki" / "sources" / "2026-12-01.md").absolute())

    sessions = [hit for hit in payload["hits"] if hit["kind"] == "session"]
    assert len(sessions) == 2
    claude = next(hit for hit in sessions if hit["source"] == "claude")
    assert claude["day"] == "2026-12-01"
    assert claude["title"] == "Claude 会话"
    assert claude["updated"] == "2026-12-02"
    custom = next(hit for hit in sessions if hit["source"] == "my-custom-source")
    assert custom["day"] == "2026-12-01"
    assert custom["updated"] == datetime.fromtimestamp(
        (base / "raw" / "sessions" / "2026-12-01" / "my-custom-source.md").stat().st_mtime
    ).date().isoformat()

    todo = kinds["todo"]
    assert todo["day"] == "2026-12-02"
    assert todo["source"] == ""
    assert todo["title"] == "今日待办"
    assert todo["updated"] == "2026-12-02"

    for hit in payload["hits"]:
        assert set(hit) == {
            "scope",
            "path",
            "title",
            "kind",
            "source",
            "day",
            "updated",
            "score",
            "snippet",
            "projects",
        }
        assert "\n" not in hit["snippet"]
        assert len(hit["snippet"]) <= 160


def test_daily_ignores_hidden_backup_articles_and_bad_utf8(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)

    for marker in ("hiddenmarker", "articlemarker", "invalid utf8"):
        payload = search_mod.search(marker, scope="daily", limit=50)
        assert payload["hits"] == [], marker


def test_daily_title_and_source_fallbacks_and_mtime_updated(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    session_path = _write(
        base / "raw" / "sessions" / "2026-12-06" / "custom-source.md",
        "正文没有标题 fallbackbody\n",
        mtime=1735689600,  # 2025-01-01 local date in many TZs; compute below instead
    )
    # 使用本地日期计算预期 updated，避免时区差异。
    expected_updated = datetime.fromtimestamp(session_path.stat().st_mtime).date().isoformat()
    todo_path = _write(
        base / "raw" / "todo" / "2026-12-07.md",
        "todo fallbackbody\n",
    )
    source_path = _write(
        base / "wiki" / "sources" / "2026-12-08.md",
        "source fallbackbody\n",
    )
    payload = search_mod.search("fallbackbody", scope="daily", limit=50)
    by_path = {hit["path"]: hit for hit in payload["hits"]}
    session = by_path[str(session_path.absolute())]
    assert session["title"] == "2026-12-06 custom-source"
    assert session["source"] == "custom-source"
    assert session["day"] == "2026-12-06"
    assert session["updated"] == expected_updated
    todo = by_path[str(todo_path.absolute())]
    assert todo["title"] == "2026-12-07 待办"
    assert todo["source"] == ""
    assert todo["day"] == "2026-12-07"
    source = by_path[str(source_path.absolute())]
    assert source["title"] == "2026-12-08 日汇总"
    assert source["day"] == "2026-12-08"


def test_daily_heading_title_precedence(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _write(
        base / "raw" / "todo" / "2026-12-01.md",
        "---\ntitle: 前置标题\n---\n\n# 一级标题\n\n正文含 headingbody\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-02.md",
        "---\n---\n\n# 只有一级标题\n\n正文含 headingbody\n",
    )
    payload = search_mod.search("headingbody", scope="daily", limit=50)
    by_day = {hit["day"]: hit for hit in payload["hits"]}
    assert by_day["2026-12-01"]["title"] == "前置标题"
    assert by_day["2026-12-02"]["title"] == "只有一级标题"
    # 一级标题也参与打分
    assert search_mod.search("一级标题", scope="daily")["hits"]


def test_legacy_layout_and_flat_notes(tmp_path, monkeypatch):
    _env_keys(monkeypatch)
    root = tmp_path / "vault"
    monkeypatch.setenv("SIFT_VAULT", str(root))
    flat = _write(
        root / "Daily" / "2026-12-01-codex.md",
        "# 旧扁平\n\n旧扁平关键词 legacykeyword\n",
    )
    nested = _write(
        root / "Daily" / "2026-12-02" / "claude.md",
        "# 旧嵌套\n\nlegacykeyword nested\n",
    )
    source = _write(
        root / "DailySiftWiki" / "2026-12-01.md",
        "旧来源页 legacykeyword\n",
    )
    todo = _write(
        root / "DailySiftTODO" / "2026-12-03.md",
        "旧待办 legacykeyword\n",
    )
    wiki = _write(
        root / "SiftWiki" / "concepts" / "old.md",
        "---\ntitle: 旧概念\ntype: concept\nupdated: 2026-12-01\n---\n\nlegacykeyword wiki\n",
    )
    payload = search_mod.search("legacykeyword", scope="all", limit=50)
    paths = {hit["path"]: hit for hit in payload["hits"]}
    assert str(flat.absolute()) in paths
    flat_hit = paths[str(flat.absolute())]
    assert flat_hit["day"] == "2026-12-01"
    assert flat_hit["source"] == "codex"
    assert flat_hit["kind"] == "session"
    assert paths[str(nested.absolute())]["day"] == "2026-12-02"
    assert paths[str(nested.absolute())]["source"] == "claude"
    assert paths[str(source.absolute())]["kind"] == "daily-source"
    assert paths[str(todo.absolute())]["kind"] == "todo"
    assert paths[str(wiki.absolute())]["scope"] == "wiki"
    assert paths[str(wiki.absolute())]["kind"] == "concept"


def test_flat_naming_inside_new_sessions_dir(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    flat = _write(
        base / "raw" / "sessions" / "2026-12-09-gemini.md",
        "flatnewkeyword\n",
    )
    payload = search_mod.search("flatnewkeyword", scope="daily")
    assert len(payload["hits"]) == 1
    hit = payload["hits"][0]
    assert hit["path"] == str(flat.absolute())
    assert hit["day"] == "2026-12-09"
    assert hit["source"] == "gemini"


def test_symlink_outside_and_symlink_dir_are_skipped(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside_file = _write(outside / "leak.md", "linkmarker outside")
    outside_dir_file = _write(outside / "dir" / "dirleak.md", "linkmarker outdir")
    todo = base / "raw" / "todo"
    todo.mkdir(parents=True, exist_ok=True)
    (todo / "link.md").symlink_to(outside_file)
    sessions = base / "raw" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / "linkdir").symlink_to(outside_dir_file.parent, target_is_directory=True)
    # 范围内软链允许（目标仍在目标目录内）
    inside_target = _write(base / "raw" / "todo" / "inside.md", "linkmarker inside")
    (todo / "inside-link.md").symlink_to(inside_target)

    payload = search_mod.search("linkmarker", scope="daily", limit=50)
    paths = {hit["path"] for hit in payload["hits"]}
    assert str(outside_file.absolute()) not in paths
    assert str(outside_dir_file.absolute()) not in paths
    assert str(todo / "link.md") not in paths
    assert not any("linkdir" in path for path in paths)
    assert str((todo / "inside-link.md").absolute()) in paths
    assert str((todo / "inside.md").absolute()) in paths


def test_sorting_tie_break_rules():
    hits = [
        {"scope": "daily", "path": "b", "title": "", "kind": "todo", "source": "", "day": "2026-12-01", "updated": "2026-12-01", "score": 5, "snippet": ""},
        {"scope": "daily", "path": "a", "title": "", "kind": "todo", "source": "", "day": "2026-12-01", "updated": "2026-12-01", "score": 5, "snippet": ""},
        {"scope": "wiki", "path": "c", "title": "", "kind": "concept", "source": "", "day": "", "updated": "2026-12-02", "score": 5, "snippet": ""},
        {"scope": "wiki", "path": "d", "title": "", "kind": "concept", "source": "", "day": "", "updated": "2026-12-03", "score": 10, "snippet": ""},
        {"scope": "daily", "path": "e", "title": "", "kind": "todo", "source": "", "day": "", "updated": "2026-12-04", "score": 5, "snippet": ""},
    ]
    ordered = search_mod._sort_hits(hits)
    # score 10 最前；同分 5 按 day/updated 降序：2026-12-04(e) → 12-03? d score10；12-02(c) → 12-01(a,b)
    assert [hit["path"] for hit in ordered] == ["d", "e", "c", "a", "b"]
    assert search_mod._sort_hits(list(ordered)) == ordered


def test_all_scope_union_sorted_and_limit(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)
    wiki = search_mod.search("sharedterm", scope="wiki", limit=50)
    daily = search_mod.search("sharedterm", scope="daily", limit=50)
    combined = search_mod.search("sharedterm", scope="all", limit=50)
    assert len(combined["hits"]) == len(daily["hits"])  # wiki 下无 sharedterm
    assert wiki["hits"] == []
    expected = search_mod._sort_hits(daily["hits"])
    assert [hit["path"] for hit in combined["hits"]] == [
        hit["path"] for hit in expected
    ]
    assert len({hit["path"] for hit in combined["hits"]}) == len(combined["hits"])

    limited = search_mod.search("sharedterm", scope="all", limit=2)
    assert len(limited["hits"]) == 2
    assert limited["truncated"] is True
    assert [hit["path"] for hit in limited["hits"]] == [
        hit["path"] for hit in expected[:2]
    ]

    # 同一查询的 wiki/daily 结果都出现在 all 中（无重复）
    both = search_mod.search("git", scope="all", limit=50)
    assert any(hit["scope"] == "wiki" for hit in both["hits"])
    assert len({hit["path"] for hit in both["hits"]}) == len(both["hits"])


def test_limit_clamp_blank_query_and_truncation(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)

    blank = search_mod.search("   ", scope="all", limit=500)
    assert blank == {"query": "", "scope": "all", "hits": [], "truncated": False}

    clamped = search_mod.search("sharedterm", scope="daily", limit=0)
    assert len(clamped["hits"]) == 1
    assert clamped["truncated"] is True

    huge = search_mod.search("sharedterm", scope="daily", limit=999)
    assert len(huge["hits"]) <= search_mod.MAX_LIMIT

    with pytest.raises(ValueError):
        search_mod.search("x", scope="bad")


def test_cache_reuse_mutation_delete_add_and_bad_result_not_cached(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    doc = _write(base / "raw" / "todo" / "2026-12-01.md", "cachekeyword 原始内容")
    other = _write(base / "raw" / "sessions" / "2026-12-01" / "claude.md", "cachekeyword 会话")

    original = search_mod._read_text_prefix
    reads: list[str] = []

    def counting(path, *, truncated):
        reads.append(str(path.absolute()))
        return original(path, truncated=truncated)

    monkeypatch.setattr(search_mod, "_read_text_prefix", counting)

    first = search_mod.search("cachekeyword", scope="daily")
    assert len(first["hits"]) == 2
    assert len(reads) == 2

    second = search_mod.search("cachekeyword", scope="daily")
    assert [hit["path"] for hit in second["hits"]] == [
        hit["path"] for hit in first["hits"]
    ]
    assert len(reads) == 2  # 无变化不重读

    # 修改：大小变化 → 只重读该文件，并能命中新关键词
    doc.write_text("newcachekeyword 修改后的内容更长一些", encoding="utf-8")
    updated = search_mod.search("newcachekeyword", scope="daily")
    assert len(updated["hits"]) == 1
    assert updated["hits"][0]["path"] == str(doc.absolute())
    assert len(reads) == 3  # 只重读变化的文件，未变化文件仍缓存

    # 删除后剔除，不再出现，也不应重读（其他未变文件仍缓存）
    doc.unlink()
    before = len(reads)
    after_delete = search_mod.search("newcachekeyword", scope="daily")
    assert after_delete["hits"] == []
    assert str(doc.absolute()) not in search_mod._CACHE
    assert len(reads) == before

    # 新增文件可搜到
    added = _write(base / "raw" / "todo" / "2026-12-02.md", "addedkeyword 新增")
    added_result = search_mod.search("addedkeyword", scope="daily")
    assert [hit["path"] for hit in added_result["hits"]] == [str(added.absolute())]
    assert len(reads) == before + 1

    # 读取失败不缓存坏结果：同一 stat 下恢复后下次可搜到
    failing = _write(base / "raw" / "todo" / "2026-12-03.md", "recoverkeyword")
    real = search_mod._read_text_prefix

    def fail_once(path, *, truncated):
        if Path(path) == failing:
            raise OSError("simulated")
        return real(path, truncated=truncated)

    monkeypatch.setattr(search_mod, "_read_text_prefix", fail_once)
    assert search_mod.search("recoverkeyword", scope="daily")["hits"] == []
    assert str(failing.absolute()) not in search_mod._CACHE
    monkeypatch.setattr(search_mod, "_read_text_prefix", real)
    assert len(search_mod.search("recoverkeyword", scope="daily")["hits"]) == 1
    assert other.is_file()


def test_file_size_limit_truncates_and_utf8_boundary_safe(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    monkeypatch.setattr(search_mod, "MAX_FILE_BYTES", 64)
    big = _write(
        base / "raw" / "todo" / "2026-12-01.md",
        "prefixkeyword " + "填充内容" * 40 + " tailkeyword\n",
    )
    payload = search_mod.search("prefixkeyword", scope="daily")
    assert len(payload["hits"]) == 1
    assert payload["truncated"] is True
    assert search_mod.search("tailkeyword", scope="daily")["hits"] == []
    assert big.stat().st_size > 64

    # 截断位置落在多字节字符中间也应安全解码
    boundary = tmp_path / "boundary.md"
    boundary.write_bytes("abcd中文更多".encode("utf-8"))
    monkeypatch.setattr(search_mod, "MAX_FILE_BYTES", 5)
    text = search_mod._read_text_prefix(boundary, truncated=True)
    assert text == "abcd"
    assert len(text.encode("utf-8")) <= 5

    # 非 UTF-8 文件返回 None，不崩溃
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"abc\xff\xfe")
    assert search_mod._load_daily_doc(
        bad,
        absolute=str(bad.absolute()),
        relative="bad.md",
        category="todo",
        mtime_seconds=bad.stat().st_mtime,
        truncated=False,
    ) is None


def test_daily_file_count_limit_newest_first(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    monkeypatch.setattr(search_mod, "MAX_DAILY_FILES", 2)
    files = []
    for index, stamp in enumerate([100, 200, 300], start=1):
        path = _write(
            base / "raw" / "todo" / f"2026-12-0{index}.md",
            f"countkeyword file{index}",
            mtime=stamp,
        )
        files.append(path)
    original = search_mod._read_text_prefix
    reads: list[str] = []

    def counting(path, *, truncated):
        reads.append(str(path.absolute()))
        return original(path, truncated=truncated)

    monkeypatch.setattr(search_mod, "_read_text_prefix", counting)
    payload = search_mod.search("countkeyword", scope="daily", limit=50)
    assert payload["truncated"] is True
    hit_paths = {hit["path"] for hit in payload["hits"]}
    assert hit_paths == {str(files[1].absolute()), str(files[2].absolute())}
    assert len(reads) == 2
    assert str(files[0].absolute()) not in reads


def test_readonly_no_files_changed_and_search_works_while_locked(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)

    def snapshot(root: Path):
        result = []
        for path in sorted(root.rglob("*")):
            try:
                stat = path.lstat()
            except OSError:
                continue
            result.append((str(path.relative_to(root)), stat.st_mtime_ns, stat.st_size, stat.st_mode))
        return result

    before = snapshot(base)
    with locking.operation_lock(tmp_path / "lock") as acquired:
        assert acquired is True
        payload = search_mod.search("sharedterm", scope="all", limit=50)
        assert payload["hits"]
        assert search_mod.render_text(payload)
    after = snapshot(base)
    assert before == after


def test_search_never_calls_model_agent_subprocess_or_network(tmp_path, monkeypatch):
    """搜索必须是纯本地词法检索：不调用模型 / agent / 子进程 / 网络。"""
    import socket
    import subprocess
    import urllib.request

    from chatsift import api, summarize

    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)
    calls: list[str] = []

    def forbidden(label):
        def _fail(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"search must not call {label}")

        return _fail

    monkeypatch.setattr(summarize, "summarize", forbidden("summarize"))
    monkeypatch.setattr(api, "chat", forbidden("api.chat"))
    monkeypatch.setattr(api, "list_models", forbidden("api.list_models"))
    monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess.Popen"))
    monkeypatch.setattr(subprocess, "run", forbidden("subprocess.run"))
    monkeypatch.setattr(socket.socket, "connect", forbidden("socket.connect"))
    monkeypatch.setattr(urllib.request, "urlopen", forbidden("urllib.urlopen"))

    with locking.operation_lock():
        payload = search_mod.search("git worktree", scope="all", limit=50)
        assert payload["hits"]
        assert search_mod.render_text(payload)

    assert calls == []


def test_render_text_outputs_header_rows_and_no_result(tmp_path, monkeypatch, capsys):
    base = _knowledge(tmp_path, monkeypatch)
    _build_new_layout(base)
    monkeypatch.setenv("NO_COLOR", "1")
    payload = search_mod.search("git worktree", scope="wiki")
    text = search_mod.render_text(payload)
    assert "找到 1 条（范围：Wiki）" in text
    assert "[概念] Git Worktree 多分支 · 2026-12-05 ·" in text
    assert "git worktree" in text
    assert "\x1b[" not in text
    capsys.readouterr()

    empty = search_mod.search("不存在的词zzz", scope="all")
    text = search_mod.render_text(empty)
    assert "没有找到与「不存在的词zzz」相关的内容。" in text
    assert "\x1b[" not in text


def _project_layout(base: Path):
    _write(
        base / "wiki" / "concepts" / "wiki-chat.md",
        "---\ntitle: ChatSift Wiki\ntype: concept\nprojects:\n  - ChatSift\nupdated: 2026-12-05\n---\n\n"
        "sharedproject wiki 内容。\n",
    )
    _write(
        base / "wiki" / "concepts" / "wiki-box.md",
        "---\ntitle: CollectBox Wiki\ntype: concept\nprojects:\n  - CollectBox\nupdated: 2026-12-05\n---\n\n"
        "sharedproject wiki 内容。\n",
    )
    _write(
        base / "wiki" / "concepts" / "wiki-none.md",
        "---\ntitle: 无项目 Wiki\ntype: concept\nupdated: 2026-12-05\n---\n\n"
        "sharedproject wiki 内容。\n",
    )
    _write(
        base / "wiki" / "sources" / "2026-12-01.md",
        "---\ntitle: 12 月 1 日汇总\nprojects: [无]\nupdated: 2026-12-01\n---\n\n"
        "sharedproject 日汇总。\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-02.md",
        "---\nprojects:\n  - ChatSift\nupdated: 2026-12-02\n---\n\n"
        "# 今日待办\n\nsharedproject 待办。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "claude.md",
        "---\ntitle: Claude 会话\nprojects: [CollectBox]\nupdated: 2026-12-02\n---\n\n"
        "sharedproject 会话。\n",
    )


def test_projects_filter_all_scopes_meta_and_limit(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _project_layout(base)

    unfiltered = search_mod.search("sharedproject", scope="all", limit=50)
    assert set(unfiltered) == {"query", "scope", "hits", "truncated"}
    by_path = {Path(hit["path"]).name: hit for hit in unfiltered["hits"]}
    assert by_path["wiki-chat.md"]["projects"] == ["ChatSift"]
    assert by_path["wiki-box.md"]["projects"] == ["CollectBox"]
    assert by_path["wiki-none.md"]["projects"] == []
    assert by_path["2026-12-02.md"]["projects"] == ["ChatSift"]
    source_hits = [
        hit
        for hit in unfiltered["hits"]
        if hit["kind"] == "daily-source"
    ]
    assert len(source_hits) == 1 and source_hits[0]["projects"] == []
    session_hits = [hit for hit in unfiltered["hits"] if hit["kind"] == "session"]
    assert len(session_hits) == 1 and session_hits[0]["projects"] == ["CollectBox"]

    payload, meta = search_mod.search_detailed(
        "sharedproject", scope="all", limit=50, project="chatsift"
    )
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert {hit["kind"] for hit in payload["hits"]} == {"concept", "todo"}
    assert all(hit["projects"] == ["ChatSift"] for hit in payload["hits"])
    assert meta == {"wiki_searched": True, "wiki_hits": 1, "daily_hits": 1}

    wiki_only = search_mod.search("sharedproject", scope="wiki", project="CHATSIFT")
    assert [Path(hit["path"]).name for hit in wiki_only["hits"]] == ["wiki-chat.md"]
    assert wiki_only["hits"][0]["projects"] == ["ChatSift"]
    daily_only = search_mod.search("sharedproject", scope="daily", project="collectbox")
    assert [Path(hit["path"]).name for hit in daily_only["hits"]] == ["claude.md"]
    assert daily_only["hits"][0]["projects"] == ["CollectBox"]

    missing, missing_meta = search_mod.search_detailed(
        "sharedproject", scope="all", limit=1, project="不存在"
    )
    assert missing["hits"] == []
    assert missing["truncated"] is False
    assert missing_meta == {"wiki_searched": True, "wiki_hits": 0, "daily_hits": 0}

    # 占位词 / 空白项目在库层按未过滤处理
    for neutral in ("", "  ", "无", "none", "n/a"):
        neutral_payload = search_mod.search("sharedproject", scope="all", limit=50, project=neutral)
        assert len(neutral_payload["hits"]) == len(unfiltered["hits"])
    assert search_mod.search("   ", project="ChatSift") == {
        "query": "",
        "scope": "all",
        "hits": [],
        "truncated": False,
    }


def test_projects_filter_before_limit_truncation_and_cache_refresh(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    for index in range(3):
        _write(
            base / "wiki" / "concepts" / f"hot-{index}.md",
            f"---\ntitle: 热门 filterword {index}\ntype: concept\nprojects: [Other]\n"
            "updated: 2026-12-05\n---\n\nfilterword filterword\n",
        )
    _write(
        base / "wiki" / "concepts" / "target.md",
        "---\ntitle: 目标\ntype: concept\nprojects: [ChatSift]\nupdated: 2026-12-01\n---\n\n"
        "filterword\n",
    )
    top = search_mod.search("filterword", scope="wiki", limit=1)
    assert top["truncated"] is True
    assert Path(top["hits"][0]["path"]).name != "target.md"
    filtered = search_mod.search("filterword", scope="wiki", limit=1, project="ChatSift")
    assert [Path(hit["path"]).name for hit in filtered["hits"]] == ["target.md"]
    assert filtered["truncated"] is False
    # 仅剩 2 条过滤后候选而 limit=1 才标记 truncated
    _write(
        base / "wiki" / "concepts" / "target-2.md",
        "---\ntitle: 目标二\ntype: concept\nprojects: [ChatSift]\nupdated: 2026-12-02\n---\n\n"
        "filterword\n",
    )
    truncated = search_mod.search("filterword", scope="wiki", limit=1, project="ChatSift")
    assert len(truncated["hits"]) == 1 and truncated["truncated"] is True

    # 每日文档项目随 (mtime_ns, size) 缓存刷新
    todo = _write(
        base / "raw" / "todo" / "2026-12-03.md",
        "---\nprojects: [ChatSift]\n---\n\ncacheproj 待办\n",
    )
    first = search_mod.search("cacheproj", scope="daily", project="ChatSift")
    assert len(first["hits"]) == 1 and first["hits"][0]["projects"] == ["ChatSift"]
    assert search_mod.search("cacheproj", scope="daily", project="CollectBox")["hits"] == []
    todo.write_text(
        "---\nprojects: [CollectBox]\n---\n\ncacheproj 待办内容变长了\n", encoding="utf-8"
    )
    assert search_mod.search("cacheproj", scope="daily", project="ChatSift")["hits"] == []
    changed = search_mod.search("cacheproj", scope="daily", project="CollectBox")
    assert len(changed["hits"]) == 1 and changed["hits"][0]["projects"] == ["CollectBox"]

    # SIFT_WIKI_DIR 覆盖下过滤仍生效
    separate = tmp_path / "external-wiki"
    _write(
        separate / "concepts" / "ext.md",
        "---\ntitle: 外部页\ntype: skill\nprojects: [ChatSift]\n---\n\nexternalproj\n",
    )
    monkeypatch.setenv("SIFT_WIKI_DIR", str(separate))
    search_mod.clear_cache()
    override = search_mod.search("externalproj", scope="wiki", project="chatsift")
    assert [Path(hit["path"]).name for hit in override["hits"]] == ["ext.md"]


def test_render_text_shows_projects_only_when_nonempty(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _project_layout(base)
    monkeypatch.setenv("NO_COLOR", "1")
    payload = search_mod.search("sharedproject", scope="wiki", limit=50)
    text = search_mod.render_text(payload)
    assert "项目：ChatSift" in text
    assert "项目：CollectBox" in text
    no_project = search_mod.search("sharedproject", scope="wiki", project="无", limit=50)
    assert no_project["hits"]
    none_line = next(line for line in text.splitlines() if "wiki-none.md" in line)
    assert "项目：" not in none_line


# ---------------------------------------------------------------------------
# IDEA-0035：日期 / 来源 / 类型过滤（FR-01～FR-04、FR-11）
# ---------------------------------------------------------------------------


def _facet_layout(base: Path):
    _write(
        base / "wiki" / "concepts" / "concept-a.md",
        "---\ntitle: 概念 A\ntype: concept\nupdated: 2026-11-30\n---\n\nfacetword 概念旧页。\n",
    )
    _write(
        base / "wiki" / "concepts" / "concept-b.md",
        "---\ntitle: 概念 B\ntype: concept\nupdated: 2026-12-01\n---\n\nfacetword facetword 概念边界页。\n",
    )
    _write(
        base / "wiki" / "entities" / "entity-c.md",
        "---\ntitle: 实体 C\ntype: entity\nupdated: 2026-12-05\n---\n\nfacetword 实体。\n",
    )
    _write(
        base / "wiki" / "skills" / "skill-d.md",
        "---\ntitle: 技能 D\ntype: skill\nupdated: 2026-12-05\n---\n\nfacetword 技能。\n",
    )
    _write(
        base / "wiki" / "synthesis" / "synth-e.md",
        "---\ntitle: 合成 E\ntype: synthesis\nupdated: 2026-12-05\n---\n\nfacetword 合成。\n",
    )
    _write(
        base / "wiki" / "concepts" / "bad-updated.md",
        "---\ntitle: 坏日期\ntype: concept\nupdated: not-a-date\n---\n\nfacetword 坏日期页。\n",
    )
    _write(
        base / "wiki" / "concepts" / "missing-updated.md",
        "---\ntitle: 缺日期\ntype: concept\n---\n\nfacetword 缺日期页。\n",
    )
    _write(
        base / "wiki" / "sources" / "2026-12-01.md",
        "---\ntitle: 12 月 1 日汇总\nupdated: 2026-12-01\n---\n\nfacetword 日汇总。\n",
    )
    # 12-01 codex 的 updated 故意设成 12-20，验证日期过滤只看 day 不看 updated。
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "codex.md",
        "---\ntitle: Codex 12-01\nupdated: 2026-12-20\n---\n\nfacetword codex 会话。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-02" / "codex.md",
        "---\ntitle: Codex 12-02\nupdated: 2026-12-02\n---\n\nfacetword codex 会话。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-03" / "claude.md",
        "---\ntitle: Claude 12-03\nupdated: 2026-12-03\n---\n\nfacetword claude 会话。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-02" / "my-custom-source.md",
        "# 自定义来源\n\nfacetword 自定义来源。\n",
    )
    _write(
        base / "raw" / "sessions" / "undated" / "codex.md",
        "# 无日期目录\n\nfacetword 无日期会话。\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-03.md",
        "---\nupdated: 2026-12-03\n---\n\n# 今日待办\n\nfacetword 待办。\n",
    )


def _hit_names(payload):
    return {Path(hit["path"]).name for hit in payload["hits"]}


def test_date_filter_bounds_single_sided_scope_all_and_invalid(tmp_path, monkeypatch):
    from datetime import date

    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)

    both = search_mod.search(
        "facetword", scope="all", limit=50,
        date_from="2026-12-01", date_to="2026-12-01",
    )
    assert set(both) == {"query", "scope", "hits", "truncated"}
    # 闭区间只含 12-01：Wiki 按 updated，每日按 day；坏/缺 updated 被排除
    assert _hit_names(both) == {"concept-b.md", "2026-12-01.md", "codex.md"}
    # updated 为 12-20 的 codex 会话按 day=12-01 命中
    codex_1201 = next(h for h in both["hits"] if h["path"].endswith("2026-12-01/codex.md"))
    assert codex_1201["day"] == "2026-12-01"
    assert codex_1201["updated"] == "2026-12-20"

    only_from = search_mod.search(
        "facetword", scope="all", limit=50, date_from="2026-12-02"
    )
    assert all(
        (hit["updated"] if hit["scope"] == "wiki" else hit["day"]) >= "2026-12-02"
        for hit in only_from["hits"]
    )
    assert "2026-12-01.md" not in _hit_names(only_from)
    assert "concept-b.md" not in _hit_names(only_from)

    only_to = search_mod.search(
        "facetword", scope="all", limit=50, date_to="2026-12-01"
    )
    assert all(
        (hit["updated"] if hit["scope"] == "wiki" else hit["day"]) <= "2026-12-01"
        for hit in only_to["hits"]
    )
    assert "concept-a.md" in _hit_names(only_to)
    assert "bad-updated.md" not in _hit_names(only_to)
    assert "missing-updated.md" not in _hit_names(only_to)

    # 无日期过滤时坏 / 缺 updated 页面仍可命中
    unfiltered = search_mod.search("facetword", scope="wiki", limit=50)
    assert "bad-updated.md" in _hit_names(unfiltered)
    assert "missing-updated.md" in _hit_names(unfiltered)
    # 无日期过滤时无日期目录会话仍可命中；启用日期过滤则排除
    unfiltered_daily = search_mod.search("facetword", scope="daily", limit=50)
    assert "codex.md" in _hit_names(unfiltered_daily)
    dated_daily = search_mod.search(
        "facetword", scope="daily", limit=50, date_from="2026-12-01"
    )
    assert all(hit["day"] for hit in dated_daily["hits"])
    assert not any(hit["day"] == "" for hit in dated_daily["hits"])

    # 接受 date 对象
    obj = search_mod.search(
        "facetword", scope="wiki", limit=50,
        date_from=date(2026, 12, 1), date_to=date(2026, 12, 1),
    )
    assert _hit_names(obj) == {"concept-b.md"}

    for kwargs in (
        {"date_from": "2026-2-1"},
        {"date_to": "2026-02-30"},
        {"date_from": "bad"},
        {"date_from": "2026-12-02", "date_to": "2026-12-01"},
    ):
        with pytest.raises(ValueError):
            search_mod.search("facetword", **kwargs)

    # 空白查询带过滤仍返回原空结构，不报错
    assert search_mod.search("   ", date_from="2026-12-01", kind="todo") == {
        "query": "",
        "scope": "all",
        "hits": [],
        "truncated": False,
    }


def test_source_filter_sessions_only_case_trim_unknown_and_wiki(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)

    unfiltered = search_mod.search("facetword", scope="all", limit=50)
    codex = search_mod.search("facetword", scope="all", limit=50, source="codex")
    assert codex["hits"]
    assert all(hit["kind"] == "session" and hit["source"] == "codex" for hit in codex["hits"])
    assert {hit["day"] for hit in codex["hits"]} == {"", "2026-12-01", "2026-12-02"}
    # 空白与大小写差异视为匹配
    assert search_mod.search("facetword", scope="all", limit=50, source="  CODEX ")["hits"] == codex["hits"]

    claude = search_mod.search("facetword", scope="all", limit=50, source="claude")
    assert [hit["title"] for hit in claude["hits"]] == ["Claude 12-03"]
    assert all(hit["scope"] == "daily" for hit in claude["hits"])

    custom = search_mod.search("facetword", scope="daily", limit=50, source="my-custom-source")
    assert _hit_names(custom) == {"my-custom-source.md"}

    unknown = search_mod.search("facetword", scope="all", limit=50, source="unknown")
    assert unknown["hits"] == []
    assert unknown["truncated"] is False

    wiki = search_mod.search("facetword", scope="wiki", limit=50, source="claude")
    assert wiki["hits"] == [] and wiki["truncated"] is False

    # 空 / 纯空白库参数视为未过滤
    for neutral in ("", "   ", None):
        assert len(search_mod.search("facetword", scope="all", limit=50, source=neutral)["hits"]) == len(
            unfiltered["hits"]
        )


def test_kind_filter_canonical_aliases_and_validation(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)

    unfiltered = search_mod.search("facetword", scope="all", limit=50)
    for kind in search_mod.SEARCH_KINDS:
        payload = search_mod.search("facetword", scope="all", limit=50, kind=kind)
        assert payload["hits"], kind
        assert all(hit["kind"] == kind for hit in payload["hits"]), kind

    todo = search_mod.search("facetword", scope="all", limit=50, kind="TODO")
    assert {hit["kind"] for hit in todo["hits"]} == {"todo"}
    assert _hit_names(todo) == {"2026-12-03.md"}

    concept = search_mod.search("facetword", scope="all", limit=50, kind="concept")
    assert search_mod.search("facetword", scope="all", limit=50, kind="概念")["hits"] == concept["hits"]
    assert search_mod.search("facetword", scope="all", limit=50, kind="concepts")["hits"] == concept["hits"]
    assert "concept-a.md" in _hit_names(concept)

    assert search_mod.search("facetword", scope="wiki", limit=50, kind="todo")["hits"] == []

    for bogus in ("bogus", "other", "未知"):
        with pytest.raises(ValueError, match=bogus):
            search_mod.search("facetword", kind=bogus)

    # 空 / 纯空白库参数视为未过滤
    for neutral in ("", "   ", None):
        assert len(search_mod.search("facetword", scope="all", limit=50, kind=neutral)["hits"]) == len(
            unfiltered["hits"]
        )


def test_filters_combine_and_project_before_limit_and_meta(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    # 高分干扰项：3 条日期新但来源不对 / 来源对但类型不对，均带 ChatSift 项目或日期错位
    for index in range(3):
        _write(
            base / "raw" / "sessions" / "2026-12-03" / f"claude-{index}.md",
            f"---\ntitle: 干扰 {index}\nprojects: [ChatSift]\n---\n\ncomboword comboword comboword\n",
        )
    _write(
        base / "raw" / "todo" / "2026-12-02.md",
        "---\nprojects: [ChatSift]\n---\n\ncomboword 目标待办\n",
    )
    target = _write(
        base / "raw" / "sessions" / "2026-12-02" / "codex.md",
        "---\ntitle: 目标\nprojects: [ChatSift]\n---\n\ncomboword\n",
    )
    # 同条件但不同项目的目标，用于 exclude_projects 组合
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "codex.md",
        "---\ntitle: 别的项目\nprojects: [CollectBox]\n---\n\ncomboword comboword\n",
    )

    unfiltered = search_mod.search("comboword", scope="all", limit=50)
    assert len(unfiltered["hits"]) == 6

    payload, meta = search_mod.search_detailed(
        "comboword",
        scope="all",
        limit=1,
        project="ChatSift",
        source="codex",
        kind="session",
        date_from="2026-12-01",
        date_to="2026-12-03",
    )
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert [hit["path"] for hit in payload["hits"]] == [str(target.absolute())]
    assert payload["truncated"] is False
    assert meta == {"wiki_searched": True, "wiki_hits": 0, "daily_hits": 1}

    # 再加一条同时满足条件的命中：过滤后候选 > limit 才 truncated
    second = _write(
        base / "raw" / "sessions" / "2026-12-03" / "codex.md",
        "---\ntitle: 目标二\nprojects: [ChatSift]\n---\n\ncomboword\n",
    )
    assert second.is_file()
    truncated, meta2 = search_mod.search_detailed(
        "comboword",
        scope="all",
        limit=1,
        project="ChatSift",
        source="codex",
        kind="session",
        date_from="2026-12-01",
        date_to="2026-12-03",
    )
    assert truncated["truncated"] is True
    assert meta2["daily_hits"] == 2
    assert len(truncated["hits"]) == 1

    excluded = search_mod.search(
        "comboword",
        scope="all",
        limit=50,
        project="ChatSift",
        exclude_projects="ChatSift",
        source="codex",
        kind="session",
        date_from="2026-12-01",
        date_to="2026-12-03",
    )
    assert excluded["hits"] == []
    assert excluded["truncated"] is False

    # 无匹配组合返回空且不误截断
    none = search_mod.search(
        "comboword", scope="wiki", limit=1, source="codex", date_from="2026-12-01"
    )
    assert none["hits"] == [] and none["truncated"] is False


def test_filtered_search_readonly_and_no_model_calls(tmp_path, monkeypatch):
    import socket
    import subprocess
    import urllib.request

    from chatsift import api, summarize

    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)
    calls: list[str] = []

    def forbidden(label):
        def _fail(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"search must not call {label}")

        return _fail

    monkeypatch.setattr(summarize, "summarize", forbidden("summarize"))
    monkeypatch.setattr(api, "chat", forbidden("api.chat"))
    monkeypatch.setattr(api, "list_models", forbidden("api.list_models"))
    monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess.Popen"))
    monkeypatch.setattr(subprocess, "run", forbidden("subprocess.run"))
    monkeypatch.setattr(socket.socket, "connect", forbidden("socket.connect"))
    monkeypatch.setattr(urllib.request, "urlopen", forbidden("urllib.urlopen"))

    def snapshot(root: Path):
        return [
            (str(p.relative_to(root)), p.read_bytes())
            for p in sorted(root.rglob("*"))
            if p.is_file()
        ]

    before = snapshot(base)
    payload = search_mod.search(
        "facetword",
        scope="all",
        limit=50,
        date_from="2026-12-01",
        date_to="2026-12-03",
        source="codex",
        kind="session",
    )
    assert payload["hits"]
    assert search_mod.render_text(payload)
    assert snapshot(base) == before
    assert calls == []


def test_multi_source_and_kind_or_with_exclusions(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)

    # 来源多值 OR：codex + claude 会话合并，不含其他来源
    both_sources = search_mod.search(
        "facetword", scope="all", limit=50, source=["codex", "  CLAUDE ", "codex"]
    )
    assert {hit["source"] for hit in both_sources["hits"]} == {"codex", "claude"}
    assert all(hit["kind"] == "session" for hit in both_sources["hits"])
    codex_only = search_mod.search("facetword", scope="all", limit=50, source="codex")
    assert len(both_sources["hits"]) > len(codex_only["hits"])

    # 排除来源：只排除对应会话，不影响无来源的 Wiki / 日汇总 / 待办
    excluded = search_mod.search(
        "facetword", scope="all", limit=50, exclude_source=["CODEX", "claude"]
    )
    assert all(
        not (hit["kind"] == "session" and hit["source"] in {"codex", "claude"})
        for hit in excluded["hits"]
    )
    kinds = {hit["kind"] for hit in excluded["hits"]}
    assert {"concept", "todo", "daily-source", "session"} <= kinds
    assert any(hit["source"] == "my-custom-source" for hit in excluded["hits"])

    # 类型多值 OR
    kinds_payload = search_mod.search(
        "facetword", scope="all", limit=50, kind=["concept", "TODO"]
    )
    assert {hit["kind"] for hit in kinds_payload["hits"]} == {"concept", "todo"}

    # 排除类型
    no_wiki = search_mod.search(
        "facetword", scope="all", limit=50,
        exclude_kind=["concept", "entity", "skill", "synthesis"],
    )
    assert {hit["kind"] for hit in no_wiki["hits"]} <= {
        "session", "todo", "daily-source"
    }
    assert "concept-b.md" not in _hit_names(no_wiki)

    # 包含 + 排除与项目 / 日期仍为 AND，且在 limit 前生效
    combined = search_mod.search(
        "facetword", scope="all", limit=50,
        source=["codex", "claude"],
        exclude_source="claude",
        exclude_kind="todo",
        date_from="2026-12-01", date_to="2026-12-02",
    )
    assert {hit["source"] for hit in combined["hits"]} == {"codex"}
    assert all(
        "2026-12-01" <= hit["day"] <= "2026-12-02" for hit in combined["hits"]
    )
    # 排除来源与包含来源同时命中同一来源时为空
    conflict = search_mod.search(
        "facetword", scope="all", limit=50, source="codex", exclude_source="codex"
    )
    assert conflict["hits"] == []

    # Wiki 侧多值 / 排除 kind 同样在 limit 前生效
    wiki_kinds = search_mod.search(
        "facetword", scope="wiki", limit=50,
        kind=["concept", "skill"], exclude_kind="concept",
    )
    assert {hit["kind"] for hit in wiki_kinds["hits"]} == {"skill"}
    wiki_limit, meta = search_mod.search_detailed(
        "facetword", scope="wiki", limit=1,
        kind=["concept", "entity"], exclude_kind="concept",
    )
    assert wiki_limit["hits"][0]["kind"] == "entity"
    assert wiki_limit["truncated"] is False

    # 旧单值非法值仍报错；多值里出现非法值也报错
    with pytest.raises(ValueError):
        search_mod.search("facetword", kind=["concept", "bogus"])
    with pytest.raises(ValueError):
        search_mod.search("facetword", exclude_kind="bogus")


def test_search_facets_summary_and_render_text_compatibility(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)
    monkeypatch.setenv("NO_COLOR", "1")

    payload, meta = search_mod.search_detailed(
        "facetword", scope="all", limit=2, include_facets=True
    )
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert payload["truncated"] is True
    assert set(meta) == {"wiki_searched", "wiki_hits", "daily_hits", "facets"}
    facets = meta["facets"]
    assert set(facets) == {"kind", "source"}
    # 分面统计覆盖全部候选（截断前），而非仅最终 2 条
    assert facets["kind"]["concept"] == 4  # concept-a / concept-b / bad-updated / missing-updated
    assert facets["source"]["codex"] == 3
    assert list(facets["source"]) == sorted(
        facets["source"], key=lambda name: (-facets["source"][name], name)
    )

    plain_payload, plain_meta = search_mod.search_detailed("facetword", scope="all", limit=2)
    assert set(plain_meta) == {"wiki_searched", "wiki_hits", "daily_hits"}

    # 无筛选摘要为空；筛选摘要包含日期 / 来源 / 类型 / 排除
    assert search_mod.describe_search_filters() == ""
    summary = search_mod.describe_search_filters(
        date_from="2026-12-01", date_to="2026-12-03",
        source=["CODEX", "claude"], exclude_source="gemini",
        kind=["session", "概念"], exclude_kind="todo",
    )
    assert "2026-12-01 ~ 2026-12-03" in summary
    assert "来源 codex / claude" in summary
    assert "排除来源 gemini" in summary
    assert "类型 每日笔记 / 概念" in summary
    assert "排除类型 待办" in summary
    assert "日期 ≥ 2026-12-02" in search_mod.describe_search_filters(date_from="2026-12-02")
    with_projects = search_mod.describe_search_filters(
        project=["ChatSift", "chatsift", " CollectBox "], exclude_project="Legacy"
    )
    assert with_projects == "项目 ChatSift / CollectBox · 排除项目 Legacy"

    # 不传摘要 / 分面时 render_text 与旧输出一致
    assert search_mod.render_text(payload) == search_mod.render_text(plain_payload)
    with_summary = search_mod.render_text(
        payload,
        filter_summary=summary,
        facets=meta["facets"],
    )
    assert "筛选：" in with_summary
    assert "分面：" in with_summary
    assert "来源 codex" in with_summary

    empty = search_mod.search("facetword", scope="all", kind="todo", date_from="2027-01-01")
    empty_text = search_mod.render_text(
        empty, filter_summary="日期 ≥ 2027-01-01", facets={"kind": {}, "source": {}}
    )
    assert "没有找到" in empty_text and "筛选：" in empty_text and "分面：" not in empty_text


def test_search_offset_pagination_and_filter_options(tmp_path, monkeypatch):
    base = _knowledge(tmp_path, monkeypatch)
    _facet_layout(base)

    full = search_mod.search("facetword", scope="all", limit=50)
    expected_paths = [hit["path"] for hit in full["hits"]]
    assert len(expected_paths) >= 5
    assert full["truncated"] is False

    first_payload, first_meta = search_mod.search_detailed(
        "facetword", scope="all", limit=2, offset=0
    )
    public_first = search_mod.search("facetword", scope="all", limit=2)
    assert first_payload == public_first
    assert set(first_payload) == {"query", "scope", "hits", "truncated"}
    assert set(first_meta) == {"wiki_searched", "wiki_hits", "daily_hits"}
    assert first_payload["truncated"] is True
    assert [hit["path"] for hit in first_payload["hits"]] == expected_paths[:2]

    collected: list[str] = []
    offset = 0
    while True:
        page, meta = search_mod.search_detailed(
            "facetword", scope="all", limit=2, offset=offset
        )
        assert meta["wiki_hits"] + meta["daily_hits"] >= len(page["hits"])
        collected.extend(hit["path"] for hit in page["hits"])
        if not page["truncated"]:
            break
        offset += len(page["hits"])
    assert collected == expected_paths

    beyond = search_mod.search_detailed(
        "facetword", scope="all", limit=2, offset=len(expected_paths) + 5
    )[0]
    assert beyond["hits"] == []
    assert beyond["truncated"] is False

    facets_only, meta = search_mod.search_detailed(
        "facetword", scope="all", limit=2, include_facets=True
    )
    assert set(meta) == {"wiki_searched", "wiki_hits", "daily_hits", "facets"}
    assert "filter_options" not in meta
    assert len(facets_only["hits"]) == 2

    paged, meta = search_mod.search_detailed(
        "facetword",
        scope="all",
        limit=1,
        offset=1,
        include_facets=True,
        include_filter_options=True,
    )
    assert len(paged["hits"]) == 1
    assert paged["hits"][0]["path"] == expected_paths[1]
    assert set(meta) == {
        "wiki_searched",
        "wiki_hits",
        "daily_hits",
        "facets",
        "filter_options",
    }
    assert meta["facets"]["kind"]["session"] >= 1
    assert meta["facets"]["source"]
    options = meta["filter_options"]
    assert [item["value"] for item in options["scopes"]] == list(search_mod.SCOPES)
    assert [item["value"] for item in options["kinds"]] == list(search_mod.SEARCH_KINDS)
    assert {item["value"]: item["count"] for item in options["kinds"]} == {
        kind: meta["facets"]["kind"].get(kind, 0) for kind in search_mod.SEARCH_KINDS
    }
    assert [item["value"] for item in options["sources"]] == list(
        meta["facets"]["source"]
    )

    # 生成器输入也能完整统计（内部先物化）
    generator_options = search_mod.compute_filter_options(
        hit for hit in paged["hits"]
    )
    assert generator_options["kinds"]
