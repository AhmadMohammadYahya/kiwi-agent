"""Lightweight Web UI server for viewing Kiwi cross-session Audit Logs & Analytics."""

from __future__ import annotations

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .memory import MemoryStore

AUDIT_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Kiwi — Cross-Session Audit Log</title>
  <style>
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --surface-2: #11161c;
      --border: #30363d;
      --green: #4ade80;
      --green-strong: #22c55e;
      --blue: #60a5fa;
      --purple: #c084fc;
      --red: #f87171;
      --amber: #facc15;
      --text: #e6edf3;
      --muted: #8b949e;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; padding: 24px; }
    .wrap { max-width: 1260px; margin: 0 auto; display: flex; flex-direction: column; gap: 18px; }
    header { display: flex; justify-content: space-between; align-items: center; background: var(--surface); border: 1px solid #2ea043; border-radius: 10px; padding: 16px 20px; }
    h1 { font-size: 1.4rem; color: var(--green); }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
    .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; }
    .kpi .v { font-size: 1.5rem; font-weight: 700; color: var(--green); font-family: ui-monospace, monospace; }
    .kpi .k { font-size: 0.82rem; color: var(--muted); margin-top: 2px; }
    .charts-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; }
    .chart-card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px 18px; display: flex; flex-direction: column; gap: 12px; }
    .chart-title { font-size: 0.95rem; font-weight: 700; color: var(--text); display: flex; justify-content: space-between; align-items: center; }
    .legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 0.8rem; color: var(--muted); }
    .legend span { display: inline-flex; align-items: center; gap: 5px; }
    .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
    .cat-layout { display: grid; grid-template-columns: 160px 1fr; gap: 16px; align-items: center; }
    .cat-list { display: flex; flex-direction: column; gap: 8px; font-size: 0.85rem; }
    .cat-row { display: grid; grid-template-columns: 95px 1fr 56px; align-items: center; gap: 8px; }
    .bar-bg { height: 8px; background: var(--bg); border-radius: 4px; overflow: hidden; }
    .bar-fill { height: 100%; border-radius: 4px; }
    .filters { display: flex; flex-wrap: wrap; gap: 10px; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
    select, input, button { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px; font-size: 0.9rem; }
    button { cursor: pointer; border-color: #2ea043; color: var(--green); font-weight: 600; }
    table { width: 100%; border-collapse: collapse; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; font-size: 0.88rem; }
    th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { background: var(--surface-2); color: var(--green); font-weight: 700; }
    .mono { font-family: ui-monospace, monospace; font-size: 0.82rem; }
    .st-ok { color: var(--green); font-weight: 700; }
    .st-blocked, .st-denied, .st-error { color: var(--red); font-weight: 700; }
    .st-pending { color: var(--amber); font-weight: 700; }
    pre { background: var(--bg); border: 1px solid var(--border); padding: 8px; border-radius: 6px; overflow-x: auto; max-height: 220px; margin-top: 6px; font-size: 0.8rem; }
    @media (max-width: 640px) { .charts-grid { grid-template-columns: 1fr; } .cat-layout { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Kiwi — Cross-Session Audit Log</h1>
      <button onclick="loadAll()">Refresh</button>
    </header>

    <div class="kpis" id="kpis"></div>

    <div class="charts-grid">
      <div class="chart-card">
        <div class="chart-title">
          <span>Latency Percentiles (p50 / p90 / p95 / p99 / max)</span>
          <span class="mono" id="lat-count" style="color:var(--muted);"></span>
        </div>
        <svg id="chart-percentiles" viewBox="0 0 460 190" width="100%"></svg>
      </div>

      <div class="chart-card">
        <div class="chart-title">
          <span>Event Categorization (Prompts vs Tools vs Other)</span>
        </div>
        <div class="cat-layout">
          <svg id="chart-donut" viewBox="0 0 160 160" width="150" height="150"></svg>
          <div class="cat-list" id="cat-list"></div>
        </div>
      </div>

      <div class="chart-card">
        <div class="chart-title">
          <span>Requests &amp; Events Over Time</span>
          <div class="legend">
            <span><i class="dot" style="background:#4ade80;"></i>Total</span>
            <span><i class="dot" style="background:#60a5fa;"></i>Prompts</span>
            <span><i class="dot" style="background:#c084fc;"></i>Tools</span>
            <span><i class="dot" style="background:#f87171;"></i>Flagged</span>
          </div>
        </div>
        <svg id="chart-over-time" viewBox="0 0 460 190" width="100%"></svg>
      </div>

      <div class="chart-card">
        <div class="chart-title">
          <span>Latency Over Time (with P95 &amp; P99 Thresholds)</span>
          <div class="legend">
            <span><i class="dot" style="background:#facc15;"></i>P95</span>
            <span><i class="dot" style="background:#f87171;"></i>P99</span>
          </div>
        </div>
        <svg id="chart-lat-time" viewBox="0 0 460 190" width="100%"></svg>
      </div>
    </div>

    <div class="filters">
      <select id="f-session" onchange="onSessionChange()"><option value="">All Sessions</option></select>
      <select id="f-type" onchange="loadLogs()">
        <option value="">All Types</option>
        <option value="prompt">prompt</option>
        <option value="tool_call">tool_call</option>
        <option value="guardrail">guardrail</option>
        <option value="classifier">classifier</option>
        <option value="subagent">subagent</option>
        <option value="web_search">web_search</option>
        <option value="browser">browser</option>
        <option value="mcp">mcp</option>
        <option value="checkpoint">checkpoint</option>
        <option value="error">error</option>
      </select>
      <select id="f-status" onchange="loadLogs()">
        <option value="">All Statuses</option>
        <option value="ok">ok</option>
        <option value="blocked">blocked</option>
        <option value="denied">denied</option>
        <option value="error">error</option>
      </select>
      <input id="f-q" placeholder="Search summary or details..." oninput="loadLogs()" style="flex:1; min-width:200px;" />
    </div>

    <table>
      <thead>
        <tr>
          <th>Time</th>
          <th>Session</th>
          <th>Type</th>
          <th>Actor</th>
          <th>Status</th>
          <th>Duration</th>
          <th>Summary &amp; Details</th>
        </tr>
      </thead>
      <tbody id="rows"></tbody>
    </table>
  </div>

  <script>
    const TYPE_COLORS = {
      prompt: "#60a5fa",
      tool_call: "#4ade80",
      web_search: "#38bdf8",
      browser: "#c084fc",
      mcp: "#a78bfa",
      subagent: "#34d399",
      classifier: "#facc15",
      guardrail: "#fb923c",
      checkpoint: "#94a3b8",
      error: "#f87171",
    };

    function esc(s) {
      return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
    }

    function renderPercentiles(p) {
      document.getElementById("lat-count").textContent = `${p.count} timed events`;
      const svg = document.getElementById("chart-percentiles");
      const items = [
        { label: "avg", val: p.avg_ms, color: "#60a5fa" },
        { label: "p50", val: p.p50_ms, color: "#4ade80" },
        { label: "p90", val: p.p90_ms, color: "#22c55e" },
        { label: "p95", val: p.p95_ms, color: "#facc15" },
        { label: "p99", val: p.p99_ms, color: "#fb923c" },
        { label: "max", val: p.max_ms, color: "#f87171" },
      ];
      const maxVal = Math.max(...items.map(i => i.val), 1);
      const baseY = 152, maxH = 112, barW = 48, gap = 22, startX = 30;
      let html = `<line x1="20" y1="${baseY}" x2="444" y2="${baseY}" stroke="#30363d" stroke-width="1"/>`;
      items.forEach((it, idx) => {
        const h = it.val > 0 ? Math.max(6, Math.round((it.val / maxVal) * maxH)) : 2;
        const x = startX + idx * (barW + gap);
        const y = baseY - h;
        html += `
          <rect x="${x}" y="${y}" width="${barW}" height="${h}" rx="5" fill="${it.color}" opacity="0.9"/>
          <text x="${x + barW/2}" y="${y - 6}" fill="#e6edf3" font-size="11" font-weight="700" text-anchor="middle" font-family="ui-monospace, monospace">${it.val.toFixed(0)}ms</text>
          <text x="${x + barW/2}" y="${baseY + 18}" fill="#8b949e" font-size="11" font-weight="700" text-anchor="middle" font-family="ui-monospace, monospace">${it.label}</text>
        `;
      });
      svg.innerHTML = html;
    }

    function renderCategorization(byType) {
      const svg = document.getElementById("chart-donut");
      const list = document.getElementById("cat-list");
      const total = byType.reduce((a, b) => a + b.count, 0);
      if (!total) {
        svg.innerHTML = `<circle cx="80" cy="80" r="54" fill="none" stroke="#30363d" stroke-width="18"/><text x="80" y="84" fill="#8b949e" font-size="12" text-anchor="middle">0 events</text>`;
        list.innerHTML = `<div style="color:var(--muted);">No events yet.</div>`;
        return;
      }

      const r = 54, circ = 2 * Math.PI * r;
      let offset = 0;
      let circles = "";
      byType.forEach(item => {
        const frac = item.count / total;
        const dash = frac * circ;
        const color = TYPE_COLORS[item.type] || "#94a3b8";
        circles += `<circle cx="80" cy="80" r="${r}" fill="none" stroke="${color}" stroke-width="18" stroke-dasharray="${dash} ${circ - dash}" stroke-dashoffset="${-offset}" transform="rotate(-90 80 80)"/>`;
        offset += dash;
      });
      svg.innerHTML = circles + `
        <text x="80" y="77" fill="#e6edf3" font-size="18" font-weight="700" text-anchor="middle" font-family="ui-monospace, monospace">${total}</text>
        <text x="80" y="94" fill="#8b949e" font-size="10" text-anchor="middle">EVENTS</text>
      `;

      list.innerHTML = byType.slice(0, 7).map(item => {
        const pct = Math.round((item.count / total) * 100);
        const color = TYPE_COLORS[item.type] || "#94a3b8";
        return `
          <div class="cat-row">
            <span class="mono" style="color:${color};">${esc(item.type)}</span>
            <div class="bar-bg"><div class="bar-fill" style="width:${pct}%;background:${color};"></div></div>
            <span class="mono" style="text-align:right;color:var(--muted);">${item.count} (${pct}%)</span>
          </div>
        `;
      }).join("");
    }

    function renderOverTime(series) {
      const svg = document.getElementById("chart-over-time");
      if (!series.length) {
        svg.innerHTML = `<text x="230" y="95" fill="#8b949e" font-size="12" text-anchor="middle">No time-series data yet</text>`;
        return;
      }
      const padL = 34, padR = 16, padT = 16, padB = 30;
      const w = 460 - padL - padR, h = 190 - padT - padB;
      const maxVal = Math.max(...series.map(s => s.total), 1);

      const xFor = i => series.length === 1 ? padL + w/2 : padL + (i / (series.length - 1)) * w;
      const yFor = v => padT + h - (v / maxVal) * h;

      const poly = (key, color, width) => {
        const pts = series.map((s, i) => `${xFor(i).toFixed(1)},${yFor(s[key]).toFixed(1)}`).join(" ");
        return `<polyline fill="none" stroke="${color}" stroke-width="${width}" points="${pts}"/>` +
          series.map((s, i) => `<circle cx="${xFor(i).toFixed(1)}" cy="${yFor(s[key]).toFixed(1)}" r="2.8" fill="${color}"/>`).join("");
      };

      const firstLbl = series[0].bucket.slice(11);
      const lastLbl = series[series.length - 1].bucket.slice(11);
      svg.innerHTML = `
        <line x1="${padL}" y1="${padT + h}" x2="${padL + w}" y2="${padT + h}" stroke="#30363d"/>
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + h}" stroke="#30363d"/>
        <text x="${padL - 6}" y="${padT + 4}" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">${maxVal}</text>
        <text x="${padL - 6}" y="${padT + h}" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">0</text>
        ${poly("total", "#4ade80", 2.2)}
        ${poly("prompts", "#60a5fa", 1.8)}
        ${poly("tools", "#c084fc", 1.8)}
        ${poly("flagged", "#f87171", 1.6)}
        <text x="${padL}" y="182" fill="#8b949e" font-size="10" font-family="ui-monospace, monospace">${esc(firstLbl)}</text>
        <text x="${padL + w}" y="182" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">${esc(lastLbl)}</text>
      `;
    }

    function renderLatencyOverTime(points, p) {
      const svg = document.getElementById("chart-lat-time");
      if (!points.length) {
        svg.innerHTML = `<text x="230" y="95" fill="#8b949e" font-size="12" text-anchor="middle">No timed events yet</text>`;
        return;
      }
      const padL = 44, padR = 16, padT = 16, padB = 30;
      const w = 460 - padL - padR, h = 190 - padT - padB;
      const maxVal = Math.max(...points.map(pt => pt.duration_ms), p.p99_ms, 1);

      const xFor = i => points.length === 1 ? padL + w/2 : padL + (i / (points.length - 1)) * w;
      const yFor = v => padT + h - (v / maxVal) * h;

      const ptsStr = points.map((pt, i) => `${xFor(i).toFixed(1)},${yFor(pt.duration_ms).toFixed(1)}`).join(" ");
      const y95 = yFor(p.p95_ms).toFixed(1);
      const y99 = yFor(p.p99_ms).toFixed(1);

      svg.innerHTML = `
        <line x1="${padL}" y1="${padT + h}" x2="${padL + w}" y2="${padT + h}" stroke="#30363d"/>
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + h}" stroke="#30363d"/>
        <line x1="${padL}" y1="${y95}" x2="${padL + w}" y2="${y95}" stroke="#facc15" stroke-dasharray="4 3" stroke-width="1.2"/>
        <line x1="${padL}" y1="${y99}" x2="${padL + w}" y2="${y99}" stroke="#f87171" stroke-dasharray="4 3" stroke-width="1.2"/>
        <text x="${padL - 5}" y="${padT + 4}" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">${maxVal.toFixed(0)}ms</text>
        <text x="${padL - 5}" y="${padT + h}" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">0</text>
        <polyline fill="none" stroke="#4ade80" stroke-width="2" points="${ptsStr}"/>
        ${points.map((pt, i) => `<circle cx="${xFor(i).toFixed(1)}" cy="${yFor(pt.duration_ms).toFixed(1)}" r="2.8" fill="${pt.duration_ms >= p.p95_ms ? '#f87171' : '#4ade80'}"/>`).join("")}
        <text x="${padL}" y="182" fill="#8b949e" font-size="10" font-family="ui-monospace, monospace">${esc(points[0].timestamp)}</text>
        <text x="${padL + w}" y="182" fill="#8b949e" font-size="10" text-anchor="end" font-family="ui-monospace, monospace">${esc(points[points.length - 1].timestamp)}</text>
      `;
    }

    async function loadSummaryAndAnalytics() {
      const sid = document.getElementById("f-session").value;
      const [sumRes, anaRes] = await Promise.all([
        fetch("/api/summary"),
        fetch("/api/analytics?session_id=" + encodeURIComponent(sid)),
      ]);
      const data = await sumRes.json();
      const ana = await anaRes.json();

      document.getElementById("kpis").innerHTML = `
        <div class="kpi"><div class="v">${data.total_events}</div><div class="k">Total Audit Events</div></div>
        <div class="kpi"><div class="v">${data.sessions_count}</div><div class="k">Sessions Audited</div></div>
        <div class="kpi"><div class="v">${data.flagged_events}</div><div class="k">Flagged / Errors</div></div>
        <div class="kpi"><div class="v">${ana.percentiles.p50_ms.toFixed(0)}ms</div><div class="k">p50 Latency</div></div>
        <div class="kpi"><div class="v" style="color:var(--amber);">${ana.percentiles.p95_ms.toFixed(0)}ms</div><div class="k">p95 Latency</div></div>
        <div class="kpi"><div class="v" style="color:var(--red);">${ana.percentiles.p99_ms.toFixed(0)}ms</div><div class="k">p99 Latency</div></div>
      `;

      const sel = document.getElementById("f-session");
      const cur = sel.value;
      sel.innerHTML = '<option value="">All Sessions</option>' +
        data.sessions.map(s => `<option value="${esc(s.session_id)}">${esc(s.session_id)} (${s.events})</option>`).join("");
      sel.value = cur;

      renderPercentiles(ana.percentiles);
      renderCategorization(ana.by_type);
      renderOverTime(ana.over_time);
      renderLatencyOverTime(ana.latency_series, ana.percentiles);
    }

    async function loadLogs() {
      const params = new URLSearchParams({
        session_id: document.getElementById("f-session").value,
        event_type: document.getElementById("f-type").value,
        status: document.getElementById("f-status").value,
        q: document.getElementById("f-q").value,
      });
      const res = await fetch("/api/audit?" + params.toString());
      const rows = await res.json();
      document.getElementById("rows").innerHTML = rows.map(r => `
        <tr>
          <td class="mono">${esc(r.timestamp)}</td>
          <td class="mono">${esc(r.session_id)}</td>
          <td class="mono">${esc(r.event_type)}</td>
          <td class="mono">${esc(r.actor)}</td>
          <td class="mono st-${esc(r.status)}">${esc(r.status)}</td>
          <td class="mono">${r.duration_ms ? r.duration_ms.toFixed(0) + "ms" : "-"}</td>
          <td>
            <div>${esc(r.summary)}</div>
            ${Object.keys(r.details || {}).length ? `<details><summary style="cursor:pointer;color:#8b949e;font-size:0.8rem;">JSON</summary><pre>${esc(JSON.stringify(r.details, null, 2))}</pre></details>` : ""}
          </td>
        </tr>
      `).join("") || '<tr><td colspan="7" style="text-align:center;color:#8b949e;">No audit events recorded yet.</td></tr>';
    }

    async function onSessionChange() { await loadSummaryAndAnalytics(); await loadLogs(); }
    async function loadAll() { await loadSummaryAndAnalytics(); await loadLogs(); }
    loadAll();
  </script>
</body>
</html>
"""


def create_audit_server(
    memory_store: MemoryStore,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer serving the Kiwi Audit Log Web UI."""

    class AuditHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Keep terminal / TUI clean

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in {"/", "/index.html"}:
                body = AUDIT_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path == "/api/summary":
                self._send_json(memory_store.audit_summary())
                return

            if parsed.path == "/api/analytics":
                qs = parse_qs(parsed.query)
                sid = (qs.get("session_id") or [""])[0]
                self._send_json(memory_store.audit_analytics(session_id=sid))
                return

            if parsed.path == "/api/audit":
                qs = parse_qs(parsed.query)
                logs = memory_store.query_audit_logs(
                    session_id=(qs.get("session_id") or [""])[0],
                    event_type=(qs.get("event_type") or [""])[0],
                    status=(qs.get("status") or [""])[0],
                    query=(qs.get("q") or [""])[0],
                    limit=int((qs.get("limit") or ["200"])[0]),
                )
                self._send_json(logs)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    return ThreadingHTTPServer((host, port), AuditHandler)


def start_audit_server_background(
    memory_store: MemoryStore,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> tuple[ThreadingHTTPServer, str]:
    """Start the audit Web UI in a daemon thread and return (server, url)."""
    server = create_audit_server(memory_store, host=host, port=port)
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{actual_port}"
