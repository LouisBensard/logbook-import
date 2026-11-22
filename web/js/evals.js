// Tab 4: the evals. How we measure, today against the AI system, configurations, routing, and the conclusion.
import { esc, pct, usd, usd0, num, RUN_LABEL, TRAPS, SOURCES, trapTag } from "./util.js";
import { getEvals } from "./app.js";

const MIN_COST = 36 / 60; // one support minute in dollars

// ------------------------------------------------------------------- small charts

function scatter(points, { w = 560, h = 300, xLabel, yLabel, xFmt, yFmt }) {
  const pad = { l: 52, r: 24, t: 16, b: 42 };
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const xMax = Math.max(...xs) * 1.15 || 1, yMax = Math.max(...ys) * 1.15 || 1;
  const X = (v) => pad.l + (v / xMax) * (w - pad.l - pad.r);
  const Y = (v) => h - pad.b - (v / yMax) * (h - pad.t - pad.b);
  const ticks = (max, n = 4) => Array.from({ length: n + 1 }, (_, i) => (max / n) * i);
  return `<svg class="chart" viewBox="0 0 ${w} ${h}">
    ${ticks(yMax).map((t) => `<line class="gridline" x1="${pad.l}" x2="${w - pad.r}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${pad.l - 8}" y="${Y(t) + 4}" text-anchor="end">${yFmt(t)}</text>`).join("")}
    ${ticks(xMax).map((t) => `<text x="${X(t)}" y="${h - pad.b + 16}" text-anchor="middle">${xFmt(t)}</text>`).join("")}
    <line class="axis" x1="${pad.l}" x2="${w - pad.r}" y1="${h - pad.b}" y2="${h - pad.b}"/>
    <text x="${(w + pad.l) / 2}" y="${h - 6}" text-anchor="middle">${esc(xLabel)}</text>
    <text x="14" y="${(h - pad.b) / 2}" text-anchor="middle" transform="rotate(-90 14 ${(h - pad.b) / 2})">${esc(yLabel)}</text>
    ${points.map((p) => `<g><circle cx="${X(p.x)}" cy="${Y(p.y)}" r="${p.r || 7}" fill="${p.color}" fill-opacity="0.9" stroke="#0b0e13" stroke-width="2"/>
      <text class="val" x="${X(p.x) + (p.anchor === "end" ? -12 : p.anchor === "middle" ? 0 : 12)}" y="${Y(p.y) + 4 + (p.dy || 0)}" text-anchor="${p.anchor || "start"}">${esc(p.label)}</text></g>`).join("")}
  </svg>`;
}

function stackedBars(rows, { w = 560, rowH = 34, fmt }) {
  const pad = { l: 190, r: 70 };
  const max = Math.max(...rows.map((r) => r.parts.reduce((a, p) => a + p.v, 0))) || 1;
  const h = rows.length * rowH + 8;
  const X = (v) => (v / max) * (w - pad.l - pad.r);
  return `<svg class="chart" viewBox="0 0 ${w} ${h}">${rows.map((r, i) => {
    let x = pad.l;
    const y = i * rowH + 6;
    const segs = r.parts.map((p) => { const s = `<rect x="${x}" y="${y}" width="${Math.max(0.5, X(p.v))}" height="${rowH - 14}" rx="4" fill="${p.color}"/>`; x += X(p.v); return s; }).join("");
    const total = r.parts.reduce((a, p) => a + p.v, 0);
    return `<text x="${pad.l - 10}" y="${y + rowH / 2 - 3}" text-anchor="end" ${r.hl ? 'style="fill:var(--text); font-weight:600"' : ""}>${esc(r.label)}</text>${segs}<text class="val" x="${x + 8}" y="${y + rowH / 2 - 3}">${fmt(total)}</text>`;
  }).join("")}</svg>`;
}

function heat(v) {
  if (v == null) return "transparent";
  const a = 0.12 + 0.6 * v;
  return v >= 0.8 ? `rgba(111,211,155,${a})` : v >= 0.5 ? `rgba(246,160,77,${a})` : `rgba(240,138,138,${0.12 + 0.5 * (1 - v)})`;
}

// ------------------------------------------------------------------- sections

