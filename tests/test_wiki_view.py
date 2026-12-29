"""wiki_view 测试：图数据三类边、统计与只读 HTTP 端点。"""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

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
        "const GRID_CELL_SIZE = 180;",
        "const GRID_CUTOFF_SQ = GRID_CELL_SIZE * GRID_CELL_SIZE;",
        "const REPULSION_CUTOFF = 520;",
        "const REPULSION_CUTOFF_SQ = REPULSION_CUTOFF * REPULSION_CUTOFF;",
        "const MAX_NEIGHBORS = 30;",
        "const MAX_ITERATIONS = 300;",
        "const STABLE_FRAMES = 30;",
        "const COOLING_ITERATIONS = MAX_ITERATIONS - STABLE_FRAMES;",
        "const ENERGY_EPS = 0.05;",
        "const MIN_DISTANCE = 16;",
        "const MIN_DISTANCE_SQ = MIN_DISTANCE * MIN_DISTANCE;",
        "const MAX_FORCE = 3;",
        "const MAX_SPEED = 5;",
        "const DAMPING = 0.6;",
        "const DEGREE_SCALE_POW = 1;",
    ):
        assert declaration in script

    # 小图力参数保持原有基准（斥力 / 中心引力 / 弹簧 / 目标长度），并叠加防爆稳定性保护
    assert "const repulsion = 5200;" in script
    assert "node.fx = -node.x * 0.0016 * cooling;" in script
    assert "const force = (d - target) * 0.0035 * degreeScale * cooling;" in script
    assert "node.vx = (node.vx + fx) * DAMPING;" in script
    assert 'edge.kinds.includes("link") ? 120 : 150' in script

    # 稠密图防乱蹦：降温退火、最小作用距离、合力 / 速度上限、按连接度衰减自动边
    assert "const cooling = Math.max(0, 1 - state.iterations / COOLING_ITERATIONS);" in script
    assert "const d2 = Math.max(rawD2, MIN_DISTANCE_SQ);" in script
    assert "const degree = Math.max(1, Math.min(a.degree || 1, b.degree || 1));" in script
    assert "const degreeScale = Math.pow(degree, -DEGREE_SCALE_POW);" in script
    assert "const forceMag = Math.hypot(fx, fy);" in script
    assert "if (forceMag > MAX_FORCE)" in script
    assert "if (speed > MAX_SPEED)" in script

    # 小图仍全量两两计算，但先做平方距离截断再 sqrt
    assert "if (rawD2 > REPULSION_CUTOFF_SQ) continue;" in script
    cutoff_pos = script.index("if (rawD2 > REPULSION_CUTOFF_SQ) continue;")
    assert script.index("Math.sqrt(rawD2)", cutoff_pos) > cutoff_pos


def test_graph_html_uses_spatial_grid_dedup_and_deterministic_sampling():
    script = _graph_html_script()

    assert "const large = all.length > SMALL_GRAPH_MAX;" in script
    assert "Math.floor(node.x / GRID_CELL_SIZE)" in script
    assert "Math.floor(node.y / GRID_CELL_SIZE)" in script
    assert "if (rawD2 > GRID_CUTOFF_SQ) continue;" in script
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


# ---------------------------------------------------------------------------
# IDEA-0029：/api/graph 按索引快照失效的内存缓存与单飞
# ---------------------------------------------------------------------------


def _without_generated(graph):
    return {key: value for key, value in graph.items() if key != "generated"}


@contextmanager
def _graph_server(index, builder=None):
    httpd = wiki_view.WikiViewServer(index, "127.0.0.1", 0, graph_builder=builder)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd, f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get_json(url):
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - 本地测试
        return response.status, dict(response.headers), json.loads(response.read())


def _counting_builder(calls):
    def builder(index, pages):
        calls.append(list(pages))
        return wiki_view._assemble_graph(index, pages)

    return builder


def test_graph_cache_hit_reuses_payload_and_generated(tmp_path):
    calls = []
    root = _wiki(tmp_path)
    with _graph_server(WikiIndex(root), _counting_builder(calls)) as (_httpd, base):
        responses = [_get_json(base + "/api/graph") for _ in range(3)]

    assert len(calls) == 1
    assert [status for status, _, _ in responses] == [200, 200, 200]
    assert all(headers.get("Cache-Control") == "no-store" for _, headers, _ in responses)
    payloads = [payload for _, _, payload in responses]
    assert payloads[0] == payloads[1] == payloads[2]
    assert payloads[0]["generated"] == payloads[2]["generated"]


