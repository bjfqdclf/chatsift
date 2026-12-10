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
    assert names == {"wiki_search", "wiki_read", "wiki_list", "wiki_links", "wiki_recent"}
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
