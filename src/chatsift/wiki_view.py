"""SiftWiki 交互式图谱：本地 HTTP 服务 + 单文件页面。

只读：复用 ``wiki_index.WikiIndex`` 读页面，不写盘、不调模型、不引前端依赖。

图里的边分三类，全部可解释：

- ``link``：正文里显式写的 ``[[双链]]``（有方向，画成实线）；
- ``tag``：共享标签（虚线，标注共享了哪些标签）；
- ``source``：来自同一篇 ``DailySiftWiki``（点线，标注是哪几天）。

端点：

```text
GET /                内嵌的图谱页面（canvas + 原生 JS，无 CDN）
GET /api/graph       按页面快照缓存的节点 / 边 / 统计 / 孤岛
GET /api/page?path=  单页原文（Markdown + frontmatter 字段）
```

默认只绑 ``127.0.0.1``，端口被占用时自动往后找；服务只读，且 ``/api/page``
只接受索引里真实存在的相对路径，路径穿越一律 404。

``/api/graph`` 按 ``WikiIndex`` 的快照签名（根路径 + 全部被索引页面的
``(relative, mtime_ns, size, sha256)``）在每个 ``WikiViewServer`` 实例内缓存一份只读图
payload；命中时直接返回首次构建的完整结果，``generated`` 保持首次构建时间
（语义为“本次图数据构建时间”），不刷新为请求时间。页面增删改或改名后签名变化
会触发重建；内容摘要可识别同 ``mtime_ns`` 同大小改写，但命中路径需读取并摘要页面
字节（不解析、不构建图）。
"""

from __future__ import annotations

import json
import threading
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from chatsift.wiki_assets import GRAPH_HTML
from chatsift.wiki_index import Page, WikiIndex

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
PORT_SPAN = 20
EXCERPT_CHARS = 140

EDGE_LINK = "link"
EDGE_TAG = "tag"
EDGE_SOURCE = "source"
EDGE_ORDER = (EDGE_LINK, EDGE_TAG, EDGE_SOURCE)


# ---------------------------------------------------------------------------
# 图数据
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pair:
    """两个页面之间的关系累积。"""

    kinds: set[str]
    tags: set[str]
    sources: set[str]


def _excerpt(page: Page) -> str:
    flat = " ".join(page.body.split())
    return flat[:EXCERPT_CHARS] + ("…" if len(flat) > EXCERPT_CHARS else "")


def _tag_key(tag: str) -> str:
    return tag.lstrip("#").strip().lower()