def test_graph_cache_invalidates_on_modify_add_delete_rename(tmp_path):
    calls = []
    root = _wiki(tmp_path)
    with _graph_server(WikiIndex(root), _counting_builder(calls)) as (httpd, base):
        first = _get_json(base + "/api/graph")[2]
        assert len(calls) == 1

        def refetch(expected_calls):
            payload = _get_json(base + "/api/graph")[2]
            assert len(calls) == expected_calls
            expected = wiki_view.build_graph(WikiIndex(root))
            assert _without_generated(payload) == _without_generated(expected)
            # 再请求一次不再重建
            again = _get_json(base + "/api/graph")[2]
            assert len(calls) == expected_calls
            assert payload == again
            return payload

        # 修改正文 / frontmatter / 双链：a 改链到 c 并改标签与标题
        _write(
            root,
            "concepts/a.md",
            "A 页（改）",
            tags="git, ios",
            source="DailySiftWiki/2026-12-09.md",
            body="改为见 [[c]]。",
        )
        modified = refetch(2)
        assert modified != first
        assert modified["nodes"]
        assert any(node["title"] == "A 页（改）" for node in modified["nodes"])

        # 新增页面
        _write(root, "entities/new.md", "新页", kind="entity", tags="ios", body="见 [[a]]。")
        added = refetch(3)
        assert "entities/new.md" in {node["id"] for node in added["nodes"]}

        # 删除页面
        (root / "concepts" / "d.md").unlink()
        deleted = refetch(4)
        assert "concepts/d.md" not in {node["id"] for node in deleted["nodes"]}

        # 页面改名
        (root / "skills" / "b.md").rename(root / "skills" / "b2.md")
        renamed = refetch(5)
        assert "skills/b2.md" in {node["id"] for node in renamed["nodes"]}
        assert "skills/b.md" not in {node["id"] for node in renamed["nodes"]}
        assert httpd._graph_signature is not None