function howWeEvaluate() {
  const defs = [
    ["No-touch rate", "files imported with no person ÷ files", "Each touch is support time and a slower import.", "≥ 80%"],
    ["Field accuracy", "correct cells ÷ (truth flights × 17 fields), per field; the lowest field counts", "A wrong hour in one field is a wrong legal record.", "≥ 99% per field"],
    ["Perfect-file rate", "files with every cell right and no extra row ÷ files", "What a student sees: their logbook is right or it is not.", "report"],
    ["Silent errors", "files imported with no person that are not perfect", "The worst failure: nobody looks, and it is wrong.", "0"],
    ["Routing precision / recall", "of files sent to people, share that needed it / of files whose automatic output was wrong, share sent to people", "Recall protects pilots; precision protects support's time.", "recall 100%"],
    ["Human minutes per import", "1 min per answered question + 20 min per file cleaned by hand", "The main cost today.", "≤ 2 min"],
    ["Model cost per import", "real token counts × the price table (batch at half price)", "Must stay small next to people's time.", "≤ $0.25"],
    ["Time per import", "system time + model latency; person time not counted", "Students stop using the app when they wait.", "95% ≤ 10 min"],
  ];
  return `
    <div class="grid g4">
      <div class="card"><div class="kicker">Dataset</div><h3>40 synthetic logbooks</h3><p class="muted">25 dev files to build and compare designs. 15 test files locked until one final run. 6 sources, 13 traps.</p></div>
      <div class="card"><div class="kicker">Ground truth</div><h3>The clean flights</h3><p class="muted">The generator makes the right answer first, then writes the messy export. No duplicates, no typos in the truth.</p></div>
      <div class="card"><div class="kicker">Matching</div><h3>Row by row, cell by cell</h3><p class="muted">Output rows pair with truth rows on date, tail number and total time (±0.1 h). Missing and extra rows are counted.</p></div>
      <div class="card"><div class="kicker">People, simulated</div><h3>Answers from the truth</h3><p class="muted">Evals run with nobody present: a simulated support person answers queue questions (1 min each) or cleans a file (20 min).</p></div>
    </div>
    <div class="card table-wrap" style="margin-top:16px; padding:8px 12px;">
      <table><thead><tr><th>Metric</th><th>How it is computed</th><th>Why it matters</th><th class="num">Target</th></tr></thead>
      <tbody>${defs.map(([m, f, w, t]) => `<tr><td style="font-weight:600">${m}</td><td class="mono muted" style="font-size:12px">${esc(f)}</td><td class="muted">${esc(w)}</td><td class="num">${esc(t)}</td></tr>`).join("")}</tbody></table>
    </div>
    <div class="callout blue" style="margin-top:14px;"><b>Rule:</b> designs are compared on dev only. A fixed rule picks the best one (most targets met, then no-touch, accuracy, cost).
      It runs once on test, and the test run refuses to run twice. Every number in this tab comes from stored run files.</div>`;
}

