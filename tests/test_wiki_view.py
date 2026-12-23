"""wiki_view 测试：图数据三类边、统计与只读 HTTP 端点。"""

import json
import threading
import time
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


def _graph_html_script():
    start = GRAPH_HTML.index("<script>") + len("<script>")
    end = GRAPH_HTML.index("</script>", start)
    return GRAPH_HTML[start:end]


def test_graph_html_defines_cap_constants_and_keeps_small_forces():
    script = _graph_html_script()

    for declaration in (
        "const SMALL_GRAPH_MAX = 200;",
        "const GRID_CELL_SIZE = 520;",
        "const REPULSION_CUTOFF = 520;",
        "const REPULSION_CUTOFF_SQ = REPULSION_CUTOFF * REPULSION_CUTOFF;",
        "const MAX_NEIGHBORS = 20;",
        "const MAX_ITERATIONS = 300;",
        "const STABLE_FRAMES = 30;",
        "const ENERGY_EPS = 0.05;",
    ):
        assert declaration in script

    # 小图力参数保持不变
    assert "const repulsion = 5200;" in script
    assert "a.vx -= a.x * 0.0016;" in script
    assert "const force = (d - target) * 0.0035;" in script
    assert "node.vx *= 0.86; node.vy *= 0.86;" in script
    assert 'edge.kinds.includes("link") ? 120 : 150' in script

    # 小图仍全量两两计算，但先做平方距离截断再 sqrt
    assert "if (d2 > REPULSION_CUTOFF_SQ) continue;" in script
    cutoff_pos = script.index("if (d2 > REPULSION_CUTOFF_SQ) continue;")
    assert script.index("Math.sqrt(d2)", cutoff_pos) > cutoff_pos


def test_graph_html_uses_spatial_grid_dedup_and_deterministic_sampling():
    script = _graph_html_script()

    assert "const large = all.length > SMALL_GRAPH_MAX;" in script
    assert "Math.floor(node.x / GRID_CELL_SIZE)" in script
    assert "Math.floor(node.y / GRID_CELL_SIZE)" in script
    assert "for (let ox = -1; ox <= 1; ox++)" not in script  # 使用集中定义的固定格顺序
    assert "const GRID_OFFSETS = [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];" in script
    assert "// bucket 按节点索引升序构建：二分跳过 j <= i 的项" in script
    # 固定确定性采样：3×3 邻格固定顺序 + 格内索引升序，最多检查 MAX_NEIGHBORS 个候选
    assert "visits += 1;" in script
    assert "if (visits > MAX_NEIGHBORS) { full = true; break; }" in script


def test_graph_html_stops_raf_when_stable_and_has_single_token():
    script = _graph_html_script()

    assert "state.iterations >= MAX_ITERATIONS || state.stableFrames >= STABLE_FRAMES" in script
    assert "state.energy < ENERGY_EPS" in script
    assert "state.running = false;" in script
    assert "function scheduleFrame()" in script
    assert "if (state.hasFrame) return;" in script
    assert "state.hasFrame = true;" in script
    assert "function wakeLayout(reheat)" in script
    assert "function requestDraw()" in script
    assert "if (!state.fitted) { fitView(); state.fitted = true; }" in script
    assert "state.frames > 60" in script
    # rAF 只通过统一令牌入口调度
    assert script.count("requestAnimationFrame(loop)") == 1
    assert "load().then(() => requestAnimationFrame(loop))" not in script


def test_graph_html_large_filter_physics_and_interaction_redraw_entries():
    script = _graph_html_script()

    # 大图筛选：只布局 isShown 节点与可见边，隐藏节点不积分
    assert "const filtered = large && filtering();" in script
    assert "const active = filtered ? all.filter(isShown) : all;" in script
    assert "const activeSet = filtered ? new Set(active) : null;" in script
    assert "if (filtered && (!activeSet.has(a) || !activeSet.has(b))) continue;" in script
    assert "for (const node of active) {" in script
    assert "state.stableFrames = STABLE_FRAMES;" in script

    # 所有交互 / 视图变化入口显式重绘或唤醒
    assert 'search.addEventListener("input"' in script
    assert "wakeLayout(true);" in script
    assert 'canvas.addEventListener("wheel"' in script
    assert "requestDraw();" in script
    assert "function onCanvasResize()" in script
    assert "wakeLayout(false);" in script
    assert 'canvas.addEventListener("pointercancel"' in script


