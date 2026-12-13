"""``sift wiki serve`` 的前端页面：单文件 HTML + 原生 canvas 力导向图。

没有任何 CDN / npm 依赖，离线可用；图数据由 ``/api/graph`` 每次请求实时重建，
页面只负责布局、筛选、高亮和读原文。
"""

GRAPH_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SiftWiki 图谱</title>
<style>
  :root {
    --bg: #0b1220;
    --panel: #111a2c;
    --line: #22304a;
    --text: #dbe6f5;
    --dim: #7d8da8;
    --accent: #7dd3fc;
    --concept: #38bdf8;
    --skill: #34d399;
    --other: #94a3b8;
    --tag: #a78bfa;
    --source: #fbbf24;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; background: var(--bg); color: var(--text); }
  body {
    font: 13px/1.6 -apple-system, "PingFang SC", "Segoe UI", system-ui, sans-serif;
    display: flex; flex-direction: column; overflow: hidden;
  }
  header {
    display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
    padding: 10px 14px; border-bottom: 1px solid var(--line); background: #0d1526;
  }
  .brand { font-size: 15px; font-weight: 650; letter-spacing: .02em; white-space: nowrap; }
  .brand span { color: var(--accent); font-weight: 400; }
  .grow { flex: 1; }
  .chips { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .chip {
    border: 1px solid var(--line); color: var(--dim); background: transparent;
    border-radius: 999px; padding: 3px 10px; cursor: pointer; font-size: 12px;
    display: inline-flex; align-items: center; gap: 5px; user-select: none;
  }
  .chip:hover { color: var(--text); border-color: #3b4d6d; }
  .chip.on { color: #08111f; background: var(--accent); border-color: var(--accent); font-weight: 600; }
  .chip i { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
  #search {
    width: 220px; padding: 6px 10px; border-radius: 8px; border: 1px solid var(--line);
    background: #0a1120; color: var(--text); outline: none;
  }
  #search:focus { border-color: #3b6fa8; box-shadow: 0 0 0 2px rgba(125,211,252,.15); }
  .stats { display: flex; gap: 10px; color: var(--dim); font-size: 12px; white-space: nowrap; }
  .stats b { color: var(--text); font-weight: 600; }
  main { position: relative; flex: 1; min-height: 0; }
  canvas { display: block; width: 100%; height: 100%; cursor: grab; touch-action: none; }
  canvas.dragging { cursor: grabbing; }
  aside {
    position: absolute; top: 12px; right: 12px; bottom: 12px; width: min(400px, 46vw);
    background: rgba(15, 23, 40, .97); border: 1px solid var(--line); border-radius: 12px;
    box-shadow: 0 18px 50px rgba(0,0,0,.45); display: flex; flex-direction: column;
    transform: translateX(110%); transition: transform .18s ease; z-index: 5;
  }
  aside.open { transform: none; }
  aside header {
    display: flex; align-items: flex-start; gap: 8px; padding: 12px 14px;
    border-bottom: 1px solid var(--line); background: transparent;
  }
  aside h2 { margin: 0; font-size: 15px; line-height: 1.4; }
  aside .meta { color: var(--dim); font-size: 12px; margin-top: 4px; }
  .kind {
    display: inline-block; font-size: 11px; padding: 1px 8px; border-radius: 999px;
    border: 1px solid currentColor; margin-right: 6px;
  }
  .kind.concept { color: var(--concept); }
  .kind.skill { color: var(--skill); }
  .kind.other { color: var(--other); }
  .close {
    margin-left: auto; background: transparent; border: 0; color: var(--dim);
    font-size: 20px; line-height: 1; cursor: pointer; padding: 2px 4px;
  }
  .close:hover { color: var(--text); }
  #doc { overflow: auto; padding: 12px 16px 20px; }
  #doc h1, #doc h2, #doc h3, #doc h4 { margin: 14px 0 6px; line-height: 1.35; }
  #doc h1 { font-size: 17px; }
  #doc h2 { font-size: 15px; color: var(--accent); }
  #doc h3 { font-size: 14px; }
  #doc h4 { font-size: 13px; color: var(--dim); }
  #doc p { margin: 6px 0; }
  #doc ul { margin: 6px 0; padding-left: 20px; }
  #doc li { margin: 3px 0; }
  #doc pre {
    background: #091020; border: 1px solid var(--line); border-radius: 8px;
    padding: 10px 12px; overflow: auto; font-size: 12px;
  }
  #doc code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  #doc p code, #doc li code { background: #16233a; padding: 1px 5px; border-radius: 4px; }
  #doc a.wl { color: var(--accent); text-decoration: none; border-bottom: 1px dashed currentColor; cursor: pointer; }
  #doc a.wl:hover { color: #bae6fd; }
  .tagbar { display: flex; gap: 6px; flex-wrap: wrap; padding: 0 16px 10px; }
  .tagbar .chip { font-size: 11px; padding: 2px 8px; }
  #legend {
    position: absolute; left: 12px; bottom: 12px; display: flex; gap: 12px; flex-wrap: wrap;
    background: rgba(13, 21, 38, .85); border: 1px solid var(--line); border-radius: 10px;
    padding: 7px 11px; font-size: 12px; color: var(--dim); pointer-events: none;
  }
  #legend span { display: inline-flex; align-items: center; gap: 6px; }
  #legend i.dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
  #legend i.line { width: 18px; height: 0; border-top: 2px solid; display: inline-block; }
  #toast {
    position: absolute; left: 50%; bottom: 22px; transform: translate(-50%, 20px);
    background: #1c2941; border: 1px solid #34507a; color: var(--text);
    padding: 7px 14px; border-radius: 8px; opacity: 0; pointer-events: none;
    transition: all .2s ease; font-size: 12px;
  }
  #toast.show { opacity: 1; transform: translate(-50%, 0); }
  .hint { color: var(--dim); font-size: 12px; }
</style>
</head>
<body>
<header>
  <div class="brand">SiftWiki <span>图谱</span></div>
  <div class="chips" id="kinds"></div>
  <div class="chips" id="types"></div>
  <div class="grow"></div>
  <input id="search" type="search" placeholder="搜索标题 / 标签 / 路径…（Enter 定位）" autocomplete="off">
  <div class="chips"><button class="chip" id="fit">适配</button></div>
  <div class="stats" id="stats"></div>
</header>
<main>
  <canvas id="canvas"></canvas>
  <aside id="panel">
    <header>
      <div>
        <h2 id="pTitle">（未选择）</h2>
        <div class="meta" id="pMeta"></div>
      </div>
      <button class="close" id="pClose" title="关闭">×</button>
    </header>
    <div class="tagbar" id="pTags"></div>
    <div id="doc"><p class="hint">点图上的节点，这里显示整页原文。</p></div>
  </aside>
  <div id="legend">
    <span><i class="dot" style="background:#38bdf8"></i>概念</span>
    <span><i class="dot" style="background:#34d399"></i>技能</span>
    <span><i class="dot" style="background:#94a3b8"></i>其它</span>
    <span><i class="line" style="border-color:#7dd3fc"></i>双链</span>
    <span><i class="line" style="border-color:#a78bfa;border-top-style:dashed"></i>同标签</span>
    <span><i class="line" style="border-color:#fbbf24;border-top-style:dotted"></i>同来源</span>
    <span id="orphanNote"></span>
  </div>
  <div id="toast"></div>
</main>
<script>
(function () {
  "use strict";

  const canvas = document.getElementById("canvas");
  const ctx = canvas.getContext("2d");
  const panel = document.getElementById("panel");
  const docEl = document.getElementById("doc");
  const toastEl = document.getElementById("toast");

  const KIND_COLOR = { concept: "#38bdf8", skill: "#34d399", other: "#94a3b8" };
  const EDGE_STYLE = {
    link: { color: "#7dd3fc", dash: [], width: 1.4 },
    tag: { color: "#a78bfa", dash: [5, 4], width: 1 },
    source: { color: "#fbbf24", dash: [1, 4], width: 1 }
  };
  const EDGE_LABEL = { link: "双链", tag: "同标签", source: "同来源" };
  const TYPE_LABEL = { concept: "概念", skill: "技能", other: "其它" };

  const state = {
    nodes: [], edges: [], byId: {}, byStem: {},
    enabled: new Set(["link", "tag", "source"]),
    typeFilter: "",
    tagFilter: "",
    query: "",
    selected: null,
    hover: null,
    drag: null,
    panning: null,
    moved: false,
    scale: 1, tx: 0, ty: 0,
    dpr: 1,
    interacted: false,
    fitted: false,
    frames: 0,
    tagCounts: []
  };

  // ---------------------------------------------------------------- 数据

  async function load() {
    const res = await fetch("/api/graph", { cache: "no-store" });
    const data = await res.json();
    const n = Math.max(1, data.nodes.length);
    const radius = 90 + 34 * Math.sqrt(n);
    state.nodes = data.nodes.map((node, i) => Object.assign(node, {
      x: Math.cos((i / n) * Math.PI * 2) * radius + (Math.random() - .5) * 30,
      y: Math.sin((i / n) * Math.PI * 2) * radius + (Math.random() - .5) * 30,
      vx: 0, vy: 0
    }));
    state.edges = data.edges;
    state.byId = {};
    state.byStem = {};
    for (const node of state.nodes) {
      state.byId[node.id] = node;
      state.byStem[node.stem.toLowerCase()] = node;
    }
    const counts = {};
    for (const node of state.nodes) for (const tag of node.tags) {
      const key = tag.replace(/^#/, "").toLowerCase();
      counts[key] = (counts[key] || 0) + 1;
    }
    state.tagCounts = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    renderStats(data);
    renderKindChips();
    renderTypeChips();
    showOrphans(data);
    state.fitted = false;
  }

  function renderStats(data) {
    const s = data.stats;
    const tagChip = state.tagCounts.length ? ` · 标签 <b>${s.tags}</b>` : "";
    document.getElementById("stats").innerHTML =
      `页面 <b>${s.total}</b> · 概念 <b>${s.concepts}</b> · 技能 <b>${s.skills}</b>` +
      tagChip + ` · 边 <b>${s.edges}</b> · 孤岛 <b>${s.orphans}</b>`;
  }

  function renderKindChips() {
    const box = document.getElementById("kinds");
    box.innerHTML = "";
    for (const kind of ["link", "tag", "source"]) {
      const b = document.createElement("button");
      b.className = "chip" + (state.enabled.has(kind) ? " on" : "");
      b.innerHTML = `<i style="background:${EDGE_STYLE[kind].color}"></i>${EDGE_LABEL[kind]}`;
      b.onclick = () => {
        if (state.enabled.has(kind)) state.enabled.delete(kind); else state.enabled.add(kind);
        renderKindChips();
      };
      box.appendChild(b);
    }
  }

  function renderTypeChips() {
    const box = document.getElementById("types");
    box.innerHTML = "";
    const options = [["", "全部"], ["concept", "概念"], ["skill", "技能"]];
    for (const [value, label] of options) {
      const b = document.createElement("button");
      b.className = "chip" + (state.typeFilter === value ? " on" : "");
      b.textContent = label;
      b.onclick = () => { state.typeFilter = value; state.tagFilter = ""; renderTypeChips(); };
      box.appendChild(b);
    }
    for (const [tag, count] of state.tagCounts.slice(0, 8)) {
      const b = document.createElement("button");
      b.className = "chip" + (state.tagFilter === tag ? " on" : "");
      b.textContent = `#${tag} ${count}`;
      b.onclick = () => { state.tagFilter = state.tagFilter === tag ? "" : tag; renderTypeChips(); };
      box.appendChild(b);
    }
  }

  function showOrphans(data) {
    const note = document.getElementById("orphanNote");
    if (!data.orphans.length) {
      note.textContent = "没有孤岛页面 ✓";
      return;
    }
    note.textContent = `孤岛 ${data.orphans.length}：` + data.orphans.map(p => p.split("/").pop().replace(/\.md$/, "")).join("、");
  }

  // ---------------------------------------------------------------- 物理

  function passes(node) {
    if (state.typeFilter && node.kind !== state.typeFilter) return false;
    if (state.tagFilter && !node.tags.some(t => t.replace(/^#/, "").toLowerCase() === state.tagFilter)) return false;
    if (state.query) {
      const q = state.query.toLowerCase();
      const hay = (node.title + " " + node.path + " " + node.tags.join(" ") + " " + node.excerpt).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }

  function filtering() {
    return Boolean(state.query || state.tagFilter || state.typeFilter);
  }

  function edgeVisible(edge) {
    if (!edge.kinds.some(k => state.enabled.has(k))) return false;
    const a = state.byId[edge.source], b = state.byId[edge.target];
    if (!a || !b) return false;
    if (!filtering()) return true;
    if (state.selected && (edge.source === state.selected || edge.target === state.selected)) return true;
    return passes(a) && passes(b);
  }

  function activeSet() {
    if (!state.selected) return null;
    const set = new Set([state.selected]);
    for (const edge of state.edges) {
      if (edge.source === state.selected) set.add(edge.target);
      if (edge.target === state.selected) set.add(edge.source);
    }
    return set;
  }

  function isShown(node) {
    if (!filtering()) return true;
    if (passes(node)) return true;
    if (!state.selected) return false;
    if (node.id === state.selected) return true;
    return state.edges.some(
      e => (e.source === state.selected && e.target === node.id) ||
           (e.target === state.selected && e.source === node.id)
    );
  }

  function simulate() {
    const nodes = state.nodes;
    const repulsion = 5200;
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        const dx = a.x - b.x, dy = a.y - b.y;
        const d2 = dx * dx + dy * dy || 1;
        const d = Math.sqrt(d2);
        if (d > 520) continue;
        const force = repulsion / d2;
        const fx = (dx / d) * force, fy = (dy / d) * force;
        a.vx += fx; a.vy += fy; b.vx -= fx; b.vy -= fy;
      }
      a.vx -= a.x * 0.0016;
      a.vy -= a.y * 0.0016;
    }
    for (const edge of state.edges) {
      if (!edgeVisible(edge)) continue;
      const a = state.byId[edge.source], b = state.byId[edge.target];
      if (!a || !b) continue;
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.hypot(dx, dy) || 1;
      const target = edge.kinds.includes("link") ? 120 : 150;
      const force = (d - target) * 0.0035;
      const fx = (dx / d) * force, fy = (dy / d) * force;
      a.vx += fx; a.vy += fy; b.vx -= fx; b.vy -= fy;
    }
    for (const node of nodes) {
      if (node === state.drag) { node.vx = 0; node.vy = 0; continue; }
      node.vx *= 0.86; node.vy *= 0.86;
      node.x += node.vx; node.y += node.vy;
    }
  }

  // ---------------------------------------------------------------- 绘制

  // 画布位图尺寸只跟着 CSS 盒子走：header 里搜索框 / 统计行换行时盒子会变，
  // 若不在此时同步位图，多余的旧像素会被缩放压进可视区，表现为底部一条拖影。
  function resize() {
    const dpr = state.dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width * dpr));
    const height = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  // 画布盒子变化时：同步位图 → 用户还没手动缩放/平移过就重新适配 → 重绘。
  // 只重绘不重适配的话，加载后 header 换行会让图谱偏到一边、甚至贴边被切。
  function onCanvasResize() {
    resize();
    if (!state.interacted) fitView();
    draw();
  }

  function nodeRadius(node) {
    const base = node.kind === "concept" ? 8 : node.kind === "skill" ? 7 : 5;
    return base + Math.min(node.degree, 10) * 1.15;
  }

  function draw() {
    // 先在单位变换下清整块位图（而不是 clientWidth × clientHeight），
    // 这样任何遗留变换 / 尺寸不一致都不会留下未清区域。
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    ctx.save();
    ctx.translate(state.tx, state.ty);
    ctx.scale(state.scale, state.scale);

    const active = activeSet();
    const shown = isShown;

    for (const edge of state.edges) {
      if (!edgeVisible(edge)) continue;
      const a = state.byId[edge.source], b = state.byId[edge.target];
      if (!a || !b) continue;
      const kind = edge.kinds.find(k => state.enabled.has(k)) || "tag";
      const style = EDGE_STYLE[kind];
      const hot = state.selected && (edge.source === state.selected || edge.target === state.selected);
      ctx.beginPath();
      ctx.setLineDash(style.dash);
      ctx.lineWidth = hot ? 2 : style.width;
      ctx.strokeStyle = style.color;
      ctx.globalAlpha = hot ? 0.95 : 0.45;
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      const curve = Math.min(26, Math.hypot(b.x - a.x, b.y - a.y) * 0.045);
      ctx.moveTo(a.x, a.y);
      ctx.quadraticCurveTo(mx + (b.y - a.y) * 0.04 * curve / 10, my - (b.x - a.x) * 0.04 * curve / 10, b.x, b.y);
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;

    for (const node of state.nodes) {
      if (!shown(node)) continue;
      const dim = Boolean(active && !active.has(node.id));
      const color = KIND_COLOR[node.kind] || KIND_COLOR.other;
      const r = nodeRadius(node);
      ctx.globalAlpha = dim ? 0.16 : 1;
      if (node.degree === 0) {
        ctx.beginPath();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = "#f87171";
        ctx.lineWidth = 1.2;
        ctx.arc(node.x, node.y, r + 4, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.beginPath();
      ctx.fillStyle = color;
      ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
      ctx.fill();
      if (node === state.selected || node === state.hover) {
        ctx.strokeStyle = "#f8fafc";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      const showLabel = !dim && (state.scale > 0.55 || node === state.selected || node === state.hover || (active && active.has(node.id)));
      if (showLabel) {
        const label = node.title.length > 22 ? node.title.slice(0, 21) + "…" : node.title;
        ctx.font = `${Math.max(10, 11 / state.scale)}px -apple-system, "PingFang SC", system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        const tw = ctx.measureText(label).width;
        const ly = node.y + r + 5;
        ctx.globalAlpha = dim ? 0.2 : 0.92;
        ctx.fillStyle = "rgba(11, 18, 32, .78)";
        ctx.fillRect(node.x - tw / 2 - 3, ly - 1, tw + 6, 15);
        ctx.fillStyle = "#dbe6f5";
        ctx.fillText(label, node.x, ly + 1);
      }
      ctx.globalAlpha = 1;
    }
    ctx.restore();
  }

  function loop() {
    state.frames += 1;
    if ((window.devicePixelRatio || 1) !== state.dpr) resize();  // 拖到别的屏幕 / 缩放变化
    simulate();
    if (!state.fitted && state.frames > 60) { fitView(); state.fitted = true; }
    draw();
    requestAnimationFrame(loop);
  }

  // ---------------------------------------------------------------- 视图

  function fitView() {
    const nodes = state.nodes.filter(isShown);
    if (!nodes.length) return;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const node of nodes) {
      minX = Math.min(minX, node.x); maxX = Math.max(maxX, node.x);
      minY = Math.min(minY, node.y); maxY = Math.max(maxY, node.y);
    }
    const w = canvas.clientWidth - (panel.classList.contains("open") ? Math.min(400, canvas.clientWidth * 0.46) : 0);
    const h = canvas.clientHeight;
    const pad = 90;
    const scale = Math.min((w - pad) / Math.max(1, maxX - minX), (h - pad) / Math.max(1, maxY - minY), 1.7);
    state.scale = Math.max(0.3, Math.min(scale, 2.2));
    state.tx = w / 2 - ((minX + maxX) / 2) * state.scale;
    state.ty = h / 2 - ((minY + maxY) / 2) * state.scale;
  }

  function toWorld(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: (clientX - rect.left - state.tx) / state.scale,
      y: (clientY - rect.top - state.ty) / state.scale
    };
  }

  function hitTest(clientX, clientY) {
    const p = toWorld(clientX, clientY);
    let best = null, bestDist = Infinity;
    for (const node of state.nodes) {
      if (!isShown(node)) continue;
      const d = Math.hypot(node.x - p.x, node.y - p.y);
      const r = nodeRadius(node) + 6 / state.scale;
      if (d <= r && d < bestDist) { best = node; bestDist = d; }
    }
    return best;
  }

  // ---------------------------------------------------------------- 交互

  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    state.moved = false;
    state.interacted = true;
    const node = hitTest(event.clientX, event.clientY);
    if (node) {
      state.drag = node;
      node.vx = node.vy = 0;
    } else {
      state.panning = { x: event.clientX, y: event.clientY, tx: state.tx, ty: state.ty };
    }
  });

  canvas.addEventListener("pointermove", (event) => {
    if (state.drag) {
      const p = toWorld(event.clientX, event.clientY);
      state.drag.x = p.x; state.drag.y = p.y;
      state.drag.vx = state.drag.vy = 0;
      state.moved = true;
      canvas.classList.add("dragging");
      return;
    }
    if (state.panning) {
      const dx = event.clientX - state.panning.x;
      const dy = event.clientY - state.panning.y;
      if (Math.abs(dx) + Math.abs(dy) > 5) state.moved = true;
      state.tx = state.panning.tx + dx;
      state.ty = state.panning.ty + dy;
      canvas.classList.add("dragging");
      return;
    }
    state.hover = hitTest(event.clientX, event.clientY);
    canvas.style.cursor = state.hover ? "pointer" : "grab";
  });

  canvas.addEventListener("pointerup", (event) => {
    const node = state.drag;
    const wasMoved = state.moved;
    state.drag = null;
    state.panning = null;
    canvas.classList.remove("dragging");
    if (node && !wasMoved) openPage(node.id); else if (!node && !wasMoved) closePanel();
    state.moved = false;
    if (node) canvas.style.cursor = "pointer";
  });

  canvas.addEventListener("pointercancel", () => {
    state.drag = null; state.panning = null; canvas.classList.remove("dragging");
  });

  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    state.interacted = true;
    const rect = canvas.getBoundingClientRect();
    const mx = event.clientX - rect.left, my = event.clientY - rect.top;
    const factor = Math.exp(-event.deltaY * 0.0015);
    const next = Math.max(0.25, Math.min(3.5, state.scale * factor));
    const ratio = next / state.scale;
    state.tx = mx - (mx - state.tx) * ratio;
    state.ty = my - (my - state.ty) * ratio;
    state.scale = next;
  }, { passive: false });

  const search = document.getElementById("search");
  search.addEventListener("input", () => { state.query = search.value.trim(); });
  search.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    const first = state.nodes.find(passes);
    if (first) { openPage(first.id); focusNode(first); }
  });
  document.getElementById("fit").addEventListener("click", fitView);
  document.getElementById("pClose").addEventListener("click", closePanel);
  window.addEventListener("resize", onCanvasResize);
  // 页面内部重排（header 换行、统计文字变长、面板内容变化）不会触发 window.resize，
  // 用 ResizeObserver 盯住画布盒子本身，盒子一变就同步位图并重绘。
  if (window.ResizeObserver) {
    new ResizeObserver(onCanvasResize).observe(canvas);
  }

  function focusNode(node) {
    if (!node) return;
    state.interacted = true;
    state.scale = Math.max(state.scale, 1);
    const aside = Math.min(400, canvas.clientWidth * 0.46);
    const cx = (canvas.clientWidth - (panel.classList.contains("open") ? aside : 0)) / 2;
    state.tx = cx - node.x * state.scale;
    state.ty = canvas.clientHeight / 2 - node.y * state.scale;
  }

  // ---------------------------------------------------------------- 面板

  function closePanel() {
    state.selected = null;
    panel.classList.remove("open");
  }

  async function openPage(id) {
    const node = state.byId[id];
    if (!node) return;
    state.selected = id;
    panel.classList.add("open");
    document.getElementById("pTitle").textContent = node.title;
    document.getElementById("pMeta").innerHTML =
      `<span class="kind ${node.kind}">${TYPE_LABEL[node.kind] || node.kind}</span>` +
      ` <span>${escapeHtml(node.path)}</span>` +
      (node.updated ? ` · 更新 ${escapeHtml(node.updated)}` : "");
    const tagbar = document.getElementById("pTags");
    tagbar.innerHTML = "";
    for (const tag of node.tags) {
      const chip = document.createElement("button");
      chip.className = "chip";
      chip.textContent = "#" + tag.replace(/^#/, "");
      chip.onclick = () => {
        state.tagFilter = tag.replace(/^#/, "").toLowerCase();
        state.query = "";
        search.value = "";
        renderTypeChips();
      };
      tagbar.appendChild(chip);
    }
    docEl.innerHTML = `<p class="hint">读取 ${escapeHtml(node.path)}…</p>`;
    const res = await fetch("/api/page?path=" + encodeURIComponent(node.path), { cache: "no-store" });
    if (!res.ok) { docEl.innerHTML = `<p class="hint">页面读取失败。</p>`; return; }
    const page = await res.json();
    docEl.innerHTML = markdown(page.body || page.text);
  }

  function escapeHtml(text) {
    return String(text).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
  }

  function resolveLink(target) {
    const clean = target.replace(/^\[\[|\]\]$/g, "").split("|")[0].split("#")[0].trim();
    if (!clean) return null;
    const direct = state.byId[clean.endsWith(".md") ? clean : clean + ".md"];
    if (direct) return direct;
    const stem = clean.split("/").pop().toLowerCase();
    return state.byStem[stem] || null;
  }

  function inline(text) {
    let html = escapeHtml(text);
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/\[\[([^\]]+)\]\]/g, (match, body) => {
      const target = body.split("|")[0];
      const label = body.includes("|") ? body.split("|")[1] : target;
      const node = resolveLink(target);
      if (!node) return `<a class="wl missing" data-missing="${target}">${label}</a>`;
      return `<a class="wl" data-target="${node.id}">${label}</a>`;
    });
    html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
    return html;
  }

  docEl.addEventListener("click", (event) => {
    const link = event.target.closest("a.wl");
    if (!link) return;
    event.preventDefault();
    const target = link.dataset.target;
    if (target) {
      openPage(target);
      focusNode(state.byId[target]);
    } else {
      toast(`悬空链接：${link.dataset.missing}`);
    }
  });

  function markdown(text) {
    const lines = String(text).split("\n");
    let html = "", inCode = false, inList = false;
    const closeList = () => { if (inList) { html += "</ul>"; inList = false; } };
    for (const raw of lines) {
      const line = raw.replace(/\s+$/, "");
      if (line.startsWith("```")) {
        if (inCode) { html += "</code></pre>"; inCode = false; }
        else { closeList(); html += "<pre><code>"; inCode = true; }
        continue;
      }
      if (inCode) { html += escapeHtml(raw) + "\n"; continue; }
      if (!line.trim()) { closeList(); continue; }
      const heading = line.match(/^(#{1,4})\s+(.*)$/);
      if (heading) {
        closeList();
        const level = heading[1].length;
        html += `<h${level}>${inline(heading[2])}</h${level}>`;
        continue;
      }
      const item = line.match(/^\s*[-*]\s+(.*)$/);
      if (item) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += `<li>${inline(item[1])}</li>`;
        continue;
      }
      closeList();
      html += `<p>${inline(line)}</p>`;
    }
    if (inCode) html += "</code></pre>";
    closeList();
    return html;
  }

  let toastTimer = null;
  function toast(text) {
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 1800);
  }

  // ---------------------------------------------------------------- 启动

  resize();
  load().then(() => requestAnimationFrame(loop)).catch((exc) => {
    document.getElementById("doc").innerHTML = `<p class="hint">加载失败：${escapeHtml(String(exc))}</p>`;
  });
})();
</script>
</body>
</html>
"""
