/* Mac Studio Cluster - Activity Monitor (frontend)
   Polls /api/state and /api/history and renders. Every number shown here comes
   from the fleet; nothing is simulated. Where a figure is easy to misread -
   SoC power especially - the label says so rather than the tooltip. */

const GIB = 1024 ** 3;
const $ = (id) => document.getElementById(id);

const state = {
  data: null,
  history: [],
  // ?simple=1 / ?simple=0 overrides the stored preference, so a particular
  // view can be linked to or opened straight into.
  simple: new URLSearchParams(location.search).has("simple")
    ? new URLSearchParams(location.search).get("simple") !== "0"
    : localStorage.getItem("mcm.simple") === "1",
  hostMetric: localStorage.getItem("mcm.hostMetric") || "GPU",
  selectedDeployment: null,
};

/* ── formatting ──────────────────────────────────────────────────────────── */

const fmtPct = (v) => (v >= 99.95 ? "100" : v >= 10 ? v.toFixed(0) : v.toFixed(1));
const gib = (b) => b / GIB;

function fmtGB(bytes, digits = 1) {
  const g = gib(bytes);
  return g >= 1000 ? (g / 1024).toFixed(2) + " TB" : g.toFixed(digits) + " GB";
}

function fmtW(w) {
  if (w >= 100) return w.toFixed(0);
  if (w >= 10) return w.toFixed(1);
  if (w >= 1) return w.toFixed(2);
  return w.toFixed(3);
}

function fmtDur(s) {
  s = Math.max(0, Math.floor(s));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60), sec = s % 60;
  if (d) return `${d}d ${h}h ${m}m`;
  if (h) return `${h}h ${m}m ${sec}s`;
  return `${m}m ${sec}s`;
}

function ago(s) {
  if (s == null) return "never";
  if (s < 2) return "just now";
  if (s < 60) return `${Math.floor(s)}s ago`;
  return `${Math.floor(s / 60)}m ago`;
}

/* ── gauge ───────────────────────────────────────────────────────────────── */

const R = 58, C = 2 * Math.PI * R, SPAN = 0.783;   // 282° arc, gap at the bottom

function gaugeSVG(pct, id) {
  const frac = Math.max(0, Math.min(100, pct)) / 100;
  return `<svg width="132" height="132" viewBox="0 0 132 132">
    <defs>
      <linearGradient id="g${id}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#2fd873"/><stop offset="100%" stop-color="#6affa5"/>
      </linearGradient>
      <filter id="f${id}" x="-50%" y="-50%" width="200%" height="200%">
        <feGaussianBlur stdDeviation="4.5" result="b"/>
        <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
      </filter>
    </defs>
    <circle cx="66" cy="66" r="${R}" fill="none" stroke="#16203a" stroke-width="11"
            stroke-linecap="round" stroke-dasharray="${SPAN * C} ${C}"/>
    ${frac > 0.004 ? `<circle cx="66" cy="66" r="${R}" fill="none" stroke="url(#g${id})"
            stroke-width="11" stroke-linecap="round" filter="url(#f${id})"
            stroke-dasharray="${frac * SPAN * C} ${C}"
            style="transition:stroke-dasharray .5s ease"/>` : ""}
  </svg>`;
}

/* ── node cards ──────────────────────────────────────────────────────────── */