def _assemble_graph(index: WikiIndex, pages: list[Page]) -> dict[str, Any]:
    """由已刷新、按路径排序的页面列表组装完整图 payload。"""
    idx = index
    pairs: dict[tuple[str, str], _Pair] = {}

    def ensure(left: str, right: str) -> _Pair:
        key = (left, right) if left < right else (right, left)
        pair = pairs.get(key)
        if pair is None:
            pair = _Pair(kinds=set(), tags=set(), sources=set())
            pairs[key] = pair
        return pair

    # 显式双链：按目标解析成真实页面，悬空链接不算边
    for page in pages:
        for link in page.links:
            target = idx.get(link, refresh=False)
            if target is None or target.relative == page.relative:
                continue
            ensure(page.relative, target.relative).kinds.add(EDGE_LINK)

    # 共享标签
    tag_owners: dict[str, list[Page]] = {}
    for page in pages:
        seen: set[str] = set()
        for tag in page.tags:
            key = _tag_key(tag)
            if not key or key in seen:
                continue
            seen.add(key)
            tag_owners.setdefault(key, []).append(page)
    for owners in tag_owners.values():
        for position, first in enumerate(owners):
            for second in owners[position + 1 :]:
                pair = ensure(first.relative, second.relative)
                pair.kinds.add(EDGE_TAG)
                shared = {_tag_key(tag) for tag in first.tags} & {
                    _tag_key(tag) for tag in second.tags
                }
                pair.tags.update(tag for tag in first.tags if _tag_key(tag) in shared)

    # 同一篇 DailySiftWiki
    source_owners: dict[str, list[Page]] = {}
    for page in pages:
        for source in dict.fromkeys(page.sources):
            source_owners.setdefault(source, []).append(page)
    for owners in source_owners.values():
        for position, first in enumerate(owners):
            for second in owners[position + 1 :]:
                pair = ensure(first.relative, second.relative)
                pair.kinds.add(EDGE_SOURCE)
                pair.sources.update(set(first.sources) & set(second.sources))

    degree: dict[str, int] = {page.relative: 0 for page in pages}
    edges: list[dict[str, Any]] = []
    for (left, right), pair in sorted(pairs.items()):
        edges.append(
            {
                "source": left,
                "target": right,
                "kinds": [kind for kind in EDGE_ORDER if kind in pair.kinds],
                "tags": sorted(pair.tags),
                "sources": sorted(pair.sources),
            }
        )
        degree[left] += 1
        degree[right] += 1

    nodes = [
        {
            "id": page.relative,
            "path": page.relative,
            "stem": page.stem,
            "title": page.title,
            "kind": page.kind,
            "tags": list(page.tags),
            "sources": list(page.sources),
            "updated": page.updated,
            "degree": degree[page.relative],
            "excerpt": _excerpt(page),
        }
        for page in pages
    ]

    stats = {
        "total": len(pages),
        "concepts": sum(1 for page in pages if page.kind == "concept"),
        "entities": sum(1 for page in pages if page.kind == "entity"),
        "skills": sum(1 for page in pages if page.kind == "skill"),
        "syntheses": sum(1 for page in pages if page.kind == "synthesis"),
        "tags": len(tag_owners),
        "edges": len(edges),
        "links": sum(1 for edge in edges if EDGE_LINK in edge["kinds"]),
        "orphans": sum(1 for page in pages if degree[page.relative] == 0),
    }

    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "root": str(idx.root),
        "edgeKinds": list(EDGE_ORDER),
        "stats": stats,
        "nodes": nodes,
        "edges": edges,
        "orphans": [page.relative for page in pages if degree[page.relative] == 0],
        "missing": sorted({ref for page in pages for ref in _missing_links(idx, page)}),
    }


def build_graph(index: WikiIndex | None = None) -> dict[str, Any]:
    """构建节点 / 边 / 统计。同一个页面在边里只出现一次，关系类型合并。

    公开调用每次同步刷新并全量构建，不经服务器缓存；``lint.py`` / ``kb.py`` /
    ``wiki_map.py`` 均直接走这里。
    """
    idx = index if index is not None else WikiIndex()
    pages = idx.pages()
    return _assemble_graph(idx, pages)


def _missing_links(index: WikiIndex, page: Page) -> list[str]:
    """页面里指向不存在页面的 ``[[链接]]``。"""
    missing: list[str] = []
    for link in page.links:
        if index.get(link, refresh=False) is None:
            missing.append(link)
    return missing


def page_payload(index: WikiIndex, ref: str) -> dict[str, Any] | None:
    """单页详情：frontmatter 字段 + 原文。"""
    page = index.get(ref)
    if page is None:
        return None
    return {
        "path": page.relative,
        "stem": page.stem,
        "title": page.title,
        "kind": page.kind,
        "tags": list(page.tags),
        "sources": list(page.sources),
        "updated": page.updated,
        "text": page.text,
        "body": page.body,
        "links": list(page.links),
    }


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------