function beforeAfter(ev) {
  const t = ev.runs.test_best.headline;
  const man = Object.fromEntries(ev.manual.metrics.map((m) => [m.key, m]));
  const n = ev.manual.imports_per_month;
  const queueH = ev.manual.ai_assumptions.find((a) => a.key === "queue_hours").value;
  const aiCostImport = t.model_cost_per_import + t.human_minutes_per_import * MIN_COST;
  const files = ev.runs.test_best.files;
  const fileErr = files.filter((f) => !f.perfect).length / files.length;
  const ai = {
    no_touch_rate: t.no_touch_rate,
    field_accuracy: t.accuracy,
    file_error_rate: fileErr,
    silent_error_rate: t.silent_errors / t.files,
    human_minutes_per_import: t.human_minutes_per_import,
    hours_per_month: (t.human_minutes_per_import * n) / 60,
    cost_per_import_usd: aiCostImport,
    cost_per_month_usd: aiCostImport * n,
    turnaround_hours: t.time_p50_s / 3600,
    students_lost_per_month: ev.manual.ai_assumptions.find((a) => a.key === "students_lost_ai").value,
  };
  const fmt = (key, v) => {
    const u = man[key]?.unit;
    if (u === "pct") return pct(v, key === "field_accuracy" ? 2 : 0);
    if (u === "usd") return v >= 100 ? usd0(v) : usd(v, 2);
    if (u === "h") return key === "turnaround_hours" ? (v >= 1 ? `${v.toFixed(0)} h` : `${(v * 60).toFixed(1)} min`) : `${v.toFixed(1)} h`;
    if (u === "min") return `${v.toFixed(2)} min`;
    return String(Math.round(v));
  };
  const change = (key, a, b) => {
    const m = man[key];
    const higherBetter = ["no_touch_rate", "field_accuracy"].includes(key);
    if (m.unit === "pct") {
      const d = (b - a) * 100;
      const good = higherBetter ? d > 0 : d < 0;
      return `<span class="delta ${Math.abs(d) < 0.05 ? "muted" : good ? "good" : "bad"}">${d > 0 ? "+" : ""}${d.toFixed(1)} pts</span>`;
    }
    if (a === 0) return `<span class="delta muted">–</span>`;
    const r = (b - a) / a;
    if (key === "turnaround_hours") return `<span class="delta good">${Math.round(a / b).toLocaleString()}× faster</span>`;
    return `<span class="delta ${r < 0 ? "good" : "bad"}">${r > 0 ? "+" : ""}${(r * 100).toFixed(0)}%</span>`;
  };
  const SHOWN = ["no_touch_rate", "field_accuracy", "silent_error_rate", "human_minutes_per_import", "cost_per_month_usd", "turnaround_hours", "students_lost_per_month"];
  const rows = [SHOWN.map((k) => man[k])].map((ms) => {
    return ms.map((m) => `<tr>
      <td><span class="faint" style="font-size:11px; text-transform:uppercase; letter-spacing:.06em; display:inline-block; width:74px">${esc(m.group)}</span>${esc(m.label)}${m.basis === "assumed" && m.note ? `<div class="faint" style="font-size:12px; margin-left:74px">${esc(m.note)}</div>` : ""}</td>
      <td class="num">${fmt(m.key, m.value)} <span class="tag basis ${m.basis === "assumed" ? "warn" : ""}">${esc(m.basis)}</span></td>
      <td class="num" style="color:var(--text)">${fmt(m.key, ai[m.key])}${m.key === "turnaround_hours" ? `<div class="faint" style="font-size:11.5px">median; files with questions ≤ ${queueH} h (assumed)</div>` : ""}${m.key === "students_lost_per_month" ? ' <span class="tag basis warn">assumed</span>' : ""}</td>
      <td class="num">${change(m.key, m.value, ai[m.key])}</td></tr>`).join("");
  }).join("");
  const saveH = man.hours_per_month.value - ai.hours_per_month;
  const saveUsd = man.cost_per_month_usd.value - ai.cost_per_month_usd;
  return `
    <div class="grid g4">
      <div class="card stat"><div class="v good">−${saveH.toFixed(0)} h</div><div class="l">support hours a month (${man.hours_per_month.value} → ${ai.hours_per_month.toFixed(0)})</div></div>
      <div class="card stat"><div class="v good">−${usd0(saveUsd)}</div><div class="l">a month (${usd0(man.cost_per_month_usd.value)} → ${usd0(ai.cost_per_month_usd)}, model cost included)</div></div>
      <div class="card stat"><div class="v good">${pct(t.accuracy, 1)}</div><div class="l">field accuracy, 0 silent errors (today: ${pct(man.field_accuracy.value, 1)} assumed)</div></div>
      <div class="card stat"><div class="v good">${(t.time_p50_s / 60).toFixed(1)} min</div><div class="l">median upload-to-import (today: 2–3 days)</div></div>
    </div>
    <div class="card table-wrap" style="margin-top:16px; padding:8px 12px;">
      <table><thead><tr><th>Metric</th><th class="num">Today · manual</th><th class="num">AI system · test set</th><th class="num">Change</th></tr></thead><tbody>${rows}</tbody></table>
    </div>
    <p class="muted" style="margin-top:10px; font-size:12.5px;">"Brief" numbers come from the client. "Assumed" numbers are illustrative until a 2-week audit of manual imports measures them. AI cost includes people's time at $36 an hour.</p>`;
}