function nodeCard(n, idx) {
  if (!n.online) {
    return `<div class="node offline">
      <div class="gauge">${gaugeSVG(0, idx)}
        <div class="lbl"><div class="val" style="color:#5a6a8c">—</div>
        <div class="cap">GPU</div></div></div>
      <div class="ninfo">
        <div class="ntitle"><i class="dot down"></i><span class="h">${n.host}</span></div>
        <div class="nsub">${n.host}.local · offline</div>
        <div class="err">${n.error || "unreachable"}</div>
      </div></div>`;
  }

  const m = n.mem;
  const modelPct = Math.min(100, m.model_rss_pct);
  const otherPct = Math.max(0, Math.min(100 - modelPct, m.used_pct - modelPct));
  const busy = n.gpu_pct > 5;
  const noSensor = n.sensors_ok === false;
  const roleCls = n.role === "coordinator" ? "coordinator" : n.role === "worker" ? "worker" : "";
  const layers = n.layers && n.role !== "idle"
    ? ` · layers ${n.layers.start}–${n.layers.end}` : "";
  const linkWarn = n.links.active < (n.ports_expected || 3);
  const orphan = n.gpu_orphaned;

  return `<div class="node ${busy ? "active" : ""}">
    <div class="gauge">${gaugeSVG(n.gpu_pct, idx)}
      <div class="lbl">
        <div class="val" style="color:${noSensor ? "#f0b429" : busy ? "#eafff2" : "#8a99bd"}">${
          noSensor ? "—" : `${fmtPct(n.gpu_pct)}<sup>%</sup>`}</div>
        <div class="cap">GPU</div>
      </div>
    </div>
    <div class="ninfo">
      <div>
        <div class="ntitle">
          <i class="dot ${busy ? "busy" : linkWarn ? "warn" : "up"}"></i>
          <span class="h">${n.host}.local</span>
        </div>
        ${noSensor ? `<div class="err">powermetrics returned no sample — check passwordless sudo</div>` : ""}
        ${orphan ? `<div class="err">GPU holding ${fmtGB(n.gpu_alloc)} with no live deployment — orphaned, needs a reboot to reclaim</div>` : ""}
        <div class="nsub">${n.host}.local · <span class="role ${roleCls}">${n.role}</span>${
          n.rank != null && n.role !== "idle" ? ` · rank ${n.rank}` : ""}<span class="extra">${layers}</span></div>
      </div>
      <div class="metrics">
        <div class="metric"><div class="k">CPU</div>
          <div class="v">${n.cpu_pct.toFixed(1)}<small>%</small></div></div>
        <div class="metric"><div class="k">SoC power</div>
          <div class="v">${fmtW(n.soc_w.total)}<small>W</small></div></div>
        <div class="metric detail-only"><div class="k">Links</div>
          <div class="v" style="color:${linkWarn ? "#f0b429" : "inherit"}">${n.links.active}<small>/${n.ports_expected || 3}</small></div></div>
      </div>
      <div class="bar-block">
        <div class="brow"><span>Memory</span>
          <span class="amt">${gib(m.used).toFixed(1)} / ${gib(m.total).toFixed(0)} GB</span></div>
        <div class="bar">
          <i class="model" style="width:${modelPct}%"></i>
          <i class="other" style="width:${otherPct}%"></i>
        </div>
        ${m.model_rss > 2 * GIB ? `<div class="brow" style="margin-top:5px;margin-bottom:0">
          <span>${m.top_proc}</span><span class="amt">${fmtGB(m.model_rss)} resident</span>
        </div>` : ""}
      </div>
    </div>
  </div>`;
}

/* ── sidebar ─────────────────────────────────────────────────────────────── */

function renderSidebar(d) {
  const o = d.omlx || {};

  const deps = o.deployments || [];
  const sel = $("preset");
  const want = state.selectedDeployment || (o.job && o.job.deployment_id) ||
               (deps[0] && deps[0].id) || "";
  const sig = deps.map((x) => x.id).join("|") + "::" + want;
  if (sel.dataset.sig !== sig) {
    sel.dataset.sig = sig;
    sel.innerHTML = deps.length
      ? deps.map((x) => `<option value="${x.id}">${x.id.replace(/-[0-9a-f]{12}$/, "")} · ${x.world_size}× ${x.backend}</option>`).join("")
      : `<option>no deployments</option>`;
    if (deps.some((x) => x.id === want)) sel.value = want;
  }

  const job = o.job;
  const chosen = deps.find((x) => x.id === sel.value);
  const liveModel = job && job.live ? job.model : null;
  $("model").textContent = liveModel || (chosen && chosen.model) || "—";
  $("model").style.color = liveModel ? "var(--green)" : "var(--text-dim)";

  // Host list: the sidebar percentage tracks whichever metric is toggled.
  const metric = state.hostMetric;
  $("hosts-toggle").textContent = metric;
  $("hosts").innerHTML = d.nodes.map((n) => {
    if (!n.online) return `<div class="host-row off"><i class="dot down"></i>
      <span class="name">${n.host}.local</span><span class="pct">—</span></div>`;
    const v = metric === "GPU" ? n.gpu_pct : metric === "CPU" ? n.cpu_pct : n.mem.used_pct;
    const busy = n.gpu_pct > 5;
  const noSensor = n.sensors_ok === false;
    return `<div class="host-row"><i class="dot ${busy ? "busy" : "up"}"></i>
      <span class="name">${n.host}.local</span>
      <span class="pct">${fmtPct(v)}%</span></div>`;
  }).join("");

  $("port").textContent = `Port ${d.port.toLocaleString()}`;
  const bn = document.getElementById("backend-name");
  if (bn) bn.textContent = o.ok ? (o.backend || "Cluster").toUpperCase() : "Cluster";
  const met = o.metrics || {};
  const lines = [];
  if (o.ok) {
    if (job && job.live) {
      lines.push(`${job.model || "model"} · <b style="color:var(--green)">live</b>`);
      lines.push(`${job.world_size}× ${(job.backend || "").toUpperCase()} · ${
        met.active_requests} queued`);
      lines.push(`<span style="color:var(--text-faint)">no completion counter on this backend</span>`);
    } else {
      lines.push(`${(o.backend || "").toUpperCase()} fabric up · no model loaded`);
    }
    lines.push(`<span style="color:var(--text-faint)">polled ${ago(d.poll.omlx_age_s)}</span>`);
  } else {
    lines.push(`<span style="color:#ff8b84">cluster API unreachable</span>`);
    if (o.error) lines.push(`<span style="color:var(--text-faint)">${String(o.error).slice(0, 54)}</span>`);
  }
  $("server-lines").innerHTML = lines.join("<br>");

  const btn = $("monitor-btn");
  btn.className = "tbtn " + (d.monitoring ? "danger" : "go");
  btn.querySelector("span").textContent = d.monitoring ? "Stop Monitoring" : "Start Monitoring";
  $("version").textContent = `v${d.version} · ${d.nodes.length} nodes · head ${d.head}`;
}

