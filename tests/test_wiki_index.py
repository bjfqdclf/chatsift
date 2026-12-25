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


def test_snapshot_uses_mtime_ns_and_size_and_tracks_page_changes(tmp_path):
    import os

    root = _build(tmp_path)
    index = WikiIndex(root)
    first = index.snapshot()
    base = root / "concepts" / "minimax-image-generation-adapter.md"

    assert first == index.snapshot()
    assert first[0] == str(root)
    entries = dict(
        (rel, (mtime, size)) for rel, mtime, size, _digest in first[1]
    )
    assert set(entries) == {
        "concepts/chatsift-hook-driven-summary.md",
        "concepts/minimax-image-generation-adapter.md",
        "skills/git-dual-push.md",
    }
    stat = base.stat()
    assert entries["concepts/minimax-image-generation-adapter.md"] == (stat.st_mtime_ns, stat.st_size)
    assert all(len(digest) == 64 for _, _, _, digest in first[1])
    assert [rel for rel, _, _, _ in first[1]] == sorted(entries)

    # 同长度内容改写 + 显式不同纳秒 mtime：只有 mtime_ns 能察觉变化
    same_size = base.read_text(encoding="utf-8").replace("二段式", "三段式", 1)
    inner_ns = stat.st_mtime_ns + 1_000_000_000
    base.write_text(same_size, encoding="utf-8")
    os.utime(base, ns=(inner_ns, inner_ns))
    changed = index.snapshot()
    assert changed != first
    changed_entries = dict(
        (rel, (mtime, size)) for rel, mtime, size, _digest in changed[1]
    )
    assert changed_entries["concepts/minimax-image-generation-adapter.md"][0] == inner_ns

    # 新增 / 删除 / 改名都会改变签名
    added = root / "skills" / "cloudkit.md"
    added.write_text("---\ntitle: CloudKit\ntype: skill\n---\n\n正文\n", encoding="utf-8")
    after_add = index.snapshot()
    assert after_add != changed
    assert "skills/cloudkit.md" in {rel for rel, _, _, _ in after_add[1]}

    git = root / "skills" / "git-dual-push.md"
    git.unlink()
    after_delete = index.snapshot()
    assert after_delete != after_add
    assert "skills/git-dual-push.md" not in {rel for rel, _, _, _ in after_delete[1]}

    added.rename(root / "skills" / "cloudkit-renamed.md")
    after_rename = index.snapshot()
    assert after_rename != after_delete
    rels = {rel for rel, _, _, _ in after_rename[1]}
    assert "skills/cloudkit-renamed.md" in rels and "skills/cloudkit.md" not in rels