function scorecard(ev) {
  const test = ev.runs.test_best;
  const lines = test.targets.map((t, i) => {
    let ratio, mark, fill;
    if (["no_touch_rate", "min_field_accuracy", "share_within_10_min"].includes(t.metric)) {
      ratio = t.result; mark = Number(t.threshold.split(" ")[1]);
    } else if (t.metric === "human_minutes_per_import") {
      ratio = Math.min(1, t.result / 4); mark = 2 / 4;
    } else { ratio = Math.min(1, t.result / 0.5); mark = 0.25 / 0.5; }
    fill = t.met ? "var(--green)" : "var(--red)";
    const val = t.metric.includes("cost") ? usd(t.result, 4) : t.metric === "human_minutes_per_import" ? `${t.result.toFixed(2)} min` : pct(t.result, 1);
    return `<div class="scoreline"><span class="mono accent">T${i + 1}</span><div><div style="font-weight:600; margin-bottom:8px;">${esc(t.target)}</div>
      <div class="bar"><div class="fill" style="width:${ratio * 100}%; background:${fill}"></div><div class="mark" style="left:${mark * 100}%" title="target"></div></div></div>
      <span class="num mono">${val}</span><span class="muted mono" style="font-size:12px">target ${esc(t.threshold.replace(">=", "≥").replace("<=", "≤"))}</span>
      <span>${t.met ? '<span class="tag ok">met</span>' : '<span class="tag no">missed</span>'}</span></div>`;
  }).join("");
  return `<div class="card">${lines}<p class="muted" style="margin-top:12px; font-size:12.5px;">The white mark is the target. Human minutes scale to 4 min and cost to $0.50 across the bar.</p></div>`;
}

function configs(ev) {
  const order = ["dev_baseline", "dev_haiku", "dev_haiku_agent", "dev_sonnet", "dev_sonnet_agent", "dev_sonnet_agent_batch", "test_best"].filter((k) => ev.runs[k]);
  const best = ev.best_config?.config;
  const rows = order.map((k) => {
    const m = ev.runs[k], h = m.headline;
    const met = m.targets.filter((t) => t.met).length;
    const chosen = k === `dev_${best}`;
    return `<tr class="${k === "test_best" ? "hl" : ""}"><td style="font-weight:600">${esc(RUN_LABEL[k])}${chosen ? ' <span class="tag warn">chosen</span>' : ""}</td>
      <td class="num">${pct(h.no_touch_rate, 0)}</td><td class="num">${h.human_minutes_per_import.toFixed(2)}</td>
      <td class="num">${usd(h.model_cost_per_import, 3)}</td>
      <td class="num" style="color:var(--text)">${usd(h.model_cost_per_import + h.human_minutes_per_import * MIN_COST, 2)}</td>
      <td class="num">${met} / 5</td></tr>`;
  }).join("");
  const bars = order.filter((k) => k !== "dev_sonnet_agent").map((k) => {
    const h = ev.runs[k].headline;
    return { label: RUN_LABEL[k], hl: k === "test_best", parts: [{ v: h.human_minutes_per_import * MIN_COST, color: "#8a74d6" }, { v: h.model_cost_per_import, color: "#5aa9f6" }] };
  });
  bars.unshift({ label: "Today · manual", parts: [{ v: 12, color: "#5b6678" }] });
  return `
    <div class="grid" style="grid-template-columns: minmax(0,1.15fr) minmax(0,1fr); align-items:start;">
      <div class="card table-wrap" style="padding:8px 12px;">
        <table><thead><tr><th>Run (same 25 dev files)</th><th class="num">No person</th><th class="num">Human min</th><th class="num">Model $</th><th class="num">All-in $</th><th class="num">Targets</th></tr></thead>
        <tbody>${rows}</tbody></table>
        <p class="muted" style="font-size:12.5px; margin:10px 2px 4px;">Final accuracy is 100% with no silent error in every run: people fixed whatever the system could not. The runs differ in how much people had to do.</p>
      </div>
      <div class="card"><h3>All-in cost per import</h3><p class="muted" style="font-size:12.5px; margin-bottom:8px;">People's time at $36 an hour, plus model tokens (the thin blue part).</p>
        ${stackedBars(bars, { fmt: (v) => `$${v.toFixed(2)}` })}
        <div class="legend"><span><i style="background:#8a74d6"></i>people's time</span><span><i style="background:#5aa9f6"></i>model tokens</span><span><i style="background:#5b6678"></i>today</span></div></div>
    </div>
    <div class="callout" style="margin-top:14px;"><b>Takeaway.</b> Model tokens are not the cost that matters: people's minutes are. Sonnet costs 10× more than Haiku in tokens but is the cheapest all-in, because it is sure of itself more often.
      Rules alone are free but send every file they cannot read to a person for 20 minutes.</div>`;
}

