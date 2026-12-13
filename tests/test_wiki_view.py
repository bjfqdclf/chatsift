"""wiki_view 测试：图数据三类边、统计与只读 HTTP 端点。"""

import json
import threading
import urllib.error
import urllib.request

import pytest

from chatsift import wiki_view
from chatsift.wiki_assets import GRAPH_HTML
from chatsift.wiki_index import WikiIndex

PAGE = """\
---
title: {title}
type: {kind}
tags: [{tags}]
sources:
  - {source}
updated: 2026-12-05
---

## 一句话

{body}
"""


def _write(root, relative, title, kind="concept", tags="", source="", body="正文。"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        PAGE.format(title=title, kind=kind, tags=tags, source=source, body=body),
        encoding="utf-8",
    )


def _wiki(tmp_path):
    root = tmp_path / "SiftWiki"
    _write(root, "concepts/a.md", "A 页", tags="git", source="DailySiftWiki/2026-12-01.md", body="见 [[b]]。")
    _write(root, "skills/b.md", "B 页", kind="skill", tags="git, ios", source="DailySiftWiki/2026-12-01.md")
    _write(root, "concepts/c.md", "C 页", tags="ios", source="DailySiftWiki/2026-12-02.md")
    _write(root, "concepts/d.md", "D 页", tags="misc", source="DailySiftWiki/2026-12-03.md", body="见 [[nowhere]]。")
    (root / "index.md").write_text("---\ntitle: 索引\n---\n", encoding="utf-8")
    return root


def _edges(graph):
    return {(edge["source"], edge["target"]): edge for edge in graph["edges"]}


def test_build_graph_merges_link_tag_and_source_edges(tmp_path):
    graph = wiki_view.build_graph(WikiIndex(_wiki(tmp_path)))
    edges = _edges(graph)

    ab = edges[("concepts/a.md", "skills/b.md")]
    assert ab["kinds"] == ["link", "tag", "source"]
    assert ab["tags"] == ["git"]
    assert ab["sources"] == ["DailySiftWiki/2026-12-01.md"]

    bc = edges[("concepts/c.md", "skills/b.md")]
    assert bc["kinds"] == ["tag"]
    assert bc["tags"] == ["ios"]

    assert ("concepts/a.md", "concepts/c.md") not in edges
    assert graph["stats"] == {
        "total": 4,
        "concepts": 3,
        "entities": 0,
        "skills": 1,
        "syntheses": 0,
        "tags": 3,
        "edges": 2,
        "links": 1,
        "orphans": 1,
    }
    assert graph["orphans"] == ["concepts/d.md"]
    assert graph["missing"] == ["nowhere"]


def test_build_graph_nodes_carry_excerpt_and_degree(tmp_path):
    graph = wiki_view.build_graph(WikiIndex(_wiki(tmp_path)))
    nodes = {node["id"]: node for node in graph["nodes"]}

    assert nodes["concepts/a.md"]["degree"] == 1
    assert nodes["skills/b.md"]["degree"] == 2
    assert nodes["concepts/d.md"]["degree"] == 0
    assert "见 [[b]]" in nodes["concepts/a.md"]["excerpt"]
    assert nodes["skills/b.md"]["kind"] == "skill"
    assert nodes["skills/b.md"]["stem"] == "b"


def test_page_payload_returns_text_and_meta(tmp_path):
    index = WikiIndex(_wiki(tmp_path))
    payload = wiki_view.page_payload(index, "a")

    assert payload["path"] == "concepts/a.md"
    assert payload["title"] == "A 页"
    assert payload["tags"] == ["git"]
    assert payload["text"].startswith("---\ntitle: A 页")
    assert payload["body"].lstrip().startswith("## 一句话")


@pytest.fixture
def server(tmp_path):
    index = WikiIndex(_wiki(tmp_path))
    httpd = wiki_view.create_server(index, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - 本地测试
        return response.status, response.read()


def test_http_graph_endpoint(server):
    status, body = _get(server + "/api/graph")
    graph = json.loads(body)

    assert status == 200
    assert graph["stats"]["edges"] == 2
    assert {node["id"] for node in graph["nodes"]} == {
        "concepts/a.md",
        "concepts/c.md",
        "concepts/d.md",
        "skills/b.md",
    }


def test_http_page_endpoint_and_404s(server):
    status, body = _get(server + "/api/page?path=concepts/a.md")
    payload = json.loads(body)
    assert status == 200
    assert payload["title"] == "A 页"

    for bad in ("concepts/missing.md", "../secret", "/etc/passwd", "index.md"):
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _get(server + "/api/page?path=" + urllib.request.quote(bad, safe=""))
        assert excinfo.value.code == 404


def test_http_root_serves_embedded_page(server):
    status, body = _get(server + "/")
    html = body.decode("utf-8")

    assert status == 200
    assert "<canvas" in html and "/api/graph" in html
    assert "cdn." not in html and "unpkg" not in html


def test_embedded_page_clears_whole_bitmap_and_follows_canvas_size():
    """清屏要覆盖整块位图，且画布盒子一变就同步位图。

    header 里的搜索框 / 统计行换行时画布会变矮，但 window 尺寸没变：
    若此时不清整块位图、也不同步位图尺寸，多出来的旧像素会被缩放压进可视区，
    表现就是拖动后底部出现一条拖影。
    """
    html = GRAPH_HTML

    assert "ctx.clearRect(0, 0, canvas.width, canvas.height)" in html
    assert "ResizeObserver" in html
    assert "ctx.clearRect(0, 0, w, h)" not in html


def test_create_server_falls_back_when_port_busy(tmp_path):
    first = wiki_view.create_server(WikiIndex(_wiki(tmp_path)), "127.0.0.1", 0)
    busy_port = first.server_address[1]
    try:
        second = wiki_view.create_server(WikiIndex(_wiki(tmp_path)), "127.0.0.1", busy_port)
        try:
            assert second.server_address[1] != busy_port
        finally:
            second.server_close()
    finally:
        first.server_close()


def test_start_background_serves_then_stops(tmp_path):
    handle = wiki_view.start_background(WikiIndex(_wiki(tmp_path)), port=0)
    try:
        assert handle.url.startswith("http://127.0.0.1:")
        status, body = _get(handle.url + "api/graph")
        assert status == 200
        assert json.loads(body)["stats"]["edges"] == 2
    finally:
        handle.stop()
        handle.thread.join(timeout=5)

    assert handle.thread.is_alive() is False
