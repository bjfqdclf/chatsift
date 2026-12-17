"""wiki_similarity：离线异名近义页候选的规则、排序与依据。"""

from chatsift.wiki_index import Page
from chatsift.wiki_similarity import (
    MAX_CANDIDATES,
    find_near_duplicates,
)


def _page(
    relative,
    title,
    *,
    tags=(),
    sources=(),
    body="",
    links=(),
):
    return Page(
        relative=relative,
        title=title,
        kind="concept",
        tags=tuple(tags),
        updated="2026-12-01",
        sources=tuple(sources),
        text="",
        body=body,
        links=tuple(links),
    )


def _filler(count, *, prefix="f"):
    return [
        _page(
            f"concepts/{prefix}{i}.md",
            f"Filler {prefix}{i}",
            tags=(f"tag-{prefix}{i}",),
            sources=(f"wiki/sources/{prefix}{i}.md",),
            body=f"filler{prefix}{i} unique{i} item{i} token{i}",
        )
        for i in range(count)
    ]


def test_empty_or_single_page_returns_no_candidates():
    assert find_near_duplicates([]) == []
    assert find_near_duplicates([_page("concepts/a.md", "A")]) == []


def test_same_title_pairs_are_excluded():
    left = _page(
        "concepts/a.md",
        "Git Worktree",
        tags=("git",),
        sources=("s1",),
        body="git worktree manages branches safely here",
    )
    right = _page(
        "concepts/b.md",
        "  git   worktree ",
        tags=("git",),
        sources=("s1",),
        body="git worktree manages branches safely here",
    )

    assert find_near_duplicates([left, right], generic_tag_ratio=1.0) == []


def test_only_generic_tag_is_not_enough():
    left = _page(
        "concepts/a.md",
        "Alpha",
        tags=("common",),
        sources=("s1",),
        body="alpha one two three",
    )
    right = _page(
        "concepts/b.md",
        "Beta",
        tags=("common",),
        sources=("s1",),
        body="beta four five six",
    )

    # common 出现在 2/2 页面（>20%），按泛化标签排除；只剩共同来源一个信号
    assert find_near_duplicates([left, right]) == []

    # 调高阈值后 common 不再是泛化标签，共享标签 + 共同来源构成两个信号
    found = find_near_duplicates([left, right], generic_tag_ratio=1.0)
    assert len(found) == 1
    assert found[0].signals.shared_tags == ("common",)


def test_shared_tag_plus_body_enters_candidate():
    pages = _filler(8) + [
        _page(
            "concepts/a.md",
            "Alpha",
            tags=("git",),
            sources=("s1",),
            body="alpha beta gamma delta epsilon",
        ),
        _page(
            "concepts/b.md",
            "Beta",
            tags=("git",),
            sources=("s2",),
            body="alpha beta zeta eta theta",
        ),
    ]

    found = find_near_duplicates(pages)

    assert len(found) == 1
    assert found[0].signals.shared_tags == ("git",)
    assert 0.05 <= found[0].signals.body_overlap <= 0.3
    assert set(found[0].signals.active) == {"共享标签", "正文重合度"}


def test_shared_source_plus_body_enters_candidate():
    pages = _filler(8) + [
        _page(
            "concepts/a.md",
            "Gamma",
            tags=("tag-a",),
            sources=("same-source",),
            body="alpha beta gamma delta epsilon",
        ),
        _page(
            "concepts/b.md",
            "Delta",
            tags=("tag-b",),
            sources=("same-source",),
            body="alpha beta zeta eta theta",
        ),
    ]

    found = find_near_duplicates(pages)

    assert len(found) == 1
    assert found[0].signals.shared_sources == ("same-source",)
    assert set(found[0].signals.active) == {"共同来源", "正文重合度"}


def test_body_overlap_above_threshold_enters_without_other_signals():
    left = _page(
        "concepts/a.md",
        "Alpha",
        tags=("tag-a",),
        sources=("s1",),
        body="git rebase rewrites commit history safely",
    )
    right = _page(
        "concepts/b.md",
        "Beta",
        tags=("tag-b",),
        sources=("s2",),
        body="git rebase rewrites commit history quickly",
    )

    found = find_near_duplicates([left, right])

    assert len(found) == 1
    assert found[0].signals.body_overlap > 0.3


def test_single_non_body_signal_is_not_enough():
    left = _page(
        "concepts/a.md",
        "Alpha",
        tags=("git",),
        sources=("s1",),
        body="alpha one two three",
    )
    right = _page(
        "concepts/b.md",
        "Beta",
        tags=("git",),
        sources=("s2",),
        body="beta four five six",
    )

    assert find_near_duplicates([left, right], generic_tag_ratio=1.0) == []


def test_signals_breakdown_matches_page_attributes():
    left = _page(
        "concepts/worktree.md",
        "Git worktree",
        tags=("#Git", "Tool"),
        sources=("wiki/sources/2026-12-01.md",),
        body="git worktree manages multiple branches safely",
        links=("concepts/git", "concepts/extra"),
    )
    right = _page(
        "concepts/git-worktree-usage.md",
        "Git worktree usage",
        tags=("git", "tool"),
        sources=("wiki/sources/2026-12-01.md",),
        body="git worktree manages multiple branches quickly",
        links=("concepts/git", "concepts/other"),
    )

    found = find_near_duplicates([right, left], generic_tag_ratio=1.0)

    assert len(found) == 1
    item = found[0]
    assert item.left == "concepts/git-worktree-usage.md"
    assert item.right == "concepts/worktree.md"
    assert item.signals.shared_tags == ("git", "tool")
    assert item.signals.shared_sources == ("wiki/sources/2026-12-01.md",)
    assert set(item.signals.title_overlap) == {"git", "worktree"}
    assert item.signals.body_overlap > 0.3
    assert item.signals.shared_links == ("concepts/git",)
    assert item.score > 0

    payload = item.to_dict()
    assert set(payload) >= {"left", "right", "score", "signals"}
    assert payload["signals"]["shared_tags"] == ["git", "tool"]
    assert payload["signals"]["body_overlap"] == round(item.signals.body_overlap, 4)


def test_scores_sorted_and_top_five_limit_with_stable_ties():
    pages = []
    for i in range(7):
        tags = [f"ptag-{i}"]
        if i == 6:
            tags.extend(["extra-a", "extra-b"])
        pages.append(
            _page(
                f"concepts/a{i}.md",
                f"Topic{i}",
                tags=tags,
                sources=(f"source-{i}",),
                body=f"body{i} word{i} token{i} item{i}",
            )
        )
        pages.append(
            _page(
                f"concepts/b{i}.md",
                f"Alias{i}",
                tags=tags,
                sources=(f"source-{i}",),
                body=f"body{i} word{i} token{i} item{i}",
            )
        )

    first = find_near_duplicates(pages)
    second = find_near_duplicates(list(reversed(pages)))

    assert first == second
    assert len(first) == MAX_CANDIDATES == 5
    scores = [item.score for item in first]
    assert scores == sorted(scores, reverse=True)
    # 多标签的那对分数最高排在首位；其余同分按相对路径字典序取前四
    assert first[0].left == "concepts/a6.md"
    assert [item.left for item in first[1:]] == [
        "concepts/a0.md",
        "concepts/a1.md",
        "concepts/a2.md",
        "concepts/a3.md",
    ]
