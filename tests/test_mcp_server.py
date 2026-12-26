"""mcp_server 测试：用 SDK 的内存客户端直接连服务器对象，不起进程、不占端口。"""

from datetime import date, timedelta
from pathlib import Path

import anyio
import pytest
from mcp import Client

from chatsift import search as search_mod
from chatsift.mcp_server import (
    INSTRUCTIONS,
    SERVER_NAME,
    _display_search_path,
    _format_sift_search_hit,
    _format_sift_search_result,
    create_server,
)
from chatsift.wiki_index import WikiIndex

HOOK_PAGE = """\
---
title: Chatsift hook 驱动总结
type: concept
tags: [chatsift, hooks]
sources:
  - DailySiftWiki/2026-12-01.md
updated: 2026-12-03
---

## 一句话

chatsift 通过 agent 的 Stop hook 接收会话总结并落盘。

## 要点

- 不扫盘、不加载会话文件，由 agent 自己总结。
"""

GIT_PAGE = """\
---
title: Git 双推送配置
type: skill
tags: [git, workflow]
sources:
  - DailySiftWiki/2026-11-30.md
updated: 2026-11-30
---

## 一句话

给 origin 挂多个 pushurl，使一条命令同时推 GitHub 和 GitLab。

## 要点

- `git remote set-url --add --push origin <url>` 给 origin 挂多个推送地址。
"""


@pytest.fixture(autouse=True)
def _clear_search_cache():
    search_mod.clear_cache()
    yield
    search_mod.clear_cache()


@pytest.fixture(autouse=True)
def _clear_mcp_search_env(monkeypatch):
    for key in (
        "SIFT_MCP_SEARCH_SCOPE",
        "SIFT_MCP_SEARCH_LIMIT",
        "SIFT_MCP_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)


def _build_index(tmp_path) -> WikiIndex:
    root = tmp_path / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "skills").mkdir(parents=True)
    # 「最近更新」按今天回推，测试才不会随真实日期漂移
    today = date.today()
    hook_page = HOOK_PAGE.replace(
        "updated: 2026-12-03", f"updated: {(today - timedelta(days=1)).isoformat()}"
    )
    git_page = GIT_PAGE.replace(
        "updated: 2026-11-30", f"updated: {(today - timedelta(days=2)).isoformat()}"
    )
    (root / "concepts" / "chatsift-hook-driven-summary.md").write_text(hook_page, encoding="utf-8")
    (root / "skills" / "git-dual-push.md").write_text(git_page, encoding="utf-8")
    (root / "concepts" / "lonely.md").write_text(
        "---\ntitle: 孤立页\ntype: concept\ntags: [misc]\nupdated: 2020-01-01\n---\n\n只有一句话\n",
        encoding="utf-8",
    )
    return WikiIndex(root)


def _call(index: WikiIndex, tool: str, **arguments):
    async def run():
        async with Client(create_server(index)) as client:
            return await client.call_tool(tool, arguments or None)

    return anyio.run(run)


def _text(result) -> str:
    assert not result.is_error, result.content
    return "\n".join(item.text for item in result.content if getattr(item, "type", "") == "text")


def test_tools_are_listed_read_only(tmp_path):
    index = _build_index(tmp_path)

    async def run():
        async with Client(create_server(index)) as client:
            return await client.list_tools()

    result = anyio.run(run)
    names = {tool.name for tool in result.tools}
    assert names == {
        "wiki_search",
        "wiki_read",
        "wiki_list",
        "wiki_links",
        "wiki_recent",
        "wiki_ingest_preview",
        "sift_todo_list",
        "sift_search",
    }
    for tool in result.tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.idempotent_hint is True
        assert tool.annotations.open_world_hint is False
        assert tool.description
    assert SERVER_NAME == "chatsift-wiki"


def test_search_read_and_guidance(tmp_path):
    index = _build_index(tmp_path)

    hits = _text(_call(index, "wiki_search", query="git"))
    assert "skills/git-dual-push.md" in hits
    assert "匹配度" in hits

    page = _text(_call(index, "wiki_read", path="[[git-dual-push]]"))
    assert page.startswith("---")
    assert "pushurl" in page

    missing = _text(_call(index, "wiki_read", path="../etc/passwd"))
    assert "未找到页面" in missing
    assert "wiki_search" in missing


def test_list_filters_and_header(tmp_path):
    index = _build_index(tmp_path)

    everything = _text(_call(index, "wiki_list"))
    assert "共 3 页" in everything
    assert "概念 2" in everything and "技能 1" in everything

    only_skill = _text(_call(index, "wiki_list", kind="技能"))
    assert "git-dual-push.md" in only_skill
    assert "chatsift-hook-driven-summary" not in only_skill

    tagged = _text(_call(index, "wiki_list", tag="hooks"))
    assert "chatsift-hook-driven-summary.md" in tagged
    assert "git-dual-push.md" not in tagged

    empty = _text(_call(index, "wiki_list", tag="不存在"))
    assert empty.startswith("没有匹配的页面")


def test_links_and_recent(tmp_path):
    index = _build_index(tmp_path)

    links = _text(_call(index, "wiki_links", path="git-dual-push"))
    assert "页面：`skills/git-dual-push.md`" in links
    assert "DailySiftWiki/2026-11-30.md" in links
    assert "（无）" in links

    assert "未找到页面" in _text(_call(index, "wiki_links", path="没有这页"))

    recent = _text(_call(index, "wiki_recent", days=7))
    assert "chatsift-hook-driven-summary.md" in recent
    assert "git-dual-push.md" in recent
    assert "lonely.md" not in recent

    assert "没有更新过页面" in _text(_call(index, "wiki_recent", days=0))


def test_resource_and_prompt(tmp_path):
    index = _build_index(tmp_path)

    async def run():
        async with Client(create_server(index)) as client:
            resource = await client.read_resource("siftwiki://index")
            prompt = await client.get_prompt("sift_wiki_lookup", {"topic": "git 推送"})
            return resource, prompt

    resource, prompt = anyio.run(run)
    text = "\n".join(item.text for item in resource.contents)
    assert "# SiftWiki 索引" in text
    assert "共 3 页" in text
    assert "chatsift-hook-driven-summary.md" in text

    assert prompt.messages
    prompt_text = prompt.messages[0].content.text
    assert "wiki_search" in prompt_text
    assert "git 推送" in prompt_text
    assert "不要编造" in prompt_text


def test_empty_wiki_is_friendly(tmp_path):
    index = WikiIndex(tmp_path / "SiftWiki")

    assert "没有找到" in _text(_call(index, "wiki_search", query="任何东西"))
    assert _text(_call(index, "wiki_list")).startswith("没有匹配的页面")
    assert "未找到页面" in _text(_call(index, "wiki_read", path="x"))
    assert "没有更新过页面" in _text(_call(index, "wiki_recent"))