def test_graph_html_loading_state_debug_hook_and_offline_constraints():
    html = GRAPH_HTML
    script = _graph_html_script()

    assert 'id="loading"' in html
    assert "加载中…" in html
    assert "pointer-events: none;" in html
    assert "function setLoading(on)" in script
    assert "setLoading(true);" in script
    assert "setLoading(false);" in script
    assert "加载失败：" in script
    assert 'if (!res.ok) throw new Error(`HTTP ${res.status}`);' in script
    assert 'Object.defineProperty(window, "__siftGraphDebug"' in script
    assert "Object.freeze({" in script
    debug_block = script[script.index('Object.defineProperty(window, "__siftGraphDebug"'):]
    debug_block = debug_block[: debug_block.index("});") + 3]
    assert "get()" in debug_block
    assert "set(" not in debug_block and "set:" not in debug_block

    # 保留既有渲染约束，无 CDN / 外部脚本
    assert "ResizeObserver" in html
    assert "ctx.clearRect(0, 0, canvas.width, canvas.height)" in html
    assert "cdn." not in html and "unpkg" not in html and "jsdelivr" not in html
    assert "<script src" not in html and "<link" not in html


def test_graph_payload_fields_compatible(tmp_path):
    graph = wiki_view.build_graph(WikiIndex(_wiki(tmp_path)))

    assert set(graph) == {
        "generated",
        "root",
        "edgeKinds",
        "stats",
        "nodes",
        "edges",
        "orphans",
        "missing",
    }
    assert set(graph["stats"]) == {
        "total",
        "concepts",
        "entities",
        "skills",
        "syntheses",
        "tags",
        "edges",
        "links",
        "orphans",
    }
    assert set(graph["nodes"][0]) == {
        "id",
        "path",
        "stem",
        "title",
        "kind",
        "tags",
        "sources",
        "updated",
        "degree",
        "excerpt",
    }
    assert set(graph["edges"][0]) == {"source", "target", "kinds", "tags", "sources"}


def test_http_graph_endpoint_fields_compatible(server):
    status, body = _get(server + "/api/graph")
    graph = json.loads(body)

    assert status == 200
    assert set(graph) == {
        "generated",
        "root",
        "edgeKinds",
        "stats",
        "nodes",
        "edges",
        "orphans",
        "missing",
    }
    assert graph["edgeKinds"] == ["link", "tag", "source"]
    assert all(set(node) == {
        "id", "path", "stem", "title", "kind", "tags", "sources", "updated", "degree", "excerpt"
    } for node in graph["nodes"])
    assert all(set(edge) == {"source", "target", "kinds", "tags", "sources"} for edge in graph["edges"])


def test_build_graph_large_fixture_smoke(tmp_path):
    root = tmp_path / "SiftWiki"
    count = 500
    for i in range(count):
        kind = "concept" if i % 3 else "skill"
        tags = f"g{i % 20}, shared{i % 5}"
        source = f"DailySiftWiki/2026-12-{1 + (i % 10):02d}.md"
        body = f"见 [[n{(i + 1) % count}]]。" if i % 4 == 0 else "正文。"
        _write(root, f"concepts/n{i}.md", f"节点 {i}", kind=kind, tags=tags, source=source, body=body)

    started = time.perf_counter()
    graph = wiki_view.build_graph(WikiIndex(root))
    elapsed = time.perf_counter() - started

    assert len(graph["nodes"]) == count
    assert graph["stats"]["total"] == count
    assert graph["stats"]["edges"] > 0
    assert graph["stats"]["links"] > 0
    assert elapsed < 15.0