function costScatter(ev) {
  const order = ["dev_baseline", "dev_haiku", "dev_sonnet", "dev_sonnet_agent_batch", "test_best"].filter((k) => ev.runs[k]);
  const colors = { dev_baseline: "#9aa6b8", dev_haiku: "#b59bf6", dev_sonnet: "#5aa9f6", dev_sonnet_agent_batch: "#f6a04d", test_best: "#6fd39b" };
  const place = { dev_baseline: ["start", 0], dev_haiku: ["start", 0], dev_sonnet: ["middle", -16], dev_sonnet_agent_batch: ["middle", 22], test_best: ["start", 0] };
  const names = { dev_haiku: "Haiku (± agent)", dev_sonnet: "Sonnet (± agent)", dev_sonnet_agent_batch: "Sonnet + agent · Batch", dev_baseline: "Rules only", test_best: "Final · test set" };
  const pts = order.map((k) => ({ x: ev.runs[k].headline.model_cost_per_import, y: ev.runs[k].headline.human_minutes_per_import,
    label: names[k], color: colors[k], anchor: place[k][0], dy: place[k][1] }));
  return `<p class="muted" style="font-size:12.5px; margin-bottom:8px;">Down and left is better.</p>${scatter(pts, { xLabel: "model cost per import ($)", yLabel: "human minutes per import", xFmt: (v) => `$${v.toFixed(3)}`, yFmt: (v) => v.toFixed(1) })}`;
}

function whyMissed(ev) {
  const t = ev.runs.test_best;
  const c = t.confusion;
  const traps = Object.keys(TRAPS).filter((k) => t.per_trap[k] && t.per_trap[k].no_touch_rate < 1)
    .sort((a, b) => t.per_trap[a].no_touch_rate - t.per_trap[b].no_touch_rate);
  return `<div class="grid" style="grid-template-columns: minmax(0,1fr) minmax(0,1fr); align-items:start;">
    <div class="card"><h3>Which files needed people (test set)</h3><p class="muted" style="font-size:12.5px; margin-bottom:10px;">Traps where some files went to a person; the others were all imported with no one. A file has 2–3 traps, so a trap can show here because of another one (the blank-rows files also had no header row).</p>
      <table class="heat"><thead><tr><th>Trap</th><th class="num">No person</th><th class="num">Minutes per file</th></tr></thead><tbody>
      ${traps.map((k) => `<tr><td>${trapTag(k)}</td><td class="cell" style="background:${heat(t.per_trap[k].no_touch_rate)}">${pct(t.per_trap[k].no_touch_rate, 0)}</td><td class="num">${t.per_trap[k].human_minutes_per_import.toFixed(1)}</td></tr>`).join("")}
      </tbody></table></div>
    <div class="card"><h3>Did the right files go to people?</h3>
      <table style="margin-top:10px;"><thead><tr><th></th><th class="num">Automatic output wrong</th><th class="num">Automatic output right</th></tr></thead>
      <tbody><tr><td style="font-weight:600">Sent to a person</td><td class="num cell" style="background:rgba(111,211,155,.25)">${c.sent_needed}</td><td class="num cell" style="background:rgba(246,160,77,.2)">${c.sent_not_needed}</td></tr>
      <tr><td style="font-weight:600">Imported, no person</td><td class="num cell" style="background:${c.auto_wrong ? "rgba(240,138,138,.4)" : "rgba(111,211,155,.12)"}">${c.auto_wrong}</td><td class="num cell" style="background:rgba(111,211,155,.25)">${c.auto_right}</td></tr></tbody></table>
      <p style="margin-top:14px;">The one wrong automatic output (PIC and dual swapped, no header) went to a person: <b class="good">0 wrong imports</b>.
        But ${c.sent_not_needed} of the ${c.sent_needed + c.sent_not_needed} files sent to people were already right. <span class="muted">That over-caution is the whole gap to the targets.</span></p></div>
  </div>
  <div class="callout blue" style="margin-top:14px;"><b>Fix next.</b> No-header files: reuse the column order of an approved layout from the same app. "1.30" hours: ask one question for all hour fields, not one each. Then re-tune the 0.9 bar on dev.</div>`;
}