/* ── interconnect ────────────────────────────────────────────────────────── */

function renderLinks(d) {
  const link = (d.omlx && d.omlx.link) || {};
  const pill = $("link-pill");
  pill.textContent = link.state || "unknown";
  pill.className = "pill " + (link.ready ? "" : "warn");

  const c = d.cluster;
  const degraded = c.mesh_expected && c.mesh_links < c.mesh_expected;
  $("link-detail").innerHTML = c.mesh_expected
    ? `<b>${c.mesh_links}/${c.mesh_expected}</b> links up` +
      (degraded
        ? ` — mesh degraded; these links decay with uptime and a reboot has restored all of them every time`
        : ` — full mesh`)
    : "";

  $("links").innerHTML = d.nodes.map((n) => {
    if (!n.online) return `<div class="lnode"><div class="lh">${n.host} · offline</div>
      <div class="ports">${"<i class='port'>—</i>".repeat(6)}</div></div>`;
    const ports = n.links.ifaces.map((l) =>
      `<i class="port ${l.status === "active" ? "active" : ""}">${l.if.replace("en", "")}</i>`).join("");
    const exp = d.cluster.ports_expected;
    const nodeOk = n.links.active >= exp;
    return `<div class="lnode">
      <div class="lh">${n.host} · <span style="color:${
        nodeOk ? "var(--green)" : "var(--amber)"}">${n.links.active}/${exp}</span></div>
      <div class="ports">${ports}</div></div>`;
  }).join("");
}

/* ── chart ───────────────────────────────────────────────────────────────── */

function drawChart() {
  const cv = $("chart"), s = state.history;
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (!w || !h) return;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);

  // grid
  g.strokeStyle = "#141d33"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = Math.round((h - 1) * i / 4) + .5;
    g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke();
  }

  if (s.length < 2) {
    g.fillStyle = "#5a6a8c";
    g.font = "11px ui-monospace, monospace";
    g.fillText("collecting…", 8, h / 2);
    return;
  }

  const now = Date.now() / 1000;
  const win = state.windowS || 900;
  const x = (t) => w * (1 - (now - t) / win);
  const y = (v) => h - 3 - (h - 6) * Math.max(0, Math.min(100, v)) / 100;

  const series = [
    { key: "gpu", stroke: "#3ee07f", fill: "rgba(62,224,127,.16)" },
    { key: "mem", stroke: "#4d8dff", fill: "rgba(77,141,255,.14)" },
  ];

  for (const ser of series) {
    // filled area
    g.beginPath();
    g.moveTo(x(s[0].t), h);
    for (const p of s) g.lineTo(x(p.t), y(p[ser.key]));
    g.lineTo(x(s[s.length - 1].t), h);
    g.closePath();
    g.fillStyle = ser.fill; g.fill();
    // line
    g.beginPath();
    s.forEach((p, i) => (i ? g.lineTo(x(p.t), y(p[ser.key])) : g.moveTo(x(p.t), y(p[ser.key]))));
    g.strokeStyle = ser.stroke; g.lineWidth = 1.6;
    g.lineJoin = "round"; g.stroke();
  }
}