class WikiViewHandler(BaseHTTPRequestHandler):
    """只读端点：页面、图数据、单页原文。"""

    server_version = "sift-wiki-view/1.0"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        parts = urlsplit(self.path)
        path = parts.path
        if path in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", GRAPH_HTML.encode("utf-8"))
            return

        if path == "/api/graph":
            self._send_json(200, self.server.graph())  # type: ignore[attr-defined]
            return

        if path == "/api/page":
            ref = (parse_qs(parts.query).get("path") or [""])[0]
            payload = page_payload(self.index, ref)
            if payload is None:
                self._send_json(404, {"error": "页面不存在", "path": ref})
                return
            self._send_json(200, payload)
            return

        if path == "/favicon.ico":
            self._send(204, "image/x-icon", b"")
            return

        self._send_json(404, {"error": "未知路径", "path": path})

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """默认会把每条请求打到 stderr；本地可视化的噪音没必要留。"""

    @property
    def index(self) -> WikiIndex:
        return self.server.index  # type: ignore[attr-defined]

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        self._send(status, "application/json; charset=utf-8", text.encode("utf-8"))

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)


class WikiViewServer(ThreadingHTTPServer):
    """带索引的 HTTP 服务；每次请求都按 mtime_ns + size 刷新，改完笔记刷新页面即可。

    ``/api/graph`` 在本实例内持有一份只读图缓存与一把请求锁：锁覆盖“刷新索引 +
    计算签名 + 必要时组装图 + 替换缓存”，并发请求等待后复用同一结果（单飞）。
    构建抛异常时不写缓存、保留旧缓存，下一次请求可重试。
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        index: WikiIndex,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        graph_builder: Callable[[WikiIndex, list[Page]], dict[str, Any]] | None = None,
    ):
        self.index = index
        self._graph_builder = graph_builder
        self._graph_lock = threading.Lock()
        self._graph_signature: tuple[
            str, tuple[tuple[str, int, int, str], ...]
        ] | None = None
        self._graph_payload: dict[str, Any] | None = None
        super().__init__((host, port), WikiViewHandler)

    def _build_graph(self, pages: list[Page]) -> dict[str, Any]:
        if self._graph_builder is not None:
            return self._graph_builder(self.index, pages)
        return _assemble_graph(self.index, pages)

    def graph(self) -> dict[str, Any]:
        """刷新索引并按快照签名复用缓存；只有成功构建后才替换缓存。"""
        with self._graph_lock:
            signature = self.index.refresh_with_signature()
            if self._graph_payload is not None and signature == self._graph_signature:
                return self._graph_payload
            pages = self.index.pages(refresh=False)
            payload = self._build_graph(pages)
            self._graph_signature = signature
            self._graph_payload = payload
            return payload


def create_server(
    index: WikiIndex | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
) -> WikiViewServer:
    """按顺序找一个可用端口；``port=0`` 交给系统分配（测试用）。"""
    idx = index if index is not None else WikiIndex()
    if port == 0:
        return WikiViewServer(idx, host, 0)
    last: OSError | None = None
    for offset in range(PORT_SPAN):
        try:
            return WikiViewServer(idx, host, port + offset)
        except OSError as exc:  # 端口被占
            last = exc
    raise OSError(f"{host}:{port}-{port + PORT_SPAN - 1} 都被占用了") from last


@dataclass
class RunningServer:
    """后台运行的图谱服务：用于交互界面「一键打开」，可随时停止。"""

    server: WikiViewServer
    thread: threading.Thread

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        return f"http://{shown}:{port}/"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def start_background(
    index: WikiIndex | None = None,
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
) -> RunningServer:
    """在后台线程里启动服务，立即返回；调用方负责 ``stop()``。"""
    server = create_server(index, host, port)
    thread = threading.Thread(target=server.serve_forever, name="sift-wiki-web", daemon=True)
    thread.start()
    return RunningServer(server=server, thread=thread)


def serve(
    index: WikiIndex | None = None,
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
) -> None:
    """前台阻塞运行，Ctrl-C 退出。"""
    server = create_server(index, host, port)
    actual_host, actual_port = server.server_address[:2]
    shown = "127.0.0.1" if actual_host in ("0.0.0.0", "::") else actual_host
    url = f"http://{shown}:{actual_port}/"
    print(f"SiftWiki 图谱：{url}（Ctrl-C 停止）", flush=True)
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
    finally:
        server.server_close()