function calibration(ev) {
  const t = ev.runs.test_best;
  const cal = t.calibration.filter((p) => p.min_confidence != null);
  const w = 560, h = 150, pad = 40;
  const X = (v) => pad + v * (w - 2 * pad);
  const dots = cal.map((p) => `<circle cx="${X(p.min_confidence)}" cy="${p.auto_ok ? 50 : 105}" r="7" fill="${p.status === "auto" ? "#6fd39b" : "#b59bf6"}" stroke="#0b0e13" stroke-width="2"><title>${esc(p.file)} · confidence ${p.min_confidence} · ${p.status} · ${p.questions} questions</title></circle>`).join("");
  const order = ["dev_baseline", "dev_haiku", "dev_sonnet", "dev_sonnet_agent_batch", "test_best"].filter((k) => ev.runs[k]);
  return `<div class="grid" style="grid-template-columns: minmax(0,1.4fr) minmax(0,1fr); align-items:start;">
    <div><p class="muted" style="font-size:12.5px;">Each dot is a test file at its lowest field confidence. Files left of the 0.9 line went to people.</p>
      <svg class="chart" viewBox="0 0 ${w} ${h}">
        <line class="gridline" x1="${pad}" x2="${w - pad}" y1="50" y2="50"/><line class="gridline" x1="${pad}" x2="${w - pad}" y1="105" y2="105"/>
        <line x1="${X(0.9)}" x2="${X(0.9)}" y1="20" y2="125" stroke="#f6a04d" stroke-dasharray="4 3"/><text x="${X(0.9) + 6}" y="22" style="fill:#f6a04d">0.9 bar</text>
        <text x="${pad}" y="40">automatic output right</text><text x="${pad}" y="95">automatic output wrong</text>
        ${[0, 0.25, 0.5, 0.75, 1].map((v) => `<text x="${X(v)}" y="${h - 6}" text-anchor="middle">${v}</text>`).join("")}
        ${dots}
      </svg>
      <div class="legend"><span><i style="background:#6fd39b"></i>imported, no person</span><span><i style="background:#b59bf6"></i>sent to people</span></div></div>
    <table><thead><tr><th>Run</th><th class="num">Precision</th><th class="num">Recall</th></tr></thead><tbody>
      ${order.map((k) => `<tr><td>${esc(RUN_LABEL[k])}</td><td class="num">${ev.runs[k].headline.routing_precision == null ? "n/a" : pct(ev.runs[k].headline.routing_precision, 0)}</td><td class="num">${ev.runs[k].headline.routing_recall == null ? "n/a" : pct(ev.runs[k].headline.routing_recall, 0)}</td></tr>`).join("")}</tbody></table>
  </div>`;
}

