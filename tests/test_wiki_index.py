"""wiki_index 测试：扫描、检索、双链与增量刷新。"""

from datetime import date

from chatsift.wiki_index import WikiIndex, wiki_root

GIT_PAGE = """\
---
title: Git 双推送配置
type: skill
tags: [git, workflow, remote]
sources:
  - DailySiftWiki/2026-11-30.md
updated: 2026-11-30
---

## 一句话

给 origin 挂多个 pushurl，使一条命令同时推 GitHub 和 GitLab。

## 要点

- `git remote set-url --add --push origin <url>` 给 origin 挂多个推送地址。
- 推送失败时 GitHub 那侧可能已经成功。

## 常见问题

- 问：为什么能同时推？
  答：因为配置了多个 pushurl，见 [[chatsift-hook-driven-summary]]。
"""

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
- 同一天同一来源后写覆盖。
"""

IMAGE_PAGE = """\
---
title: MiniMax 文生图适配
type: concept
tags:
  - minimax
  - image
updated: 2026-11-20
---

## 一句话

二段式文生图接口，先提交任务再轮询结果。
"""


def _build(tmp_path):
    root = tmp_path / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "skills").mkdir(parents=True)
    (root / "concepts" / "chatsift-hook-driven-summary.md").write_text(HOOK_PAGE, encoding="utf-8")
    (root / "concepts" / "minimax-image-generation-adapter.md").write_text(
        IMAGE_PAGE, encoding="utf-8"
    )
    (root / "skills" / "git-dual-push.md").write_text(GIT_PAGE, encoding="utf-8")
    (root / "index.md").write_text("---\ntitle: 索引\n---\n\n- [[git-dual-push]]\n", encoding="utf-8")
    (root / "log.md").write_text("- 2026-12-03 编译\n", encoding="utf-8")
    (root / ".backups" / "20261203-100000" / "skills").mkdir(parents=True)
    (root / ".backups" / "20261203-100000" / "skills" / "git-dual-push.md").write_text(
        "旧版本", encoding="utf-8"
    )
    (root / "notes").mkdir()
    (root / "notes" / "random.md").write_text("不在 concepts/skills 下的文件", encoding="utf-8")
    return root


def test_pages_scan_skips_index_log_backups_and_foreign_dirs(tmp_path):
    index = WikiIndex(_build(tmp_path))
    pages = index.pages()

    assert [page.relative for page in pages] == [
        "concepts/chatsift-hook-driven-summary.md",
        "concepts/minimax-image-generation-adapter.md",
        "skills/git-dual-push.md",
    ]
    git = index.get("skills/git-dual-push.md")
    assert git is not None
    assert git.title == "Git 双推送配置"
    assert git.kind == "skill"
    assert git.tags == ("git", "workflow", "remote")
    assert git.sources == ("DailySiftWiki/2026-11-30.md",)
    assert "pushurl" in git.body


def test_get_accepts_relative_stem_wikilink_and_rejects_traversal(tmp_path):
    index = WikiIndex(_build(tmp_path))

    assert index.get("skills/git-dual-push").relative == "skills/git-dual-push.md"
    assert index.get("git-dual-push").relative == "skills/git-dual-push.md"
    assert index.get("[[git-dual-push]]").relative == "skills/git-dual-push.md"
    assert index.get("SiftWiki/concepts/minimax-image-generation-adapter.md").kind == "concept"
    assert index.get("Git 双推送配置").relative == "skills/git-dual-push.md"
    assert index.get("../../etc/passwd") is None
    assert index.get("concepts/不存在") is None
    assert index.get("") is None


def test_get_without_refresh_reuses_loaded_pages(tmp_path, monkeypatch):
    """批量解析双链时不该为每个链接重扫目录。"""
    index = WikiIndex(_build(tmp_path))
    index.refresh()
    calls: list[int] = []
    monkeypatch.setattr(index, "refresh", lambda: calls.append(1))

    assert index.get("[[git-dual-push]]", refresh=False).relative == "skills/git-dual-push.md"
    assert index.get("concepts/不存在", refresh=False) is None
    assert calls == []


def test_search_ranks_tag_and_title_above_body_mention(tmp_path):
    index = WikiIndex(_build(tmp_path))
    hits = index.search("git")

    assert hits, "应命中 Git 页"
    assert hits[0].relative == "skills/git-dual-push.md"
    assert hits[0].score >= 8
    assert "pushurl" in hits[0].snippet


def test_search_uses_bigrams_for_chinese_without_exact_phrase(tmp_path):
    index = WikiIndex(_build(tmp_path))
    hits = index.search("双推配置")

    assert hits
    assert hits[0].relative == "skills/git-dual-push.md"


def test_search_supports_filters_and_limit(tmp_path):
    index = WikiIndex(_build(tmp_path))

    only_concept = index.search("chatsift", kind="概念")
    assert only_concept
    assert all(hit.kind == "concept" for hit in only_concept)

    tagged = index.search("总结", tags=["hooks"])
    assert [hit.relative for hit in tagged] == ["concepts/chatsift-hook-driven-summary.md"]

    assert index.search("pushurl", tags=["image"]) == []
    assert index.search("git", kind="skill", limit=1)[0].relative == "skills/git-dual-push.md"
    assert index.search("") == []


def test_snippet_is_truncated(tmp_path):
    index = WikiIndex(_build(tmp_path))
    hits = index.search("pushurl")
    assert hits
    assert len(hits[0].snippet) < len(index.get(hits[0].relative).body)


def test_refresh_picks_up_new_and_removed_pages(tmp_path):
    root = _build(tmp_path)
    index = WikiIndex(root)
    assert index.stats().total == 3

    (root / "skills" / "cloudkit.md").write_text(
        "---\ntitle: CloudKit 部署\ntype: skill\ntags: [cloudkit]\nupdated: 2026-12-04\n---\n\n正文\n",
        encoding="utf-8",
    )
    assert index.stats().total == 4
    assert index.get("cloudkit").title == "CloudKit 部署"

    (root / "concepts" / "minimax-image-generation-adapter.md").unlink()
    assert index.get("minimax-image-generation-adapter") is None
    assert index.stats().total == 3


def test_links_reports_out_back_sources_and_missing(tmp_path):
    index = WikiIndex(_build(tmp_path))

    git_links = index.links("git-dual-push")
    assert git_links is not None
    assert [page.relative for page in git_links.out] == [
        "concepts/chatsift-hook-driven-summary.md"
    ]
    assert git_links.back == ()
    assert git_links.sources == ("DailySiftWiki/2026-11-30.md",)

    hook_links = index.links("chatsift-hook-driven-summary")
    assert hook_links is not None
    assert [page.relative for page in hook_links.back] == ["skills/git-dual-push.md"]

    assert index.links("不存在") is None


def test_links_lists_broken_wikilinks(tmp_path):
    root = _build(tmp_path)
    (root / "concepts" / "dangling.md").write_text(
        "---\ntitle: 悬空链接\ntype: concept\nupdated: 2026-12-01\n---\n\n见 [[根本没这页]]\n",
        encoding="utf-8",
    )
    index = WikiIndex(root)
    links = index.links("dangling")
    assert links is not None
    assert links.missing == ("根本没这页",)


def test_recent_filters_by_updated_date(tmp_path):
    index = WikiIndex(_build(tmp_path))

    assert [page.relative for page in index.recent(days=7, today=date(2026, 12, 5))] == [
        "concepts/chatsift-hook-driven-summary.md",
        "skills/git-dual-push.md",
    ]
    assert [page.relative for page in index.recent(days=1, today=date(2026, 12, 5))] == []
    assert [page.relative for page in index.recent(days=2, today=date(2026, 12, 5))] == [
        "concepts/chatsift-hook-driven-summary.md"
    ]
    assert len(index.recent(days=30, today=date(2026, 12, 5))) == 3


def test_stats_counts_kinds_tags_and_latest(tmp_path):
    stats = WikiIndex(_build(tmp_path)).stats()

    assert stats.total == 3
    assert stats.concepts == 2
    assert stats.skills == 1
    assert stats.latest == "2026-12-03"
    assert dict(stats.tags)["git"] == 1


def test_missing_root_is_an_empty_index(tmp_path):
    index = WikiIndex(tmp_path / "根本没有")
    assert index.pages() == []
    assert index.search("随便") == []
    assert index.get("x") is None
    assert index.stats().total == 0


def test_wiki_root_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_WIKI_DIR", str(tmp_path / "自定义"))
    assert wiki_root() == tmp_path / "自定义"


def test_indexes_entities_and_synthesis(tmp_path):
    root = tmp_path / "wiki"
    for relative, kind, title in (
        ("entities/anthropic.md", "entity", "Anthropic"),
        ("synthesis/ios-vs-android.md", "synthesis", "iOS 与 Android 对比"),
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"---\ntitle: {title}\ntype: {kind}\ntags: [对比]\nupdated: 2026-12-05\n---\n\n正文。\n",
            encoding="utf-8",
        )

    index = WikiIndex(root)
    stats = index.stats()

    assert index.get("anthropic").kind == "entity"
    assert index.get("ios-vs-android").kind == "synthesis"
    assert stats.total == 2
    assert stats.entities == 1
    assert stats.syntheses == 1
    assert stats.kind_text() == "实体 1 / 合成 1"