def test_search_projects_display_and_filter(tmp_path):
    index = _build_index(tmp_path)
    root = index.root
    (root / "concepts" / "project-chat.md").write_text(
        "---\ntitle: ChatSift 项目页\ntype: concept\nprojects:\n  - ChatSift\n---\n\nprojecttoken 内容\n",
        encoding="utf-8",
    )
    (root / "skills" / "project-box.md").write_text(
        "---\ntitle: CollectBox 项目页\ntype: skill\nprojects:\n  - CollectBox\n---\n\nprojecttoken 内容\n",
        encoding="utf-8",
    )
    (root / "concepts" / "project-none.md").write_text(
        "---\ntitle: 无项目页\ntype: concept\n---\n\nprojecttoken 内容\n",
        encoding="utf-8",
    )

    all_hits = _text(_call(index, "wiki_search", query="projecttoken"))
    assert "project-chat.md" in all_hits and "project-box.md" in all_hits
    assert "项目：ChatSift" in all_hits
    assert "项目：CollectBox" in all_hits
    none_line = next(line for line in all_hits.splitlines() if "project-none.md" in line)
    assert "项目：" not in none_line

    filtered = _text(
        _call(index, "wiki_search", query="projecttoken", project="chatsift")
    )
    assert "project-chat.md" in filtered
    assert "project-box.md" not in filtered
    assert "project-none.md" not in filtered
    assert "项目：ChatSift" in filtered

    unknown = _text(
        _call(index, "wiki_search", query="projecttoken", project="不存在")
    )
    assert "没有找到与「projecttoken」相关的页面。" in unknown

    no_project_result = _text(_call(index, "wiki_search", query="只有一句话"))
    assert "lonely.md" in no_project_result
    assert "项目：" not in no_project_result

    async def check_description():
        async with Client(create_server(index)) as client:
            tools = await client.list_tools()
            search_tool = next(tool for tool in tools.tools if tool.name == "wiki_search")
            return search_tool

    tool = anyio.run(check_description)
    assert "项目" in (tool.description or "")
    assert "日期" in (tool.description or "")
    properties = (tool.input_schema or {}).get("properties", {})
    assert "project" in properties
    assert "date_from" in properties
    assert "date_to" in properties


def test_search_date_filter_and_invalid_dates(tmp_path):
    index = _build_index(tmp_path)

    everything = _text(_call(index, "wiki_search", query="git"))
    assert "git-dual-push.md" in everything

    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    two_days_ago = (today - timedelta(days=2)).isoformat()

    only_yesterday = _text(
        _call(
            index,
            "wiki_search",
            query="git",
            date_from=yesterday,
            date_to=yesterday,
        )
    )
    # hook 页 updated = 昨天，但正文有 git 吗？用无匹配查询验证日期过滤与文案
    assert "git-dual-push.md" not in only_yesterday

    both = _text(
        _call(index, "wiki_search", query="git", date_from=two_days_ago, date_to=yesterday)
    )
    assert "git-dual-push.md" in both

    only_from = _text(_call(index, "wiki_search", query="git", date_from=yesterday))
    assert "git-dual-push.md" not in only_from
    only_to = _text(_call(index, "wiki_search", query="git", date_to=two_days_ago))
    assert "git-dual-push.md" in only_to

    empty = _text(_call(index, "wiki_search", query="git", date_from="2099-01-01"))
    assert "没有找到" in empty and "日期" in empty

    invalid_year = _text(_call(index, "wiki_search", query="git", date_from="2026-2-1"))
    assert "日期过滤参数无效" in invalid_year
    reversed_range = _text(
        _call(index, "wiki_search", query="git", date_from="2026-12-02", date_to="2026-12-01")
    )
    assert "日期过滤参数无效" in reversed_range


def test_wiki_ingest_preview_reuses_read_isolation(tmp_path, monkeypatch):
    kb = tmp_path / "kb"
    articles = kb / "raw" / "articles"
    articles.mkdir(parents=True)
    (articles / "a.md").write_text("---\ntitle: A\n---\n\n正常原文。\n", encoding="utf-8")
    (articles / "b.md").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setenv("SIFT_KB_DIR", str(kb))
    index = WikiIndex(tmp_path / "SiftWiki")

    text = _text(_call(index, "wiki_ingest_preview"))

    assert "共 2 篇，失败 1 篇" in text
    assert "[新增] `raw/articles/a.md`" in text
    assert "[失败] `raw/articles/b.md` — 原文不是有效的 UTF-8 编码" in text
    assert not (kb / "wiki").exists()
    assert not (kb / "outputs").exists()


def test_sift_todo_list_tool_and_resource(tmp_path):
    index = _build_index(tmp_path)
    todo = tmp_path / "raw" / "todo"
    todo.mkdir(parents=True)
    today = date.today()
    (todo / f"{today.isoformat()}.md").write_text(
        "## 待办\n\n- [ ] 今天要做｜优先级：高｜来源：claude｜项目：ChatSift\n"
        "- [ ] 重复事项｜优先级：低\n",
        encoding="utf-8",
    )
    (todo / f"{(today - timedelta(days=1)).isoformat()}.md").write_text(
        "## 待办\n\n- [ ] 重复事项｜优先级：低｜来源：codex\n", encoding="utf-8"
    )

    everything = _text(_call(index, "sift_todo_list"))
    assert "未完成待办共 3 条" in everything
    assert "今天要做" in everything

    high = _text(_call(index, "sift_todo_list", high_only=True))
    assert "今天要做" in high and "重复事项" not in high

    deduped = _text(_call(index, "sift_todo_list", dedupe=True))
    assert "未完成待办共 2 条" in deduped
    assert "另见：" in deduped
    assert deduped.count("重复事项") == 1

    by_source = _text(_call(index, "sift_todo_list", group_by="source"))
    assert "## claude" in by_source and "## codex" in by_source

    by_project = _text(_call(index, "sift_todo_list", group_by="project"))
    assert "## ChatSift" in by_project and "未标注项目" in by_project

    by_week = _text(_call(index, "sift_todo_list", group_by="week"))
    assert "## " in by_week and "今天要做" in by_week
    by_month = _text(_call(index, "sift_todo_list", group_by="month"))
    assert today.strftime("%Y-%m") in by_month

    invalid = _text(_call(index, "sift_todo_list", group_by="bad"))
    assert "day / week / month / source / project" in invalid

    async def read_todo_resource():
        async with Client(create_server(index)) as client:
            return await client.read_resource("sifttodo://list")

    resource = anyio.run(read_todo_resource)
    text = "\n".join(item.text for item in resource.contents)
    assert "未完成待办" in text


# ---------------------------------------------------------------------------
# sift_search（IDEA-0037）
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _set_env(monkeypatch, **values):
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in values.items():
        if value is not None:
            monkeypatch.setenv(key, str(value))


def _knowledge_env(tmp_path, monkeypatch) -> Path:
    home = tmp_path / "home"
    _set_env(monkeypatch, SIFT_HOME=home)
    return home / "chatsift-knowledge"