function bySource(ev) {
  const cols = ["dev_baseline", "dev_haiku", "dev_sonnet", "test_best"].filter((k) => ev.runs[k]);
  const table = (key, names, tagFn) => `<table class="heat"><thead><tr><th></th>${cols.map((c) => `<th class="num">${esc(RUN_LABEL[c].replace(/^\S+ · /, ""))}</th>`).join("")}</tr></thead><tbody>
    ${Object.keys(names).map((k) => `<tr><td>${tagFn(k)}</td>${cols.map((c) => {
      const g = ev.runs[c][key][k];
      return `<td class="cell" style="background:${heat(g?.no_touch_rate)}">${g ? pct(g.no_touch_rate, 0) : "–"}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table>`;
  return `<div class="grid g2" style="align-items:start;"><div class="table-wrap">${table("per_trap", TRAPS, trapTag)}</div><div class="table-wrap">${table("per_source", SOURCES, (k) => esc(SOURCES[k].name))}</div></div>`;
}

function devTest(ev) {
  const best = ev.best_config?.config;
  const d = ev.runs[`dev_${best}`]?.headline, t = ev.runs.test_best.headline;
  if (!d) return "";
  const rows = [
    ["No-touch rate", pct(d.no_touch_rate, 0), pct(t.no_touch_rate, 0), t.no_touch_rate < d.no_touch_rate],
    ["Lowest field accuracy", pct(d.min_field_accuracy, 1), pct(t.min_field_accuracy, 1), false],
    ["Human minutes per import", d.human_minutes_per_import.toFixed(2), t.human_minutes_per_import.toFixed(2), t.human_minutes_per_import > d.human_minutes_per_import],
    ["Model cost per import", usd(d.model_cost_per_import, 4), usd(t.model_cost_per_import, 4), false],
    ["Time p95", `${d.time_p95_s.toFixed(0)} s`, `${t.time_p95_s.toFixed(0)} s`, false],
    ["Routing precision", pct(d.routing_precision, 0), pct(t.routing_precision, 0), false],
  ];
  const nh = (run) => run.files.filter((f) => f.traps.includes("no_header")).length;
  return `<div class="card table-wrap" style="padding:8px 12px;"><table><thead><tr><th>Metric</th><th class="num">Dev (25 files)</th><th class="num">Test (15 files, once)</th><th></th></tr></thead>
    <tbody>${rows.map(([l, a, b, worse]) => `<tr><td>${l}</td><td class="num">${a}</td><td class="num" style="color:var(--text)">${b}</td><td>${worse ? '<span class="tag no">worse on test</span>' : ""}</td></tr>`).join("")}</tbody></table></div>
    <p class="muted" style="margin-top:10px;">Why the gap: no-header files are ${nh(ev.runs[`dev_${best}`])} of 25 on dev and ${nh(ev.runs.test_best)} of 15 on test, and each one goes to a person.
      With 15 files, one file moves the no-touch rate by 6.7 points. Quality held: no wrong cell on either set.</p>`;
}

function agentReplay(ev) {
  const r = ev.agent_replay;
  if (!r) return "";
  return `<div class="card"><p class="muted" style="margin-bottom:10px;">With Sonnet no file failed twice, so the harness only ran in the extra Haiku + agent run. Its replay eval runs every loop again from the cache ($0) and scores the agent's own mapping before any person.</p>
    <table><thead><tr><th>File</th><th>Agent status</th><th class="num">Agent alone: accuracy</th><th>Replay matches the trace</th><th>Final outcome</th></tr></thead>
    <tbody>${r.files.map((f) => `<tr><td class="mono">${esc(f.file)}</td><td>${f.agent_status.map(esc).join(", ")}</td><td class="num">${pct(f.accuracy, 1)}</td><td>${f.replay_matches_trace ? '<span class="tag ok">yes</span>' : '<span class="tag no">no</span>'}</td><td>${esc(f.final_status)}</td></tr>`).join("")}</tbody></table>
    <p class="muted" style="margin-top:10px; font-size:12.5px;">Both mappings passed validation and were still wrong (swapped hour columns). Their confidence stayed under 0.9, so both went to people and ended 100% right. Lesson: an agent that passes the rules is not proof.</p></div>`;
}

function failures(ev) {
  const f = ev.failures;
  if (!f) return "";
  const fields = Object.entries(f.wrong_fields_in_auto_output).slice(0, 10);
  const asked = f.fields_asked;
  const max = Math.max(...Object.values(asked));
  return `<div class="grid g2" style="align-items:start;">
    <div class="card"><h3>Fields wrong in the automatic output (all runs)</h3><p class="muted" style="font-size:12.5px; margin-bottom:10px;">Files where the field was wrong before people. Almost all are hour columns on no-header files.</p>
      <table><thead><tr><th>Field</th><th class="num">Files wrong</th><th class="num">Questions asked</th><th></th></tr></thead><tbody>
      ${fields.map(([k, v]) => `<tr><td class="mono">${esc(k)}</td><td class="num">${v}</td><td class="num">${asked[k] || 0}</td><td style="width:40%"><div class="bar"><div class="fill" style="width:${((asked[k] || 0) / max) * 100}%; background:var(--violet)"></div></div></td></tr>`).join("")}</tbody></table></div>
    <div class="card"><h3>What to fix next, by human minutes saved</h3>
      <table><thead><tr><th>Cause</th><th>Fix</th></tr></thead><tbody>
        <tr><td>No header: column order is a guess (4–10 questions a file)</td><td class="muted">Use the column order of an approved layout from the same app; ask 1 confirm question</td></tr>
        <tr><td>"1.30" hours: one decision asked once per hour field</td><td class="muted">Group questions that share a cause; let the plain-code h.mm check raise confidence</td></tr>
        <tr><td>Swapped look-alike columns pass every rule</td><td class="muted">Plausibility checks: dual comes before PIC in a training logbook, cross-country means from ≠ to, approaches go with instrument time</td></tr>
        <tr><td>The model did not know "C-172" and lower-case tails are normalized</td><td class="muted">Say it in the mapper prompt</td></tr>
      </tbody></table></div></div>`;
}

function verdict(ev) {
  const t = ev.runs.test_best.headline;
  return `<div class="card verdict" style="border-radius:14px; border:1px solid var(--border); border-left:3px solid var(--accent); padding:20px; margin-bottom:16px;">
    <p style="font-size:17px; font-weight:600; color:var(--text)">On 15 files it never saw, the system imported every flight correctly and cut support time by 86%. It still asks people too often.</p>
    <p class="muted" style="margin-top:8px;">${pct(t.no_touch_rate, 0)} of logbooks needed no person. ${pct(t.accuracy, 1)} of cells were right, with 0 silent errors.
      3 of 5 targets met; the 2 misses (no-touch, human minutes) both come from extra questions, not from errors.</p>
  </div>${scorecard(ev)}`;
}

function afterLaunchShort() {
  const rows = [
    ["Field accuracy · silent errors", "Weekly audit: a person re-checks 20 random imports", "Any wrong hour"],
    ["No-touch rate · questions per file", "Import status and queue answers, by source", "No-touch drops 10 points"],
    ["New layouts", "Unknown fingerprints; saved mappings that fail", "A spike: an app changed its export"],
    ["Cost and time", "Tokens per import; p95 time", "Above $0.25 or 10 min"],
    ["Business outcome", "Upload-to-import time; 30-day retention", "Retention flat after 8 weeks"],
  ];
  return `<div class="grid g4" style="margin-bottom:16px;">
      <div class="card tight"><h3>1 · Measure today</h3><p class="muted">Time and audit 50 manual imports: replace the assumed numbers.</p></div>
      <div class="card tight"><h3>2 · Shadow mode</h3><p class="muted">Run on every import for 2 weeks while support still cleans by hand. Compare field by field.</p></div>
      <div class="card tight"><h3>3 · Go live by source</h3><p class="muted">Switch an app on once its shadow agreement is ≥ 99%.</p></div>
      <div class="card tight"><h3>4 · Keep the eval alive</h3><p class="muted">Audited files join the eval set. Re-run it before any prompt, model or step change.</p></div>
    </div>
    <div class="card table-wrap" style="padding:8px 12px;"><table><thead><tr><th>Watch</th><th>How</th><th>Alert when</th></tr></thead>
      <tbody>${rows.map(([a, b, c]) => `<tr><td style="font-weight:600">${a}</td><td class="muted">${b}</td><td class="muted">${c}</td></tr>`).join("")}</tbody></table></div>`;
}

// ------------------------------------------------------------------- the tab

const STEPS = [
  ["answer", "The answer", "Held-out test set: 15 files, one run.", verdict],
  ["before-after", "Against today's manual process", "Same 400 imports a month, before and after.", beforeAfter],
  ["configs", "How the design was chosen", "Every design on the same 25 dev files, picked by a fixed rule before the test run.", configs],
  ["why", "Why two targets were missed", "", whyMissed],
  ["after", "How to keep measuring after launch", "Same metrics, same code, from production.", afterLaunchShort],
];

const DETAILS = [
  ["How the evaluation works", "Dataset, ground truth, row matching, simulated people, metric formulas.", howWeEvaluate],
  ["Dev against test", "Does the chosen design hold up on files it never saw?", devTest],
  ["Is the confidence honest?", "Confidence of each test file, and routing precision and recall per run.", calibration],
  ["No-touch rate by trap and source", "Every run, every trap, every source.", bySource],
  ["People time against model cost", "Each design as a point.", costScatter],
  ["The agent harness, replayed", "The 2 files that reached it, re-run from the cache.", agentReplay],
  ["Failure analysis", "Fields wrong before people, and what to fix.", failures],
];

export async function renderEvals(view) {
  const ev = await getEvals();
  view.innerHTML = `
    <p class="lede" style="margin-bottom:6px;">Read top to bottom: the answer, the comparison with today, how the design was chosen, why it fell short, and how to keep measuring it.</p>
    <nav class="steps-nav">${STEPS.map(([id, title], i) => `<a href="#" data-jump="${id}"><span>${i + 1}</span>${esc(title)}</a>`).join("")}<a href="#" data-jump="details"><span>+</span>Details</a></nav>
    ${STEPS.map(([id, title, sub, fn], i) => `<div class="section" id="sec-${id}" style="margin-top:26px;"><div class="section-head"><h2><span class="step-n">${i + 1}</span>${esc(title)}</h2>${sub ? `<p>${esc(sub)}</p>` : ""}</div>${fn(ev)}</div>`).join("")}
    <div class="section" id="sec-details" style="margin-top:34px;"><div class="section-head"><h2>Details</h2><p>For readers who want the method and the evidence behind each number.</p></div>
      ${DETAILS.map(([title, sub, fn]) => `<details class="more card"><summary><span>${esc(title)}</span><span class="muted">${esc(sub)}</span></summary><div class="more-body">${fn(ev)}</div></details>`).join("")}
    </div>`;
  view.querySelectorAll("[data-jump]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    view.querySelector(`#sec-${a.dataset.jump}`).scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}