def test_graph_cache_invalidates_on_same_mtime_ns_and_size_rewrite(tmp_path):
    calls = []
    root = _wiki(tmp_path)
    page = root / "concepts" / "a.md"
    with _graph_server(WikiIndex(root), _counting_builder(calls)) as (_httpd, base):
        first = _get_json(base + "/api/graph")[2]
        assert len(calls) == 1

        stat = page.stat()
        original = page.read_text(encoding="utf-8")
        rewritten = original.replace("A 页", "B 页", 1)
        assert len(rewritten.encode("utf-8")) == stat.st_size
        page.write_text(rewritten, encoding="utf-8")
        os.utime(page, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert page.stat().st_mtime_ns == stat.st_mtime_ns
        assert page.stat().st_size == stat.st_size

        second = _get_json(base + "/api/graph")[2]
        assert len(calls) == 2
        assert first != second
        assert any(node["title"] == "B 页" for node in second["nodes"])
        assert _without_generated(second) == _without_generated(
            wiki_view.build_graph(WikiIndex(root))
        )
        third = _get_json(base + "/api/graph")[2]
        assert len(calls) == 2
        assert third == second


def test_graph_cache_ignores_index_log_backups_and_foreign_files(tmp_path):
    calls = []
    root = _wiki(tmp_path)
    with _graph_server(WikiIndex(root), _counting_builder(calls)) as (_httpd, base):
        first = _get_json(base + "/api/graph")[2]
        assert len(calls) == 1

        (root / "index.md").write_text("---\ntitle: 索引（改）\n---\n\n改了很多\n", encoding="utf-8")
        (root / "log.md").write_text("- 2026-12-24 编译日志\n", encoding="utf-8")
        backup = root / ".backups" / "20261224-120000" / "concepts" / "a.md"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text("备份内容", encoding="utf-8")
        (root / "notes").mkdir(exist_ok=True)
        (root / "notes" / "foreign.md").write_text("库外文件", encoding="utf-8")
        (root / "other.md").write_text("根目录其他 md", encoding="utf-8")

        second = _get_json(base + "/api/graph")[2]
        assert len(calls) == 1
        assert second == first


def test_graph_cache_concurrent_requests_single_flight(tmp_path):
    root = _wiki(tmp_path)
    calls = []
    building = threading.Event()
    release = threading.Event()

    def slow_builder(index, pages):
        calls.append(list(pages))
        building.set()
        assert release.wait(timeout=5)
        return wiki_view._assemble_graph(index, pages)

    with _graph_server(WikiIndex(root), slow_builder) as (_httpd, base):
        barrier = threading.Barrier(5)
        results = [None] * 4

        def worker(slot):
            barrier.wait()
            results[slot] = _get_json(base + "/api/graph")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        barrier.wait()
        assert building.wait(timeout=5)
        time.sleep(0.15)  # 让其余线程都排在请求锁上
        release.set()
        for thread in threads:
            thread.join(timeout=10)

    assert len(calls) == 1
    assert all(result is not None and result[0] == 200 for result in results)
    payloads = [result[2] for result in results]
    assert all(payload == payloads[0] for payload in payloads)


def test_graph_cache_build_exception_does_not_pollute(tmp_path):
    calls = []
    root = _wiki(tmp_path)
    failing = [False]

    def builder(index, pages):
        calls.append(list(pages))
        if failing[0]:
            raise RuntimeError("模拟构建失败")
        return wiki_view._assemble_graph(index, pages)

    with _graph_server(WikiIndex(root), builder) as (httpd, base):
        # 首次构建就失败：不写缓存，修复后可正常构建
        failing[0] = True
        with pytest.raises(RuntimeError, match="模拟构建失败"):
            httpd.graph()
        assert httpd._graph_payload is None
        assert httpd._graph_signature is None

        failing[0] = False
        first = _get_json(base + "/api/graph")[2]
        assert len(calls) == 2
        cached_payload = httpd._graph_payload
        cached_signature = httpd._graph_signature
        assert cached_payload is not None and cached_signature is not None

        # 已缓存后修改页面并让构建失败：保留旧缓存，下一次正常请求重建成功
        _write(root, "concepts/a.md", "A 页（改）", tags="git", body="见 [[b]]。改。")
        failing[0] = True
        with pytest.raises(RuntimeError, match="模拟构建失败"):
            httpd.graph()
        assert httpd._graph_payload is cached_payload
        assert httpd._graph_signature == cached_signature
        assert len(calls) == 3

        failing[0] = False
        recovered = _get_json(base + "/api/graph")[2]
        assert len(calls) == 4
        assert _without_generated(recovered) == _without_generated(
            wiki_view.build_graph(WikiIndex(root))
        )
        assert recovered != first


def test_graph_cache_empty_and_missing_root_stable(tmp_path):
    missing_root = tmp_path / "没有这个目录"
    index = WikiIndex(missing_root)
    calls = []
    with _graph_server(index, _counting_builder(calls)) as (httpd, base):
        first_sig = index.snapshot()
        payloads = [_get_json(base + "/api/graph")[2] for _ in range(2)]
        assert len(calls) == 1
        assert payloads[0] == payloads[1]
        assert payloads[0]["nodes"] == []
        assert payloads[0]["edges"] == []
        assert payloads[0]["stats"]["total"] == 0
        assert index.snapshot() == first_sig
        assert httpd._graph_signature == first_sig

    empty_root = tmp_path / "空目录"
    empty_root.mkdir()
    empty_calls = []
    right = _wiki(tmp_path / "other")
    with _graph_server(WikiIndex(empty_root), _counting_builder(empty_calls)) as (_httpd, base):
        first = _get_json(base + "/api/graph")[2]
        second = _get_json(base + "/api/graph")[2]
        assert len(empty_calls) == 1
        assert first == second
        assert first["nodes"] == []
        # 建立另一个目录不影响本实例的稳定空签名
        _write(right, "concepts/z.md", "Z")
        assert _get_json(base + "/api/graph")[2] == first
        assert len(empty_calls) == 1


def test_graph_request_scans_once_even_on_cache_hit(tmp_path):
    root = _wiki(tmp_path)
    index = WikiIndex(root)
    scans = []
    original_scan = index._scan

    def counting_scan():
        scans.append(1)
        return original_scan()

    index._scan = counting_scan  # type: ignore[method-assign]
    calls = []
    with _graph_server(index, _counting_builder(calls)) as (_httpd, base):
        _get_json(base + "/api/graph")
        _get_json(base + "/api/graph")

    assert len(scans) == 2  # 每次请求恰好一次目录 stat 扫描
    assert len(calls) == 1
    assert index.snapshot() == index._signature(index._files, index._digests)


def test_build_graph_public_still_rebuilds_every_call(tmp_path, monkeypatch):
    root = _wiki(tmp_path)
    index = WikiIndex(root)
    calls = []
    original = wiki_view._assemble_graph

    def counting(index_arg, pages):
        calls.append(len(pages))
        return original(index_arg, pages)

    monkeypatch.setattr(wiki_view, "_assemble_graph", counting)
    first = wiki_view.build_graph(index)
    second = wiki_view.build_graph(index)

    assert len(calls) == 2
    assert _without_generated(first) == _without_generated(second)


def test_graph_cache_large_fixture_hit_no_rebuild(tmp_path):
    root = tmp_path / "SiftWiki"
    count = 500
    for i in range(count):
        kind = "concept" if i % 3 else "skill"
        tags = f"g{i % 20}, shared{i % 5}"
        source = f"DailySiftWiki/2026-12-{1 + (i % 10):02d}.md"
        body = f"见 [[n{(i + 1) % count}]]。" if i % 4 == 0 else "正文。"
        _write(root, f"concepts/n{i}.md", f"节点 {i}", kind=kind, tags=tags, source=source, body=body)

    calls = []
    with _graph_server(WikiIndex(root), _counting_builder(calls)) as (_httpd, base):
        started = time.perf_counter()
        status, _headers, first = _get_json(base + "/api/graph")
        miss_elapsed = time.perf_counter() - started

        hit_started = time.perf_counter()
        status2, _headers2, second = _get_json(base + "/api/graph")
        hit_elapsed = time.perf_counter() - hit_started

    assert status == status2 == 200
    assert len(calls) == 1
    assert first == second
    assert len(first["nodes"]) == count
    assert miss_elapsed < 15.0 and hit_elapsed < 15.0
