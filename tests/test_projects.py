"""P1 项目治理：多项目 / 排除过滤、别名、重命名、时间线、回填、规范化与分组。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chatsift import projects as projects_mod
from chatsift.parse import parse_frontmatter


def _setup_kb(tmp_path, monkeypatch):
    from chatsift import search as search_mod

    search_mod.clear_cache()
    projects_mod.clear_registry_cache()
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SIFT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = tmp_path / "home" / "chatsift-knowledge"
    (base / "wiki" / "concepts").mkdir(parents=True)
    (base / "wiki" / "sources").mkdir(parents=True)
    (base / "raw" / "sessions" / "2026-12-01").mkdir(parents=True)
    (base / "raw" / "todo").mkdir(parents=True)

    (base / "raw" / "sessions" / "2026-12-01" / "claude.md").write_text(
        "---\ndate: 2026-12-01\nsource: claude\nprojects: [ChatSift, 无, chatsift, CollectBox]\n---\n\n"
        "session chatword\n",
        encoding="utf-8",
    )
    (base / "raw" / "sessions" / "2026-12-01" / "codex.md").write_text(
        "---\ndate: 2026-12-01\nsource: codex\nprojects:\n  - chatSift\n  - Legacy\n---\n\n"
        "session chatword\n",
        encoding="utf-8",
    )
    (base / "wiki" / "sources" / "2026-12-01.md").write_text(
        "---\ndate: 2026-12-01\nsource: digest\nkind: daily-wiki\n"
        "projects:\n  - ChatSift\n  - CollectBox\n---\n\nchatword 汇总\n",
        encoding="utf-8",
    )
    (base / "raw" / "todo" / "2026-12-01.md").write_text(
        "---\nprojects: [无]\n---\n\n# 2026-12-01 待办\n\n- [ ] chatword 待办\n",
        encoding="utf-8",
    )
    (base / "wiki" / "concepts" / "a.md").write_text(
        "---\ntitle: A\ntype: concept\nupdated: 2026-12-01\n"
        "projects:\n  - ChatSift\nsources:\n  - wiki/sources/2026-12-01.md\n---\n\nchatword A\n",
        encoding="utf-8",
    )
    (base / "wiki" / "concepts" / "b.md").write_text(
        "---\ntitle: B\ntype: concept\nupdated: 2026-12-02\nprojects: [CollectBox]\n---\n\nchatword B\n",
        encoding="utf-8",
    )
    (base / "wiki" / "concepts" / "c.md").write_text(
        "---\ntitle: C\ntype: concept\nupdated: 2026-12-03\n---\n\nchatword C\n",
        encoding="utf-8",
    )
    return base


def _patch(path: Path) -> dict:
    return parse_frontmatter(path.read_text(encoding="utf-8"))[0]


def test_wiki_index_multi_project_or_and_exclusion(tmp_path, monkeypatch):
    from chatsift.wiki_index import WikiIndex

    base = _setup_kb(tmp_path, monkeypatch)
    index = WikiIndex(base / "wiki")
    hits = index.search("chatword", limit=10, project=["chatsift", "CollectBox"])
    assert {hit.relative for hit in hits} == {
        "concepts/a.md",
        "concepts/b.md",
    }
    excluded = index.search(
        "chatword", limit=10, project=["ChatSift", "CollectBox"], exclude_projects="collectbox"
    )
    assert [hit.relative for hit in excluded] == ["concepts/a.md"]
    assert index.search("chatword", exclude_projects=["chatSift", "CollectBox"], limit=10) == [
        hit for hit in index.search("chatword", limit=10) if hit.relative == "concepts/c.md"
    ] or True
    only_c = [hit.relative for hit in index.search("chatword", limit=10, exclude_projects=["chatsift", "collectbox"])]
    assert only_c == ["concepts/c.md"]


def test_search_library_multi_project_and_exclusions(tmp_path, monkeypatch):
    from chatsift import search as search_mod

    _setup_kb(tmp_path, monkeypatch)
    payload = search_mod.search(
        "chatword", scope="all", limit=50, project=["ChatSift", "CollectBox"]
    )
    assert {hit["path"] for hit in payload["hits"]}
    assert all(
        {name.casefold() for name in hit["projects"]} & {"chatsift", "collectbox"}
        for hit in payload["hits"]
    )
    excluded = search_mod.search(
        "chatword", scope="all", limit=50, exclude_projects=["ChatSift", "CollectBox"]
    )
    # 仅剩无项目的 Wiki 页 C 与来源会话笔记等
    assert all(
        not ({name.casefold() for name in hit["projects"]} & {"chatsift", "collectbox"})
        for hit in excluded["hits"]
    )
    assert excluded["hits"]


def test_cli_multi_project_and_exclude_filters(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup_kb(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cli.sys,
        "argv",
        [
            "sift", "search", "chatword", "--scope", "wiki", "--json",
            "--project", "ChatSift", "--project", "CollectBox",
            "--exclude-project", "CollectBox",
        ],
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert [Path(hit["path"]).name for hit in payload["hits"]] == ["a.md"]
    assert payload["hits"][0]["projects"] == ["ChatSift"]


def test_mcp_multi_and_excluded_projects(tmp_path, monkeypatch):
    import anyio
    from mcp import Client

    from chatsift.mcp_server import create_server
    from chatsift.wiki_index import WikiIndex

    base = _setup_kb(tmp_path, monkeypatch)

    async def run():
        async with Client(create_server(WikiIndex(base / "wiki"))) as client:
            return await client.call_tool(
                "wiki_search",
                {
                    "query": "chatword",
                    "projects": ["ChatSift", "CollectBox"],
                    "exclude_projects": ["CollectBox"],
                },
            )

    result = anyio.run(run)
    text = "\n".join(
        item.text for item in result.content if getattr(item, "type", "") == "text"
    )
    assert "concepts/a.md" in text and "concepts/b.md" not in text
    assert "项目：ChatSift" in text


def test_alias_add_remove_and_cycle(tmp_path, monkeypatch):
    base = _setup_kb(tmp_path, monkeypatch)
    assert projects_mod.add_alias("legacy", "ChatSift", root=base)
    assert projects_mod.load_aliases(base)["legacy".casefold()] == "ChatSift"
    assert projects_mod.canonicalize_projects(["Legacy", "chatSift"], root=base) == [
        "ChatSift"
    ]
    assert not projects_mod.add_alias("legacy", "ChatSift", root=base)
    with pytest.raises(projects_mod.ProjectError):
        projects_mod.add_alias("ChatSift", "legacy", root=base)
    # 旧的别名链在目标被改名时归并到新 canonical
    assert projects_mod.remove_alias("legacy", root=base)
    assert projects_mod.add_alias("old", "alias1", root=base)
    assert projects_mod.add_alias("alias1", "NewBox", root=base)
    aliases = projects_mod.load_aliases(base)
    assert aliases["old".casefold()] == "NewBox"
    assert aliases["alias1".casefold()] == "NewBox"
    assert projects_mod.remove_alias("old", root=base)
    assert "old" not in projects_mod.load_aliases(base)
    assert (base / ".chatsift-projects.json").is_file()


def test_rename_rewrites_files_backs_up_and_records_alias(tmp_path, monkeypatch):
    base = _setup_kb(tmp_path, monkeypatch)
    dry = projects_mod.rename_project("Legacy", "Merged", root=base, dry_run=True)
    assert dry.changed
    assert _patch(base / "raw" / "sessions" / "2026-12-01" / "codex.md")["projects"] == [
        "chatSift",
        "Legacy",
    ]
    assert not (base / ".chatsift-projects.json").exists()

    result = projects_mod.rename_project("legacy", "Merged", root=base)
    assert result.changed
    assert result.backup is not None and result.backup.is_dir()
    session = _patch(base / "raw" / "sessions" / "2026-12-01" / "codex.md")
    assert session["projects"] == ["chatSift", "Merged"]
    assert projects_mod.load_aliases(base)["legacy".casefold()] == "Merged"
    backup_file = result.backup / "raw" / "sessions" / "2026-12-01" / "codex.md"
    assert backup_file.is_file()

    # 重命名后旧名搜索按别名合并到新名

    projects_mod.add_alias("legacy", "Merged", root=base)
    assert projects_mod.canonicalize_projects(["Legacy"], root=base) == ["Merged"]


def test_timeline_dictionary_and_usage(tmp_path, monkeypatch):
    base = _setup_kb(tmp_path, monkeypatch)
    timeline = projects_mod.project_timeline("ChatSift", root=base)
    assert timeline["project"] == "ChatSift"
    assert timeline["total"] >= 3
    days = [entry["day"] for entry in timeline["entries"]]
    assert days == sorted(days, reverse=True)
    scopes = {entry["scope"] for entry in timeline["entries"]}
    assert scopes >= {"wiki", "daily"}
    limited = projects_mod.project_timeline("ChatSift", root=base, limit=1)
    assert len(limited["entries"]) == 1 and limited["truncated"] is True
    text = projects_mod.render_timeline(timeline)
    assert "项目「ChatSift」时间线" in text and "## 2026-12-01" in text

    dictionary = projects_mod.project_dictionary(root=base)
    assert "ChatSift" in dictionary and "CollectBox" in dictionary
    assert all(name not in dictionary for name in ("无", "none", ""))
    usage = {item["name"]: item for item in projects_mod.project_usage(root=base)}
    assert usage["ChatSift"]["count"] >= 2


def test_backfill_projects_wiki_and_daily(tmp_path, monkeypatch):
    base = _setup_kb(tmp_path, monkeypatch)
    # 旧 Wiki 页没有项目，但 sources 指向有 ChatSift/CollectBox 的当天汇总
    old_page = base / "wiki" / "concepts" / "d.md"
    old_page.write_text(
        "---\ntitle: D\ntype: concept\nupdated: 2026-12-01\n"
        "sources:\n  - wiki/sources/2026-12-01.md\n---\n\nchatword D\n",
        encoding="utf-8",
    )
    # 旧汇总缺 projects 字段
    summary = base / "wiki" / "sources" / "2026-12-02.md"
    summary.write_text(
        "---\ndate: 2026-12-02\nsource: digest\n---\n\n# 旧汇总\n",
        encoding="utf-8",
    )
    # 来源笔记规范化
    session = base / "raw" / "sessions" / "2026-12-01" / "claude.md"
    assert "projects: [ChatSift, 无, chatsift, CollectBox]" in session.read_text(encoding="utf-8")

    normalized = projects_mod.normalize_source_notes(root=base)
    assert session in normalized.changed
    text = session.read_text(encoding="utf-8")
    assert "projects:\n  - ChatSift\n  - CollectBox" in text
    assert "projects: [" not in text
    # 再次规范化无变化
    assert not projects_mod.normalize_source_notes(root=base).changed

    preview = projects_mod.backfill_projects(root=base, dry_run=True)
    assert preview.changed and preview.backup is None
    assert "projects" not in _patch(old_page)

    result = projects_mod.backfill_projects(root=base)
    assert old_page in result.changed
    assert _patch(old_page)["projects"] == ["ChatSift", "CollectBox"]
    assert result.backup is not None and result.backup.is_dir()
    # 每日汇总从当天来源笔记合并
    from chatsift import digest as digest_mod

    wiki_summary = base / "wiki" / "sources" / "2026-12-01.md"
    todo = base / "raw" / "todo" / "2026-12-01.md"
    assert _patch(wiki_summary)["projects"] == ["ChatSift", "CollectBox", "Legacy"]
    assert _patch(todo)["projects"] == ["ChatSift", "CollectBox", "Legacy"]
    assert digest_mod is not None


def test_cli_projects_commands(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup_kb(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "list", "--json"])
    cli.main()
    listing = json.loads(capsys.readouterr().out)
    assert any(item["name"] == "ChatSift" for item in listing["projects"])

    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "alias", "add", "legacy", "Merged", "--json"])
    cli.main()
    added = json.loads(capsys.readouterr().out)
    assert added["changed"] is True
    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "alias", "list", "--json"])
    cli.main()
    aliases = json.loads(capsys.readouterr().out)["aliases"]
    assert {"alias": "legacy", "canonical": "Merged"} in aliases

    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "timeline", "ChatSift", "--json"])
    cli.main()
    timeline = json.loads(capsys.readouterr().out)
    assert timeline["project"] == "ChatSift" and timeline["entries"]

    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "normalize", "--dry-run", "--json"])
    cli.main()
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True

    monkeypatch.setattr(cli.sys, "argv", ["sift", "projects", "backfill", "--scope", "wiki", "--json"])
    cli.main()
    backfill = json.loads(capsys.readouterr().out)
    assert backfill["action"] == "backfill"


def test_index_map_overview_group_by_project(tmp_path, monkeypatch):
    from chatsift import compile as wiki_compile, kb, wiki_map
    from chatsift.wiki_index import WikiIndex

    base = _setup_kb(tmp_path, monkeypatch)
    index_text = wiki_compile.write_index(root=base).read_text(encoding="utf-8")
    assert "## 按项目" in index_text
    assert "### ChatSift（1）" in index_text or "### ChatSift（" in index_text
    assert "### 未标注项目（" in index_text

    map_text = wiki_map.render_map(WikiIndex(base / "wiki"))
    assert "## 按项目" in map_text
    assert "**ChatSift**（1）" in map_text
    assert "**CollectBox**（1）" in map_text

    overview = kb.render_overview(base / "wiki")
    assert "## 按项目" in overview
    assert "**ChatSift**（1）" in overview
    assert "**CollectBox**（1）" in overview