def test_snapshot_detects_rewrite_with_same_mtime_ns_and_size(tmp_path):
    import os

    root = _build(tmp_path)
    index = WikiIndex(root)
    page = root / "concepts" / "minimax-image-generation-adapter.md"
    before = index.snapshot()
    original = page.read_text(encoding="utf-8")
    stat = page.stat()

    rewritten = original.replace("二段式", "三段式", 1)
    assert len(rewritten.encode("utf-8")) == stat.st_size
    page.write_text(rewritten, encoding="utf-8")
    os.utime(page, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert page.stat().st_mtime_ns == stat.st_mtime_ns
    assert page.stat().st_size == stat.st_size

    after = index.snapshot()
    assert after != before
    assert index.refresh_with_signature() == after
    refreshed = index.get("minimax-image-generation-adapter")
    assert refreshed is not None and "三段式" in refreshed.body


def test_snapshot_ignores_unindexed_and_filtered_files(tmp_path):
    root = _build(tmp_path)
    index = WikiIndex(root)
    baseline = index.snapshot()

    (root / "index.md").write_text("---\ntitle: 新索引\n---\n\n改了很多内容\n", encoding="utf-8")
    (root / "log.md").write_text("- 新增一行日志\n", encoding="utf-8")
    backup = root / ".backups" / "20261224-100000" / "concepts" / "a.md"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text("备份页", encoding="utf-8")
    (root / "notes" / "random.md").write_text("外部目录改了很多内容", encoding="utf-8")
    (root / "concepts" / "not-md.txt").write_text("非 md", encoding="utf-8")

    assert index.snapshot() == baseline


def test_snapshot_is_stable_for_missing_and_empty_roots(tmp_path):
    missing = WikiIndex(tmp_path / "没有这个目录")
    assert missing.snapshot() == (str(tmp_path / "没有这个目录"), ())
    assert missing.snapshot() == missing.snapshot()

    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    empty = WikiIndex(empty_root)
    assert empty.snapshot() == (str(empty_root), ())
    assert empty.snapshot() == empty.snapshot()

    (empty_root / "index.md").write_text("仅索引", encoding="utf-8")
    (empty_root / ".backups").mkdir()
    (empty_root / ".backups" / "x.md").write_text("备份", encoding="utf-8")
    assert empty.snapshot() == (str(empty_root), ())


def test_snapshot_does_not_parse_pages(tmp_path, monkeypatch):
    index = WikiIndex(_build(tmp_path))

    def fail_load(relative):
        raise AssertionError(f"snapshot 不应解析页面: {relative}")

    monkeypatch.setattr(index, "_load", fail_load)
    _, entries = index.snapshot()
    assert len(entries) == 3


def test_refresh_and_signature_share_single_zero_body_scan(tmp_path, monkeypatch):
    index = WikiIndex(_build(tmp_path))
    scans: list[int] = []
    loads: list[str] = []
    original_scan = index._scan
    original_load = index._load

    def counting_scan():
        scans.append(1)
        return original_scan()

    def counting_load(relative):
        loads.append(relative)
        return original_load(relative)

    monkeypatch.setattr(index, "_scan", counting_scan)
    monkeypatch.setattr(index, "_load", counting_load)

    signature = index.refresh_with_signature()
    assert scans == [1]
    assert loads and len(loads) == 3
    assert signature == index._signature(index._files, index._digests)

    # 无变化时再用签名刷新只扫描一次且不重读任何页面
    loads.clear()
    assert index.refresh_with_signature() == signature
    assert scans == [1, 1]
    assert loads == []

    index.refresh()
    assert scans == [1, 1, 1]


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


def _write_projects_page(root, relative, *, title, projects_line, body):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    projects = f"projects:\n{projects_line}\n" if projects_line else ""
    path.write_text(
        "---\n"
        f"title: {title}\n"
        "type: concept\n"
        f"{projects}"
        "updated: 2026-12-05\n"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )


def test_search_projects_exposed_and_filtered_before_limit(tmp_path):
    root = tmp_path / "SiftWiki"
    _write_projects_page(
        root,
        "concepts/a.md",
        title="Alpha 页",
        projects_line="  - ChatSift\n  - 无",
        body="共享关键词 lowscore",
    )
    _write_projects_page(
        root,
        "concepts/b.md",
        title="Beta 页",
        projects_line="  - CollectBox",
        body="共享关键词",
    )
    _write_projects_page(
        root,
        "concepts/c.md",
        title="Gamma 页",
        projects_line="",
        body="共享关键词",
    )
    index = WikiIndex(root)

    pages = {page.relative: page for page in index.pages()}
    assert pages["concepts/a.md"].projects == ("ChatSift",)
    assert pages["concepts/b.md"].projects == ("CollectBox",)
    assert pages["concepts/c.md"].projects == ()

    unfiltered = index.search("共享关键词", limit=10)
    assert {hit.relative for hit in unfiltered} == {
        "concepts/a.md",
        "concepts/b.md",
        "concepts/c.md",
    }
    by_relative = {hit.relative: hit for hit in unfiltered}
    assert by_relative["concepts/a.md"].projects == ("ChatSift",)
    assert by_relative["concepts/c.md"].projects == ()

    matched = index.search("共享关键词", project="chatsift")
    assert [hit.relative for hit in matched] == ["concepts/a.md"]
    assert matched[0].projects == ("ChatSift",)
    assert [hit.relative for hit in index.search("共享关键词", project="COLLECTBOX")] == [
        "concepts/b.md"
    ]
    assert index.search("共享关键词", project="不存在") == []
    for neutral in ("", "   ", "无", "none", None):
        assert {hit.relative for hit in index.search("共享关键词", project=neutral, limit=10)} == {
            "concepts/a.md",
            "concepts/b.md",
            "concepts/c.md",
        }

    # 过滤发生在打分截断之前：高分项目页占满 limit=1 时仍能筛到目标项目
    for index_no in range(3):
        _write_projects_page(
            root,
            f"concepts/top-{index_no}.md",
            title=f"热门 truncword {index_no}",
            projects_line="  - Other",
            body="truncword truncword",
        )
    _write_projects_page(
        root,
        "concepts/low-target.md",
        title="低分目标",
        projects_line="  - ChatSift",
        body="truncword",
    )
    fresh = WikiIndex(root)
    top_unfiltered = fresh.search("truncword", limit=1)
    assert top_unfiltered and top_unfiltered[0].relative != "concepts/low-target.md"
    filtered = fresh.search("truncword", limit=1, project="chatsift")
    assert [hit.relative for hit in filtered] == ["concepts/low-target.md"]
    assert filtered[0].projects == ("ChatSift",)


def test_search_date_filter_before_limit_and_invalid_updated(tmp_path):
    from datetime import date

    import pytest

    root = tmp_path / "SiftWiki"
    (root / "concepts").mkdir(parents=True)

    def write(name, updated_line, body):
        (root / "concepts" / name).write_text(
            "---\n"
            f"title: 页面 {name}\n"
            "type: concept\n"
            f"{updated_line}"
            "---\n\n"
            f"{body}\n",
            encoding="utf-8",
        )

    write("hi-1.md", "updated: 2026-12-05\n", "timeword timeword")
    write("hi-2.md", "updated: 2026-12-04\n", "timeword timeword")
    write("hi-3.md", "updated: 2026-12-03\n", "timeword timeword")
    write("target.md", "updated: 2026-12-01\n", "timeword")
    write("bad.md", "updated: not-a-date\n", "timeword timeword")
    write("missing.md", "", "timeword timeword")
    index = WikiIndex(root)

    unfiltered = index.search("timeword", limit=50)
    assert {hit.relative for hit in unfiltered} == {
        "concepts/hi-1.md",
        "concepts/hi-2.md",
        "concepts/hi-3.md",
        "concepts/target.md",
        "concepts/bad.md",
        "concepts/missing.md",
    }

    # 日期过滤在打分与 limit 截断之前：高分页占满 limit=1 仍能取到范围内的低分目标
    filtered = index.search(
        "timeword", limit=1, date_from="2026-12-01", date_to="2026-12-01"
    )
    assert [hit.relative for hit in filtered] == ["concepts/target.md"]
    assert filtered[0].updated == "2026-12-01"

    only_from = index.search("timeword", limit=50, date_from="2026-12-04")
    assert {hit.relative for hit in only_from} == {
        "concepts/hi-1.md",
        "concepts/hi-2.md",
    }
    only_to = index.search("timeword", limit=50, date_to="2026-12-03")
    assert {hit.relative for hit in only_to} == {
        "concepts/hi-3.md",
        "concepts/target.md",
    }
    dated = index.search("timeword", limit=50, date_from=date(2026, 12, 1))
    assert "concepts/bad.md" not in {hit.relative for hit in dated}
    assert "concepts/missing.md" not in {hit.relative for hit in dated}

    # 与大写别名 / 项目过滤 AND 组合
    assert index.search("timeword", kind="概念", date_from="2026-12-01", date_to="2026-12-01")[0].relative == (
        "concepts/target.md"
    )

    for kwargs in (
        {"date_from": "2026-2-1"},
        {"date_to": "2026-02-30"},
        {"date_from": "2026-12-02", "date_to": "2026-12-01"},
    ):
        with pytest.raises(ValueError):
            index.search("timeword", **kwargs)


def test_search_multi_kind_and_exclude_kind_before_limit(tmp_path):
    root = tmp_path / "SiftWiki"
    for folder in ("concepts", "entities", "skills"):
        (root / folder).mkdir(parents=True)
    (root / "concepts" / "high.md").write_text(
        "---\ntitle: 高分概念\ntype: concept\nupdated: 2026-12-05\n---\n\nkindword kindword kindword\n",
        encoding="utf-8",
    )
    (root / "entities" / "target.md").write_text(
        "---\ntitle: 目标实体\ntype: entity\nupdated: 2026-12-01\n---\n\nkindword\n",
        encoding="utf-8",
    )
    (root / "skills" / "skill.md").write_text(
        "---\ntitle: 技能\ntype: skill\nupdated: 2026-12-01\n---\n\nkindword\n",
        encoding="utf-8",
    )
    index = WikiIndex(root)

    # 多值 kind OR
    multi = index.search("kindword", limit=50, kind=["concept", "skill"])
    assert {hit.relative for hit in multi} == {"concepts/high.md", "skills/skill.md"}

    # 排除 kind 与多值 kind 在 limit 截断前生效，仍能取到低分目标
    filtered = index.search(
        "kindword",
        limit=1,
        kind=["concept", "entity"],
        exclude_kind="concept",
    )
    assert [hit.relative for hit in filtered] == ["entities/target.md"]
    assert filtered[0].kind == "entity"

    # 别名与未知值：别名归一，未知值忽略（沿用单值宽松语义）
    alias = index.search("kindword", limit=50, kind=["概念", "entities"], exclude_kind=["技能"])
    assert {hit.relative for hit in alias} == {"concepts/high.md", "entities/target.md"}
    with_unknown = index.search("kindword", limit=50, kind=["concept", "bogus"])
    assert {hit.relative for hit in with_unknown} == {"concepts/high.md"}