def _unrelated_index(tmp_path) -> WikiIndex:
    return WikiIndex(tmp_path / "unrelated-index")


def _sift_text(index: WikiIndex, **arguments) -> str:
    return _text(_call(index, "sift_search", **arguments))


def _build_search_kb(base: Path) -> None:
    _write(
        base / "wiki" / "concepts" / "git-worktree.md",
        "---\ntitle: Git Worktree 多分支\ntype: concept\nprojects: [ChatSift]\n"
        "updated: 2026-12-05\n---\n\n## 一句话\n\n用 git worktree 同时开多个分支 searchword。\n",
    )
    _write(
        base / "wiki" / "entities" / "codex.md",
        "---\ntitle: Codex 实体\ntype: entity\nprojects: [CollectBox]\n"
        "updated: 2026-12-04\n---\n\nsearchword 工具实体。\n",
    )
    _write(
        base / "wiki" / "skills" / "git-push.md",
        "---\ntitle: Git 推送\ntype: skill\nupdated: 2026-12-03\n---\n\nsearchword 技能。\n",
    )
    _write(
        base / "wiki" / "synthesis" / "compare.md",
        "---\ntitle: 对比\ntype: synthesis\nprojects: [CollectBox]\n"
        "updated: 2026-12-02\n---\n\nsearchword 合成。\n",
    )
    _write(
        base / "wiki" / "sources" / "2026-12-01.md",
        "---\ntitle: 12 月 1 日汇总\nprojects: [ChatSift]\nupdated: 2026-12-01\n---\n\n"
        "# 来源页标题\n\nsearchword 日汇总。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-01" / "codex.md",
        "---\ntitle: Codex 12-01\nprojects: [ChatSift]\nupdated: 2026-12-01\n---\n\n"
        "searchword codex 会话。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-02" / "claude.md",
        "---\ntitle: Claude 12-02\nprojects: [CollectBox]\nupdated: 2026-12-02\n---\n\n"
        "searchword claude 会话。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-03" / "my-custom-source.md",
        "---\ntitle: 自定义来源\nupdated: 2026-12-03\n---\n\nsearchword 自定义来源。\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-02.md",
        "---\ntitle: 2026-12-02 待办\nprojects: [ChatSift]\nupdated: 2026-12-02\n---\n\n"
        "# 待办\n\n- [ ] searchword todo 待办关键词\n",
    )
    _write(
        base / "raw" / "articles" / "2026-12-01.md",
        "articlemarker searchword 资料目录不参与检索。\n",
    )
    _write(base / "raw" / "todo" / ".hidden.md", "hiddenmarker searchword")
    bad = base / "raw" / "sessions" / "2026-12-03" / "bad.md"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"\xff\xfe invalid utf8 searchword")


def test_sift_search_schema_annotations_description_and_instructions(tmp_path):
    index = _build_index(tmp_path)

    async def run():
        async with Client(create_server(index)) as client:
            return await client.list_tools()

    tools = anyio.run(run).tools
    tool = next(item for item in tools if item.name == "sift_search")
    assert tool.title == "只读搜索 Wiki 与每日笔记"
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    assert tool.annotations.idempotent_hint is True
    assert tool.annotations.open_world_hint is False
    schema = tool.input_schema or {}
    assert schema.get("required") == ["query"]
    properties = schema.get("properties", {})
    assert set(properties) == {
        "query",
        "scope",
        "limit",
        "offset",
        "format",
        "include_facets",
        "date_from",
        "date_to",
        "source",
        "sources",
        "exclude_sources",
        "kind",
        "kinds",
        "exclude_kinds",
        "project",
        "projects",
        "exclude_projects",
    }
    assert properties["scope"].get("default") == "all"
    assert properties["limit"].get("default") == 8
    assert properties["offset"].get("default") == 0
    assert properties["format"].get("default") == "text"
    assert properties["include_facets"].get("default") is False
    description = tool.description or ""
    for keyword in (
        "SiftWiki",
        "每日 / 会话 / 日汇总 / 待办",
        "只读",
        "不写",
        "日志 / 遥测",
        "gap_pilot",
        "raw/sessions",
        "敏感",
        "wiki_search",
        "相对路径",
        "过滤",
        "打分",
        "默认",
        "50",
    ):
        assert keyword in description, keyword
    for keyword in ("sift_search", "wiki_search", "wiki_read", "不要编造", "没有沉淀", "日志或遥测"):
        assert keyword in INSTRUCTIONS, keyword