/* ── main render ─────────────────────────────────────────────────────────── */

function render() {
  const d = state.data;
  if (!d) return;
  const c = d.cluster;

  const stale = d.poll.nodes_age_s != null && d.poll.nodes_age_s > d.poll.interval_s * 3;
  const allUp = c.nodes_online === c.nodes_total;
  const pill = $("pill");
  const stalled = (d.throughput || {}).stalled;
  pill.className = "pill " + (!allUp || stalled ? "bad" : stale ? "warn" : "");
  const orphans = d.orphaned || [];
  pill.className = "pill " + (!allUp || stalled || orphans.length ? "bad" : stale ? "warn" : "");
  pill.textContent = stalled
    ? `● engine stalled · ${d.throughput.active} in flight, 0 completed/min`
    : orphans.length
    ? `● orphaned GPU memory on ${orphans.join(", ")}`
    : `● ${c.nodes_online} / ${c.nodes_total} nodes · ${fmtPct(c.avg_gpu)}% avg`;

  $("grid").innerHTML = d.nodes.map(nodeCard).join("");
  renderSidebar(d);
  renderLinks(d);

  // Residency cannot distinguish a saturated engine from a productive one.
  // The completion counter can: pinned GPUs with nothing finishing is a stall.
  const t = d.throughput || {};
  const thr = $("s-thr");
  if (t.completions_60s == null) {
    thr.innerHTML = `n/a<small> · ${t.active || 0} queued</small>`;
    thr.style.color = "var(--text-faint)";
  } else {
    thr.innerHTML = `${t.completions_60s}<small>/min · ${t.active} active</small>`;
    thr.style.color = t.stalled ? "var(--red)" : "";
  }
  $("thr-block").classList.toggle("stalled", !!t.stalled);

  $("s-power").innerHTML = `${fmtW(c.soc_w)}<small>W</small>`;
  $("s-gpu").innerHTML = `${fmtPct(c.avg_gpu)}<small>%</small>`;
  $("s-mem").innerHTML = `${gib(c.mem_used).toFixed(0)}<small>/${gib(c.mem_total).toFixed(0)}G</small>`;
  $("s-rss").innerHTML = `${gib(c.model_rss).toFixed(1)}<small>GB</small>`;
  $("s-note").innerHTML =
    `SoC rails only (CPU+GPU+ANE) — <b>not wall power</b>. No PSU, fans, display or SSD, and there is no wall meter on this fleet.`;

  $("chart-title").textContent =
    `Cluster activity · last ${Math.round((state.windowS || 900) / 60)} min`;
  $("poll-info").innerHTML = d.monitoring
    ? `poll ${d.poll.nodes_ms}ms · ${ago(d.poll.nodes_age_s)}`
    : `<b style="color:var(--amber)">monitoring stopped</b>`;

  drawChart();
}

/* ── polling ─────────────────────────────────────────────────────────────── */

async function tick() {
  try {
    const [s, hist] = await Promise.all([
      fetch("/api/state").then((r) => r.json()),
      fetch("/api/history").then((r) => r.json()),
    ]);
    state.data = s;
    state.history = hist.samples || [];
    state.windowS = hist.window_s || 900;
    render();
  } catch (e) {
    const pill = $("pill");
    pill.className = "pill bad";
    pill.textContent = "● backend unreachable";
  }
}

/* ── wiring ──────────────────────────────────────────────────────────────── */

$("simple-btn").onclick = () => {
  state.simple = !state.simple;
  localStorage.setItem("mcm.simple", state.simple ? "1" : "0");
  applySimple();
};
function applySimple() {
  document.body.classList.toggle("simple", state.simple);
  const b = $("simple-btn");
  b.textContent = state.simple ? "Simple" : "Detailed";
  b.classList.toggle("on", !state.simple);
  drawChart();
}

$("hosts-toggle").onclick = () => {
  const order = ["GPU", "CPU", "MEM"];
  state.hostMetric = order[(order.indexOf(state.hostMetric) + 1) % order.length];
  localStorage.setItem("mcm.hostMetric", state.hostMetric);
  if (state.data) renderSidebar(state.data);
};

$("preset").onchange = (e) => {
  state.selectedDeployment = e.target.value;
  if (state.data) renderSidebar(state.data);
};

$("monitor-btn").onclick = async () => {
  const on = !(state.data && state.data.monitoring);
  await fetch("/api/monitoring", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ on }),
  });
  tick();
};

window.addEventListener("resize", drawChart);
applySimple();
tick();
setInterval(tick, 2000);
