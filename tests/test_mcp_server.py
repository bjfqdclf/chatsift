"""mcp_server 测试：用 SDK 的内存客户端直接连服务器对象，不起进程、不占端口。"""

from datetime import date, timedelta

import anyio
from mcp import Client

from chatsift.mcp_server import SERVER_NAME, create_server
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
    }
    for tool in result.tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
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