def test_sift_search_scopes_default_limit_and_truncation(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    everything = _sift_text(index, query="searchword", limit=50)
    assert everything.startswith("找到 9 条（范围：全部）：")
    assert "筛选：" not in everything
    assert "结果已截断" not in everything
    for expected in (
        "[概念]",
        "[实体]",
        "[技能]",
        "[合成]",
        "[每日笔记]",
        "[待办]",
        "[日汇总]",
        "concepts/git-worktree.md",
        "entities/codex.md",
        "skills/git-push.md",
        "synthesis/compare.md",
        "raw/sessions/2026-12-01/codex.md",
        "raw/sessions/2026-12-02/claude.md",
        "raw/sessions/2026-12-03/my-custom-source.md",
        "wiki/sources/2026-12-01.md",
        "raw/todo/2026-12-02.md",
        "更新 2026-12-05",
        "匹配度 ",
        "来源：codex",
        "项目：ChatSift",
        "searchword",
    ):
        assert expected in everything, expected
    for forbidden in ("articles/", "bad.md", "hiddenmarker", str(tmp_path), str(base)):
        assert forbidden not in everything, forbidden

    wiki_only = _sift_text(index, query="searchword", scope="wiki", limit=50)
    assert wiki_only.startswith("找到 4 条（范围：Wiki）：")
    assert "[概念]" in wiki_only and "[技能]" in wiki_only
    assert "concepts/git-worktree.md" in wiki_only
    for forbidden in ("raw/sessions", "raw/todo", "wiki/sources", "[每日笔记]", "[待办]"):
        assert forbidden not in wiki_only, forbidden

    daily_only = _sift_text(index, query="searchword", scope="daily", limit=50)
    assert daily_only.startswith("找到 5 条（范围：每日笔记）：")
    assert "[每日笔记]" in daily_only and "[待办]" in daily_only and "[日汇总]" in daily_only
    assert "raw/sessions/2026-12-01/codex.md" in daily_only
    for forbidden in ("concepts/", "entities/", "skills/", "synthesis/", "[概念]"):
        assert forbidden not in daily_only, forbidden

    default_limit = _sift_text(index, query="searchword")
    assert default_limit.startswith("找到 8 条（范围：全部）：")
    assert "结果已截断：仅显示前 8 条，可提高 limit（最多 50）或收窄筛选范围。" in default_limit

    limited = _sift_text(index, query="searchword", limit=1)
    assert limited.startswith("找到 1 条（范围：全部）：")
    assert "结果已截断：仅显示前 1 条，可提高 limit（最多 50）或收窄筛选范围。" in limited
    hit_lines = [
        line
        for line in limited.splitlines()
        if line[:1].isdigit() and ". [" in line
    ]
    assert len(hit_lines) == 1


def test_sift_search_empty_query_and_invalid_scope_or_limit(tmp_path, monkeypatch):
    _knowledge_env(tmp_path, monkeypatch)
    index = _unrelated_index(tmp_path)

    for blank in ("", "   ", "\t\n"):
        result = _call(index, "sift_search", query=blank)
        assert result.is_error is False
        assert _text(result) == "查询不能为空，请提供搜索关键词。"

    bad_scope = _call(index, "sift_search", query="x", scope="bad")
    assert bad_scope.is_error is False
    assert _text(bad_scope) == "搜索范围无效：bad（可选 wiki / daily / all）。"

    for value in (0, 51, -3):
        result = _call(index, "sift_search", query="x", limit=value)
        assert result.is_error is False
        assert _text(result) == "limit 需在 1–50 之间。"


def test_sift_search_empty_query_does_not_read_disk_or_call_search(tmp_path, monkeypatch):
    _knowledge_env(tmp_path, monkeypatch)
    index = _unrelated_index(tmp_path)
    calls: list[object] = []
    original = search_mod.search

    def counting(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(search_mod, "search", counting)
    result = _call(index, "sift_search", query="   ")
    assert _text(result) == "查询不能为空，请提供搜索关键词。"
    assert calls == []


def test_sift_search_date_filters_and_invalid_dates(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    both_bounds = _sift_text(
        index,
        query="searchword",
        date_from="2026-12-01",
        date_to="2026-12-01",
        limit=50,
    )
    assert "找到 2 条（范围：全部）：" in both_bounds
    assert "筛选：日期 2026-12-01 ~ 2026-12-01" in both_bounds
    assert "wiki/sources/2026-12-01.md" in both_bounds
    assert "raw/sessions/2026-12-01/codex.md" in both_bounds
    assert "concepts/git-worktree.md" not in both_bounds
    assert "raw/sessions/2026-12-02/claude.md" not in both_bounds

    wiki_date = _sift_text(
        index,
        query="searchword",
        scope="wiki",
        date_from="2026-12-05",
        date_to="2026-12-05",
        limit=50,
    )
    assert "concepts/git-worktree.md" in wiki_date
    assert "更新 2026-12-05" in wiki_date
    assert "concepts/" in wiki_date
    assert "skills/git-push.md" not in wiki_date

    daily_day = _sift_text(
        index,
        query="searchword",
        scope="daily",
        date_from="2026-12-03",
        date_to="2026-12-03",
        limit=50,
    )
    assert "raw/sessions/2026-12-03/my-custom-source.md" in daily_day
    assert "raw/sessions/2026-12-01/codex.md" not in daily_day

    only_from = _sift_text(index, query="searchword", date_from="2026-12-03", limit=50)
    assert "筛选：日期 ≥ 2026-12-03" in only_from
    assert "skills/git-push.md" in only_from
    assert "wiki/sources/2026-12-01.md" not in only_from
    only_to = _sift_text(index, query="searchword", date_to="2026-12-01", limit=50)
    assert "筛选：日期 ≤ 2026-12-01" in only_to
    assert "wiki/sources/2026-12-01.md" in only_to
    assert "skills/git-push.md" not in only_to

    unfiltered = _sift_text(index, query="searchword", limit=50)
    blank_dates = _sift_text(
        index,
        query="searchword",
        date_from="  ",
        date_to="",
        limit=50,
    )
    assert blank_dates == unfiltered

    for kwargs, fragment in (
        ({"date_from": "2026-2-1"}, "起始日期"),
        ({"date_to": "2026-02-30"}, "结束日期"),
        ({"date_from": "2026-12-02", "date_to": "2026-12-01"}, "起始日期不能晚于结束日期"),
    ):
        result = _call(index, "sift_search", query="searchword", **kwargs)
        assert result.is_error is False
        text = _text(result)
        assert text.startswith("搜索参数无效：")
        assert fragment in text
        assert str(tmp_path) not in text


def test_sift_search_source_and_kind_filters_and_exclusions(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    codex = _sift_text(index, query="searchword", source="CODEX", limit=50)
    assert codex.startswith("找到 1 条（范围：全部）：")
    assert "筛选：来源 codex（仅每日会话）" in codex
    assert "raw/sessions/2026-12-01/codex.md" in codex
    assert "来源：codex" in codex
    assert "concepts/git-worktree.md" not in codex
    assert "raw/sessions/2026-12-02/claude.md" not in codex

    both_sources = _sift_text(
        index,
        query="searchword",
        sources=["codex", "claude"],
        limit=50,
    )
    assert "筛选：来源 codex / claude（仅每日会话）" in both_sources
    assert "raw/sessions/2026-12-01/codex.md" in both_sources
    assert "raw/sessions/2026-12-02/claude.md" in both_sources
    assert "my-custom-source.md" not in both_sources
    merged_sources = _sift_text(
        index,
        query="searchword",
        source="codex",
        sources=["claude"],
        limit=50,
    )
    assert "raw/sessions/2026-12-01/codex.md" in merged_sources
    assert "raw/sessions/2026-12-02/claude.md" in merged_sources

    excluded = _sift_text(
        index,
        query="searchword",
        exclude_sources=["claude"],
        limit=50,
    )
    assert "筛选：排除来源 claude" in excluded
    assert "raw/sessions/2026-12-02/claude.md" not in excluded
    assert "raw/sessions/2026-12-01/codex.md" in excluded
    assert "concepts/git-worktree.md" in excluded
    assert "raw/todo/2026-12-02.md" in excluded

    todo = _sift_text(index, query="searchword", kind="todo", limit=50)
    assert todo.startswith("找到 1 条（范围：全部）：")
    assert "筛选：类型 待办" in todo
    assert "[待办]" in todo
    assert "raw/todo/2026-12-02.md" in todo
    assert "concepts/" not in todo and "raw/sessions" not in todo

    kinds_payload = _sift_text(
        index,
        query="searchword",
        kinds=["session", "daily-source"],
        limit=50,
    )
    assert "筛选：类型 每日笔记 / 日汇总" in kinds_payload
    assert "[每日笔记]" in kinds_payload and "[日汇总]" in kinds_payload
    assert "raw/sessions/2026-12-01/codex.md" in kinds_payload
    assert "wiki/sources/2026-12-01.md" in kinds_payload
    assert "[待办]" not in kinds_payload and "[概念]" not in kinds_payload

    merged_kinds = _sift_text(
        index,
        query="searchword",
        kind="daily-source",
        kinds=["session"],
        limit=50,
    )
    assert "raw/sessions/2026-12-01/codex.md" in merged_kinds
    assert "wiki/sources/2026-12-01.md" in merged_kinds

    no_todo = _sift_text(
        index,
        query="searchword",
        exclude_kinds=["todo"],
        limit=50,
    )
    assert "筛选：排除类型 待办" in no_todo
    assert "raw/todo/2026-12-02.md" not in no_todo
    assert "concepts/git-worktree.md" in no_todo
    assert "raw/sessions/2026-12-01/codex.md" in no_todo

    bogus = _sift_text(index, query="searchword", kind="bogus")
    assert bogus == "搜索参数无效：未知搜索类型：bogus"
    bogus_list = _sift_text(index, query="searchword", kinds=["concept", "bogus"])
    assert bogus_list.startswith("搜索参数无效：未知搜索类型：bogus")

    empty_combo = _sift_text(index, query="searchword", scope="wiki", kind="todo")
    assert empty_combo == (
        "没有找到与「searchword」相关的内容。"
        "可以换更短的关键词，或放宽日期 / 来源 / 类型 / 项目筛选再试。"
    )


def test_sift_search_project_filters_before_limit_and_truncation(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    for rank in range(1, 4):
        _write(
            base / "wiki" / "concepts" / f"non-target-{rank}.md",
            f"---\ntitle: 非目标 {rank}\ntype: concept\nprojects: [CollectBox]\n"
            f"updated: 2026-12-0{rank}\n---\n\nprojectword projectword projectword\n",
        )
    _write(
        base / "wiki" / "concepts" / "target.md",
        "---\ntitle: 目标页\ntype: concept\nprojects: [ChatSift]\n"
        "updated: 2026-12-01\n---\n\nprojectword\n",
    )
    index = _unrelated_index(tmp_path)

    unfiltered = _sift_text(index, query="projectword", limit=1)
    assert "non-target-" in unfiltered
    assert "concepts/target.md" not in unfiltered

    filtered = _sift_text(index, query="projectword", project="chatsift", limit=1)
    assert filtered.startswith("找到 1 条（范围：全部）：")
    assert "筛选：项目 chatsift" in filtered
    assert "concepts/target.md" in filtered
    assert "结果已截断" not in filtered

    both_projects = _sift_text(
        index,
        query="projectword",
        projects=["ChatSift", "CollectBox"],
        limit=50,
    )
    assert both_projects.startswith("找到 4 条（范围：全部）：")
    assert "concepts/target.md" in both_projects
    assert "concepts/non-target-1.md" in both_projects

    merged_projects = _sift_text(
        index,
        query="projectword",
        project="ChatSift",
        projects=["CollectBox"],
        limit=50,
    )
    assert "concepts/target.md" in merged_projects
    assert "concepts/non-target-1.md" in merged_projects

    excluded = _sift_text(
        index,
        query="projectword",
        exclude_projects=["CollectBox"],
        limit=50,
    )
    assert "筛选：排除项目 CollectBox" in excluded
    assert "concepts/target.md" in excluded
    assert "non-target" not in excluded

    unknown = _sift_text(index, query="projectword", project="未知项目")
    assert unknown.startswith("没有找到与「projectword」相关的内容。")
    assert "放宽日期 / 来源 / 类型 / 项目筛选再试" in unknown

    placeholder = _sift_text(index, query="projectword", project="无", limit=50)
    assert "concepts/target.md" in placeholder
    assert "concepts/non-target-1.md" in placeholder


def test_sift_search_combined_filters_and_filter_summary(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    combined = _sift_text(
        index,
        query="searchword",
        date_from="2026-12-01",
        date_to="2026-12-01",
        source="codex",
        kind="session",
        project="ChatSift",
        limit=50,
    )
    assert combined.startswith("找到 1 条（范围：全部）：")
    assert "raw/sessions/2026-12-01/codex.md" in combined
    summary_line = next(
        line for line in combined.splitlines() if line.startswith("筛选：")
    )
    assert "项目 ChatSift" in summary_line
    assert "日期 2026-12-01 ~ 2026-12-01" in summary_line
    assert "来源 codex（仅每日会话）" in summary_line
    assert "类型 每日笔记" in summary_line
    assert str(tmp_path) not in combined

    none = _sift_text(
        index,
        query="searchword",
        date_from="2026-12-01",
        date_to="2026-12-01",
        source="claude",
        kind="session",
        project="ChatSift",
    )
    assert none == (
        "没有找到与「searchword」相关的内容。"
        "可以换更短的关键词，或放宽日期 / 来源 / 类型 / 项目筛选再试。"
    )


def test_sift_search_legacy_layout_paths(tmp_path, monkeypatch):
    root = tmp_path / "legacy-vault"
    _set_env(monkeypatch, SIFT_VAULT=root)
    _write(
        root / "SiftWiki" / "concepts" / "old.md",
        "---\ntitle: 旧概念\ntype: concept\nupdated: 2026-12-01\n---\n\nlegacyword 旧概念。\n",
    )
    _write(
        root / "Daily" / "2026-12-01" / "claude.md",
        "---\ntitle: 旧会话\nupdated: 2026-12-01\n---\n\nlegacyword 嵌套会话。\n",
    )
    _write(
        root / "Daily" / "2026-12-01-codex.md",
        "---\ntitle: 旧扁平会话\nupdated: 2026-12-01\n---\n\nlegacyword 扁平会话。\n",
    )
    _write(
        root / "DailySiftWiki" / "2026-12-01.md",
        "---\ntitle: 旧来源页\nupdated: 2026-12-01\n---\n\nlegacyword 旧来源。\n",
    )
    _write(
        root / "DailySiftTODO" / "2026-12-03.md",
        "---\ntitle: 旧待办\nupdated: 2026-12-03\n---\n\nlegacyword 旧待办。\n",
    )
    index = _unrelated_index(tmp_path)

    text = _sift_text(index, query="legacyword", limit=50)
    assert text.startswith("找到 5 条（范围：全部）：")
    for expected in (
        "concepts/old.md",
        "Daily/2026-12-01/claude.md",
        "Daily/2026-12-01-codex.md",
        "DailySiftWiki/2026-12-01.md",
        "DailySiftTODO/2026-12-03.md",
        "[概念]",
        "[每日笔记]",
        "[日汇总]",
        "[待办]",
    ):
        assert expected in text, expected
    assert str(root) not in text
    assert str(tmp_path) not in text


def test_sift_search_external_wiki_dir_and_unicode_paths(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _write(
        base / "wiki" / "concepts" / "中文 概念.md",
        "---\ntitle: 中文 概念\ntype: concept\nupdated: 2026-12-05\n---\n\nspacetoken 概念。\n",
    )
    _write(
        base / "raw" / "sessions" / "2026-12-04" / "我的 来源.md",
        "---\ntitle: 我的 来源\nupdated: 2026-12-04\n---\n\nspacetoken 会话。\n",
    )
    index = _unrelated_index(tmp_path)
    unicode_text = _sift_text(index, query="spacetoken", limit=50)
    assert "concepts/中文 概念.md" in unicode_text
    assert "raw/sessions/2026-12-04/我的 来源.md" in unicode_text
    assert str(tmp_path) not in unicode_text

    external = tmp_path / "external-wiki"
    _write(
        external / "concepts" / "external.md",
        "---\ntitle: 外部概念\ntype: concept\nupdated: 2026-12-05\n---\n\n"
        "externaltoken 外部内容。\n",
    )
    _set_env(monkeypatch, SIFT_HOME=tmp_path / "home")
    monkeypatch.setenv("SIFT_WIKI_DIR", str(external))
    search_mod.clear_cache()
    external_text = _sift_text(index, query="externaltoken", scope="wiki")
    assert "concepts/external.md" in external_text
    assert "[概念]" in external_text
    assert str(external) not in external_text
    assert str(tmp_path) not in external_text


def test_display_search_path_fallback_and_format_helpers():
    data = Path("/tmp/kb")
    wiki = Path("/tmp/kb/wiki")
    assert (
        _display_search_path(
            {"scope": "wiki", "path": str(wiki / "concepts" / "a.md")},
            data,
            wiki,
        )
        == "concepts/a.md"
    )
    assert (
        _display_search_path(
            {
                "scope": "daily",
                "path": str(data / "raw" / "sessions" / "2026-12-01" / "codex.md"),
            },
            data,
            wiki,
        )
        == "raw/sessions/2026-12-01/codex.md"
    )
    assert (
        _display_search_path(
            {"scope": "daily", "path": "/outside/secret/leak.md"},
            data,
            wiki,
        )
        == "leak.md"
    )
    assert (
        _display_search_path(
            {"scope": "wiki", "path": "/outside/../secret.md"},
            data,
            wiki,
        )
        == "secret.md"
    )

    wiki_hit = {
        "scope": "wiki",
        "path": str(wiki / "concepts" / "x.md"),
        "title": "标题\n第二行",
        "kind": "concept",
        "source": "",
        "day": "",
        "updated": "",
        "score": 7,
        "snippet": "",
        "projects": ["A", "B"],
    }
    assert _format_sift_search_hit(1, wiki_hit, data_root=data, wiki_root=wiki) == (
        "1. [概念] 标题 第二行 · 更新 未知 · concepts/x.md\n"
        "   项目：A、B · 匹配度 7"
    )
    daily_hit = {
        "scope": "daily",
        "path": str(data / "raw" / "sessions" / "2026-12-01" / "codex.md"),
        "title": "会话",
        "kind": "session",
        "source": "code\nx",
        "day": "",
        "updated": "",
        "score": 3,
        "snippet": "片段内容",
        "projects": [],
    }
    assert _format_sift_search_hit(2, daily_hit, data_root=data, wiki_root=wiki) == (
        "2. [每日笔记] 会话 · 未知日期 · raw/sessions/2026-12-01/codex.md\n"
        "   来源：code x · 匹配度 3\n"
        "   片段内容"
    )
    unknown_kind = dict(wiki_hit, kind="weird", title="未知", updated="2026-12-05")
    assert "[weird]" in _format_sift_search_hit(
        3, unknown_kind, data_root=data, wiki_root=wiki
    )

    empty = {"query": "x", "scope": "all", "hits": [], "truncated": False}
    assert _format_sift_search_result(
        empty,
        data_root=data,
        wiki_root=wiki,
        filter_summary="",
        limit=8,
    ) == "没有找到与「x」相关的内容。可以换更短的关键词再试。"
    assert _format_sift_search_result(
        empty,
        data_root=data,
        wiki_root=wiki,
        filter_summary="类型 待办",
        limit=8,
    ) == (
        "没有找到与「x」相关的内容。"
        "可以换更短的关键词，或放宽日期 / 来源 / 类型 / 项目筛选再试。"
    )
    truncated_payload = {
        "query": "x",
        "scope": "all",
        "hits": [wiki_hit],
        "truncated": True,
    }
    rendered = _format_sift_search_result(
        truncated_payload,
        data_root=data,
        wiki_root=wiki,
        filter_summary="类型 概念",
        limit=1,
    )
    assert rendered.startswith(
        "找到 1 条（范围：全部）：\n"
        "筛选：类型 概念\n"
        "结果已截断：仅显示前 1 条，可提高 limit（最多 50）或收窄筛选范围。\n"
        "\n"
        "1. [概念] 标题 第二行 · 更新 未知 · concepts/x.md"
    )


def test_sift_search_no_config_and_oserror_are_sanitized(tmp_path, monkeypatch):
    _set_env(monkeypatch)
    index = _unrelated_index(tmp_path)
    server = create_server(index)

    async def run_no_config():
        async with Client(server) as client:
            result = await client.call_tool("sift_search", {"query": "x"})
            tools = await client.list_tools()
            return result, tools

    result, tools = anyio.run(run_no_config)
    assert result.is_error is False
    assert _text(result) == (
        "当前未配置知识库，无法搜索。请先设置 SIFT_HOME（或 SIFT_VAULT）后重试。"
    )
    assert "sift_search" in {tool.name for tool in tools.tools}
    assert str(tmp_path) not in _text(result)

    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    recovered = _sift_text(index, query="searchword", limit=1)
    assert recovered.startswith("找到 1 条（范围：全部）：")

    original = search_mod.search

    def boom(*args, **kwargs):
        raise OSError("/secret/abs/path")

    monkeypatch.setattr(search_mod, "search", boom)
    server2 = create_server(index)

    async def run_oserror():
        async with Client(server2) as client:
            failed = await client.call_tool("sift_search", {"query": "searchword"})
            tools2 = await client.list_tools()
            return failed, tools2

    failed, tools2 = anyio.run(run_oserror)
    assert failed.is_error is False
    failed_text = _text(failed)
    assert failed_text == "搜索失败：读取知识库时出错，请检查访问权限后重试。"
    assert "/secret" not in failed_text
    assert str(tmp_path) not in failed_text
    assert "sift_search" in {tool.name for tool in tools2.tools}

    monkeypatch.setattr(search_mod, "search", original)
    recovered_again = _sift_text(index, query="searchword", limit=1)
    assert recovered_again.startswith("找到 1 条（范围：全部）：")


def test_sift_search_readonly_no_model_network_subprocess_or_gap_pilot(tmp_path, monkeypatch):
    import socket
    import subprocess
    import urllib.request

    from chatsift import api, gap_pilot, summarize

    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    config_root = tmp_path / "isolated-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    index = _unrelated_index(tmp_path)
    calls: list[str] = []

    def forbidden(label):
        def _fail(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"sift_search must not call {label}")

        return _fail

    monkeypatch.setattr(summarize, "summarize", forbidden("summarize"))
    monkeypatch.setattr(api, "chat", forbidden("api.chat"))
    monkeypatch.setattr(api, "list_models", forbidden("api.list_models"))
    monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess.Popen"))
    monkeypatch.setattr(subprocess, "run", forbidden("subprocess.run"))
    monkeypatch.setattr(socket.socket, "connect", forbidden("socket.connect"))
    monkeypatch.setattr(urllib.request, "urlopen", forbidden("urllib.urlopen"))
    monkeypatch.setattr(
        gap_pilot, "record_search", forbidden("gap_pilot.record_search")
    )

    def snapshot(root: Path):
        return [
            (
                str(path.relative_to(root)),
                path.read_bytes(),
                path.stat().st_mtime_ns,
            )
            for path in sorted(root.rglob("*"))
            if path.is_file()
        ]

    before = snapshot(base)
    config_existed = config_root.exists()
    results = [
        _call(index, "sift_search", query="searchword", limit=10),
        _call(index, "sift_search", query="searchword", scope="daily", kind="todo"),
        _call(index, "sift_search", query="  "),
        _call(index, "sift_search", query="searchword", date_from="bad"),
        _call(index, "sift_search", query="searchword", limit=0),
    ]
    for result in results:
        assert result.is_error is False
        assert _text(result)
    assert calls == []
    assert snapshot(base) == before
    assert config_root.exists() is config_existed
    assert not (config_root / "chatsift" / "gap-pilot").exists()
    assert not gap_pilot.gap_pilot_dir().exists()


def test_sift_search_reflects_file_updates_and_deletions(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    doc = _write(
        base / "raw" / "todo" / "2026-12-01.md",
        "---\ntitle: 缓存待办\nupdated: 2026-12-01\n---\n\ncacheword 旧内容\n",
    )
    index = _unrelated_index(tmp_path)

    first = _sift_text(index, query="cacheword")
    assert first.startswith("找到 1 条（范围：全部）：")
    assert "raw/todo/2026-12-01.md" in first
    assert "旧内容" in first
    assert _sift_text(index, query="cacheword") == first
    before_files = sorted(
        str(path.relative_to(base)) for path in base.rglob("*") if path.is_file()
    )

    doc.write_text(
        "---\ntitle: 缓存待办\nupdated: 2026-12-01\n---\n\ncacheword 新内容更长一些\n",
        encoding="utf-8",
    )
    updated = _sift_text(index, query="cacheword")
    assert "新内容" in updated
    assert "旧内容" not in updated

    doc.unlink()
    deleted = _sift_text(index, query="cacheword")
    assert deleted == "没有找到与「cacheword」相关的内容。可以换更短的关键词再试。"
    after_files = sorted(
        str(path.relative_to(base)) for path in base.rglob("*") if path.is_file()
    )
    assert after_files == [
        name for name in before_files if name != "raw/todo/2026-12-01.md"
    ]


def test_sift_search_json_output_fields_pagination_validation_and_no_abs_path(
    tmp_path, monkeypatch
):
    import json

    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    first_text = _sift_text(index, query="searchword", limit=3, format="json")
    first = json.loads(first_text)
    assert set(first) == {
        "query",
        "scope",
        "limit",
        "offset",
        "returned",
        "truncated",
        "next_offset",
        "filter_summary",
        "hits",
    }
    assert first["query"] == "searchword"
    assert first["scope"] == "all"
    assert first["limit"] == 3
    assert first["offset"] == 0
    assert first["returned"] == 3
    assert first["truncated"] is True
    assert first["next_offset"] == 3
    assert first["filter_summary"] == ""
    assert [hit["rank"] for hit in first["hits"]] == [1, 2, 3]
    for hit in first["hits"]:
        assert set(hit) == {
            "rank",
            "scope",
            "kind",
            "label",
            "title",
            "path",
            "date",
            "day",
            "updated",
            "source",
            "projects",
            "score",
            "snippet",
        }
        assert hit["path"] and not hit["path"].startswith("/")
        assert ".." not in hit["path"].split("/")
    paths: list[str] = []
    cursor = 0
    while True:
        page = json.loads(
            _sift_text(
                index,
                query="searchword",
                limit=3,
                offset=cursor,
                format="json",
            )
        )
        paths.extend(hit["path"] for hit in page["hits"])
        if not page["truncated"]:
            assert page["next_offset"] is None
            break
        assert page["next_offset"] == cursor + page["returned"]
        cursor = page["next_offset"]
    assert len(paths) == 9 and len(set(paths)) == 9
    assert "concepts/git-worktree.md" in paths
    assert "raw/sessions/2026-12-01/codex.md" in paths

    concept = json.loads(
        _sift_text(
            index, query="searchword", scope="wiki", kind="concept", limit=50, format="json"
        )
    )["hits"][0]
    assert concept["updated"] == "2026-12-05"
    assert concept["day"] == ""
    assert concept["date"] == "2026-12-05"
    assert concept["source"] == ""
    assert concept["projects"] == ["ChatSift"]
    assert concept["label"] == "概念"
    session = json.loads(
        _sift_text(
            index,
            query="searchword",
            scope="daily",
            source="codex",
            limit=50,
            format="json",
        )
    )["hits"][0]
    assert session["day"] == "2026-12-01"
    assert session["updated"] == "2026-12-01"
    assert session["date"] == "2026-12-01"
    assert session["source"] == "codex"
    assert session["label"] == "每日笔记"

    all_text = "\n".join(
        _sift_text(
            index,
            query="searchword",
            scope=scope,
            limit=50,
            format="json",
        )
        for scope in ("all", "wiki", "daily")
    )
    for forbidden in (str(tmp_path), str(base), "articles/", "bad.md", "hiddenmarker"):
        assert forbidden not in all_text

    assert _sift_text(index, query="searchword", format="bad") == "format 只能为 text 或 json。"
    for offset in (-1, -100):
        assert (
            _sift_text(index, query="searchword", offset=offset)
            == "offset 需为 ≥0 的整数。"
        )

    empty_page = json.loads(
        _sift_text(index, query="searchword", offset=99, limit=3, format="json")
    )
    assert empty_page["hits"] == []
    assert empty_page["returned"] == 0
    assert empty_page["truncated"] is False
    assert empty_page["next_offset"] is None


def test_sift_search_offset_text_pagination_and_ranks(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    page_two = _sift_text(index, query="searchword", limit=2, offset=3)
    assert page_two.startswith("找到 2 条（范围：全部，从第 4 条开始）：\n")
    hit_lines = [line for line in page_two.splitlines() if ". [" in line]
    assert len(hit_lines) == 2
    assert hit_lines[0].startswith("4. [")
    assert hit_lines[1].startswith("5. [")
    assert "结果已截断：当前从第 4 条起显示 2 条（limit=2，最多 50），下一页可传 offset=5。" in page_two

    last = _sift_text(index, query="searchword", limit=2, offset=8)
    assert last.startswith("找到 1 条（范围：全部，从第 9 条开始）：\n")
    assert "结果已截断" not in last

    # 默认文本（offset=0、无分面）与 P0 完全一致
    default = _sift_text(index, query="searchword", limit=1)
    assert default.startswith("找到 1 条（范围：全部）：\n")
    assert "结果已截断：仅显示前 1 条，可提高 limit（最多 50）或收窄筛选范围。\n\n1. [" in default


def test_sift_search_facets_and_filter_options_json_and_text(tmp_path, monkeypatch):
    import json

    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    payload = json.loads(
        _sift_text(
            index,
            query="searchword",
            limit=2,
            format="json",
            include_facets=True,
        )
    )
    assert payload["returned"] == 2
    assert payload["truncated"] is True
    assert payload["next_offset"] == 2
    facets = payload["facets"]
    assert facets["kind"] == {
        "session": 3,
        "concept": 1,
        "daily-source": 1,
        "entity": 1,
        "skill": 1,
        "synthesis": 1,
        "todo": 1,
    }
    assert facets["source"] == {"claude": 1, "codex": 1, "my-custom-source": 1}
    options = payload["filter_options"]
    assert [item["value"] for item in options["scopes"]] == ["wiki", "daily", "all"]
    assert options["scopes"][0] == {"value": "wiki", "label": "Wiki"}
    assert [item["value"] for item in options["kinds"]] == list(search_mod.SEARCH_KINDS)
    assert {item["value"]: item["count"] for item in options["kinds"]}["session"] == 3
    assert options["kinds"][0]["label"] == "概念"
    assert options["sources"] == [
        {"value": "claude", "count": 1},
        {"value": "codex", "count": 1},
        {"value": "my-custom-source", "count": 1},
    ]
    assert options["projects"] == [
        {"value": "ChatSift", "count": 4},
        {"value": "CollectBox", "count": 3},
    ]
    assert str(tmp_path) not in json.dumps(payload, ensure_ascii=False)

    text = _sift_text(index, query="searchword", limit=2, include_facets=True)
    assert "分面·类型：" in text and "每日笔记 3" in text and "概念 1" in text
    assert "分面·来源：" in text and "codex 1" in text
    assert "过滤选项·项目：ChatSift 4、CollectBox 3" in text
    assert "结果已截断：仅显示前 2 条" in text


def test_sift_search_saved_defaults_apply_to_schema_and_calls(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)
    monkeypatch.setenv("SIFT_MCP_SEARCH_SCOPE", "wiki")
    monkeypatch.setenv("SIFT_MCP_SEARCH_LIMIT", "2")

    async def run():
        async with Client(create_server(index)) as client:
            tools = await client.list_tools()
            result = await client.call_tool("sift_search", {"query": "searchword"})
            override = await client.call_tool(
                "sift_search",
                {"query": "searchword", "scope": "daily", "limit": 50},
            )
            return tools, result, override

    tools, result, override = anyio.run(run)
    tool = next(item for item in tools.tools if item.name == "sift_search")
    properties = (tool.input_schema or {}).get("properties", {})
    assert properties["scope"].get("default") == "wiki"
    assert properties["limit"].get("default") == 2
    assert "默认 wiki" in (tool.description or "")
    assert "默认 2" in (tool.description or "")
    text = _text(result)
    assert text.startswith("找到 2 条（范围：Wiki）：")
    assert "raw/sessions" not in text
    assert "结果已截断：仅显示前 2 条，可提高 limit（最多 50）或收窄筛选范围。" in text
    override_text = _text(override)
    assert override_text.startswith("找到 5 条（范围：每日笔记）：")

    # 非法持久化值回退内置默认 all / 8
    monkeypatch.setenv("SIFT_MCP_SEARCH_SCOPE", "bad")
    monkeypatch.setenv("SIFT_MCP_SEARCH_LIMIT", "99")

    async def run_fallback():
        async with Client(create_server(index)) as client:
            return await client.list_tools()

    fallback = anyio.run(run_fallback)
    tool2 = next(item for item in fallback.tools if item.name == "sift_search")
    properties2 = (tool2.input_schema or {}).get("properties", {})
    assert properties2["scope"].get("default") == "all"
    assert properties2["limit"].get("default") == 8


def test_sift_search_filters_resource_and_template_prompt(tmp_path, monkeypatch):
    base = _knowledge_env(tmp_path, monkeypatch)
    _build_search_kb(base)
    index = _unrelated_index(tmp_path)

    async def run():
        async with Client(create_server(index)) as client:
            resource = await client.read_resource("siftsearch://filters")
            prompt = await client.get_prompt(
                "sift_search_template", {"topic": "部署流程", "scope": "daily"}
            )
            return resource, prompt

    resource, prompt = anyio.run(run)
    resource_text = "\n".join(item.text for item in resource.contents)
    for keyword in (
        "sift_search",
        "scope=all",
        "limit=8",
        "`wiki`",
        "`daily`",
        "`all`",
        "`session`",
        "`todo`",
        "`daily-source`",
        "include_facets",
        "next_offset",
        "date_from",
        "exclude_sources",
    ):
        assert keyword in resource_text, keyword
    assert str(tmp_path) not in resource_text
    assert prompt.messages
    prompt_text = prompt.messages[0].content.text
    for keyword in (
        "sift_search",
        "部署流程",
        "daily",
        "format=\"json\"",
        "include_facets=true",
        "offset",
        "next_offset",
        "wiki_read",
        "出处",
        "日志或遥测",
    ):
        assert keyword in prompt_text, keyword


def test_bearer_token_middleware_and_http_app(tmp_path):
    from chatsift.mcp_server import BearerTokenMiddleware, _build_http_app

    index = _build_index(tmp_path)
    server = create_server(index)
    with_token = _build_http_app(server, host="127.0.0.1", path="/mcp", token="secret-token")
    assert isinstance(with_token, BearerTokenMiddleware)
    without_token = _build_http_app(server, host="127.0.0.1", path="/mcp")
    assert not isinstance(without_token, BearerTokenMiddleware)

    called: list[str] = []

    async def downstream(scope, receive, send):
        called.append(scope.get("type", ""))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = BearerTokenMiddleware(downstream, " secret-token ")

    async def invoke(headers, scope_type="http"):
        messages: list[dict[str, object]] = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        scope = {
            "type": scope_type,
            "method": "POST",
            "path": "/mcp",
            "query_string": b"",
            "headers": headers,
        }
        await middleware(scope, receive, send)
        return messages

    missing = anyio.run(invoke, [])
    assert missing[0]["status"] == 401
    start_headers = dict(missing[0]["headers"])
    assert b"www-authenticate" in start_headers
    body = missing[1]["body"]
    assert b"invalid_token" in body
    assert called == []

    wrong = anyio.run(invoke, [(b"authorization", b"Bearer nope")])
    assert wrong[0]["status"] == 401
    assert called == []

    wrong_scheme = anyio.run(invoke, [(b"authorization", b"Basic secret-token")])
    assert wrong_scheme[0]["status"] == 401
    assert called == []

    allowed = anyio.run(invoke, [(b"authorization", b"Bearer secret-token")])
    assert allowed[0]["status"] == 200
    assert allowed[1]["body"] == b"ok"
    assert called == ["http"]

    lifespan = anyio.run(invoke, [], "lifespan")
    assert lifespan[0]["status"] == 200
    assert called == ["http", "lifespan"]
