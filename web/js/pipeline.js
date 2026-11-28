// Tab 3: the pipeline, live. Pick files and a configuration, run them, and watch each file move through the system.
import { api, esc, pct, usd, secs, CONFIG_LABEL, trapTag, srcTag, statusTag, STATIC } from "./util.js";
import { state, refreshOverview } from "./app.js";

// ------------------------------------------------------------------- the diagram

const W = 130, H = 58;
const NODES = {
  raw: { x: 16, y: 180, w: 108, label: "Raw file", sub: "student upload" },
  read: { x: 156, y: 180, label: "Read & profile", sub: "plain code" },
  known: { diamond: true, cx: 356, cy: 209, label: "Known layout?", sub: "fingerprint" },
  saved: { x: 452, y: 58, w: 140, label: "Saved mapping", sub: "no model call" },
  rules: { x: 452, y: 146, w: 140, label: "Rules mapper", sub: "synonym table · $0" },
  claude: { x: 452, y: 238, w: 140, label: "Claude mapper", sub: "structured output", cls: "ai" },
  validate: { x: 652, y: 180, label: "Validate", sub: "every row · quarantine" },
  retry: { x: 652, y: 330, label: "Retry once", sub: "errors back to Claude", cls: "ai" },
  agent: { x: 822, y: 330, w: 150, label: "Agent harness", sub: "strict tools · ≤ 8 steps", cls: "ai" },
  gate: { diamond: true, cx: 897, cy: 209, label: "Sure & valid?", sub: "every field ≥ 0.9" },
  import: { x: 1036, y: 96, label: "Import", sub: "into SkyLog", cls: "end" },
  queue: { x: 1036, y: 238, label: "Human queue", sub: "1 min per question", cls: "people" },
  manual: { x: 1036, y: 352, label: "Cleaned by hand", sub: "20 min", cls: "people" },
};
for (const n of Object.values(NODES)) {
  if (n.diamond) { n.w = 116; n.x = n.cx - 58; n.y = n.cy - 40; n.h = 80; } else { n.w = n.w || W; n.h = H; n.cx = n.x + n.w / 2; n.cy = n.y + H / 2; }
}
const EDGES = [
  ["raw", "read", "M124,209 H156"],
  ["read", "known", "M286,209 H298"],
  ["known", "saved", "M356,169 V87 H452", "seen before", 362, 120],
  ["known", "rules", "M414,209 H432 V175 H452", "new", 400, 196],
  ["known", "claude", "M414,209 H432 V267 H452", "", 0, 0],
  ["saved", "validate", "M592,87 H622 V200 H652"],
  ["rules", "validate", "M592,175 H622 V209 H652", "", 0, 0],
  ["claude", "validate", "M592,267 H622 V209 H652", "", 0, 0],
  ["validate", "gate", "M782,209 H839", "pass", 795, 202],
  ["validate", "retry", "M717,238 V330", "fail", 724, 300],
  ["retry", "claude", "M652,359 H522 V296", "", 0, 0],
  ["retry", "agent", "M782,359 H822", "fails", 788, 352],
  ["agent", "gate", "M897,330 V249", "", 0, 0],
  ["gate", "import", "M955,209 H996 V125 H1036", "yes", 960, 202],
  ["gate", "queue", "M955,209 H996 V267 H1036", "no", 980, 232],
  ["queue", "import", "M1101,238 V154", "answered", 1108, 200],
  ["queue", "manual", "M1101,296 V352", "still fails", 1108, 330],
];

const EXPLAIN = {
  raw: ["The upload", "A logbook exported from another app or typed into a spreadsheet. The student says which app it came from.", ["Any encoding, delimiter or Excel file", "Names in remarks, tail numbers: personal data"]],
  read: ["Read and profile (plain code)", "Detects encoding, delimiter and header rows. Splits the file into segments: separate tables, a repeated header, or a column whose format changes (checked in windows of 50 rows). Then profiles every column.", ["Type, value shapes like dd/dd/dddd, blanks, min/max, 5 examples", "No model call"]],
  known: ["Known layout?", "A fingerprint hashes the source, the column count, the header names (or column types when there is no header) and the date format.", ["Seen and approved before → reuse that mapping", "New → map it"]],
  saved: ["Saved mapping", "An approved mapping for this exact layout. It runs with no model call and no question.", ["Approved automatically, or by a person's answers", "If it fails validation, the file is mapped again"]],
  rules: ["Rules mapper (plain code)", "A synonym table matches header names (\"TotalTime\", \"Total Duration of Flight\" → total_time) and guesses formats from the profiles. Free and instant.", ["Used by the rules-only configuration", "No confidence: it imports whenever the file is valid", "Cannot read a file with no header, or a route buried in the remarks"]],
  claude: ["Claude mapper", "Claude gets the target schema, the column profiles and a masked 30-row sample, and returns a mapping as structured output: JSON that must match a schema, with step names from a fixed menu.", ["One entry per field: column, steps, confidence 0–1, reason", "Questions for a person on fields under 0.9", "The model never writes code and never sees the full file"]],
  validate: ["Validate every row", "Plain code applies the mapping to every row, then checks field rules (dates, ICAO codes, 0.1–15 h), cross-field rules (PIC + dual ≤ total) and row accounting (rows in = out + dropped).", ["Bad rows go to quarantine with a reason", "A file fails if more than 2% of rows break a rule", "Column checks catch 'h.mm read as decimal' and repeated flights"]],
  retry: ["Retry once", "The validation errors go back to the mapper, with its previous mapping, for one more try.", ["Same price as the first call", "Fixes most mistakes, like a missing dedupe step"]],
  agent: ["Agent harness", "Only for files that fail twice. Claude gets strict tools: profile_column, show_rows, try_mapping (a dry run on 200 rows), ask_human and submit_mapping.", ["Limits: 8 steps, $0.10, 120 s per file", "Every step is traced; a replay re-runs it from the cache for $0", "At a limit, the file goes to the queue with its best mapping"]],
  gate: ["Sure and valid?", "Import with no person only when the file passed validation AND every field is at least 0.9 confident.", ["Validation alone is not enough: swapped look-alike columns pass every rule", "The rules-only mapper has no confidence: it imports whenever the file is valid"]],
  import: ["Import", "The clean flights go into SkyLog. The mapping is saved for this layout, so the next file like it needs no model call.", []],
  queue: ["Human queue", "One question per unsure field, with evidence and candidate answers. Here a simulated support person answers from the ground truth (1 minute each). Each answer is saved to the layout's mapping.", ["If the file then passes, it is imported", "If not, it is cleaned by hand"]],
  manual: ["Cleaned by hand", "The file goes whole to a person: about 20 minutes, like today. It scores as 100% accurate but not as no-touch.", []],
};

function nodeSvg(id, n) {
  const cls = `node ${n.cls || ""}`;
  const shape = n.diamond
    ? `<polygon points="${n.cx},${n.cy - 40} ${n.cx + 58},${n.cy} ${n.cx},${n.cy + 40} ${n.cx - 58},${n.cy}"/>`
    : `<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${H}" rx="10"/>`;
  const ty = n.diamond ? n.cy - 2 : n.y + 24;
  return `<g class="${cls}" id="node-${id}" data-node="${id}">${shape}
    <text x="${n.cx}" y="${ty}" text-anchor="middle">${esc(n.label)}</text>
    <text class="sub" x="${n.cx}" y="${ty + 15}" text-anchor="middle">${esc(n.sub)}</text>
    <text class="count" id="count-${id}" x="${n.diamond ? n.cx : n.x + n.w - 8}" y="${n.diamond ? n.cy - 48 : n.y - 6}" text-anchor="${n.diamond ? "middle" : "end"}"></text>
    <text class="cost" id="cost-${id}" x="${n.diamond ? n.cx : n.x + 6}" y="${n.diamond ? n.cy + 56 : n.y + H + 14}" text-anchor="${n.diamond ? "middle" : "start"}"></text>
  </g>`;
}

function diagramSvg() {
  return `<svg class="diagram" viewBox="0 0 1180 420" role="img" aria-label="The import pipeline">
    <defs><marker id="arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#2a3445"/></marker>
    <marker id="arr-hot" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#f6a04d"/></marker></defs>
    <text class="lane-label" x="452" y="30">reuse</text>
    <text class="lane-label" x="652" y="416">fix-up path · only when validation fails</text>
    <text class="lane-label" x="1036" y="74">outcome</text>
    ${EDGES.map(([a, b, d, label, lx, ly]) => `<path class="edge" id="edge-${a}-${b}" d="${d}" marker-end="url(#arr)"/>${label ? `<text class="edge-label" x="${lx}" y="${ly}">${esc(label)}</text>` : ""}`).join("")}
    ${Object.entries(NODES).map(([id, n]) => nodeSvg(id, n)).join("")}
    <g id="tokens"></g>
  </svg>`;
}

// ------------------------------------------------------------------- run state

const ui = {
  split: "dev", config: null, mode: "one", file: null, n: 5, speed: "normal", live: false,
  running: false, cache: {}, nodeSel: "claude",
};
let R = null; // the current run's live data

function freshRun() {
  return { visits: {}, costs: {}, token: null, at: null, rows: {}, order: [], totals: null, file: null,
    spentNow: 0, events: [], queue: [], busy: false, done: false };
}

const SPEED = { slow: 850, normal: 380, fast: 70 };

function fileShort(f) { return f.replace(/\.(csv|txt|xlsx)$/, ""); }

function moveToken(view, node, err = false) {
  const n = NODES[node];
  if (!n) return;
  const g = view.querySelector("#tokens");
  if (!R.token) {
    g.innerHTML = `<g class="token" id="tok"><circle r="7" cx="0" cy="0"/><text x="0" y="22" text-anchor="middle"></text></g>`;
    R.token = g.querySelector("#tok");
  }
  R.token.querySelector("text").textContent = fileShort(R.file || "");
  R.token.classList.toggle("err", err);
  R.token.setAttribute("transform", `translate(${n.cx},${n.diamond ? n.cy + 40 : n.y + n.h})`);
  if (R.at && R.at !== node) {
    const e = view.querySelector(`#edge-${R.at}-${node}`);
    if (e) { e.classList.add("hot"); e.setAttribute("marker-end", "url(#arr-hot)"); setTimeout(() => { e.classList.remove("hot"); e.setAttribute("marker-end", "url(#arr)"); }, 900); }
  }
  view.querySelectorAll(".node.active").forEach((x) => x.classList.remove("active"));
  view.querySelector(`#node-${node}`)?.classList.add("active");
  R.at = node;
  (R.visits[node] ||= new Set()).add(R.file);
  const c = view.querySelector(`#count-${node}`);
  if (c) c.textContent = `${R.visits[node].size} file${R.visits[node].size > 1 ? "s" : ""}`;
}

function addCost(view, node, cost) {
  R.costs[node] = (R.costs[node] || 0) + (cost || 0);
  const c = view.querySelector(`#cost-${node}`);
  if (c && R.costs[node] > 0) c.textContent = usd(R.costs[node], 4);
}

function log(view, where, cls, html, cost) {
  const box = view.querySelector("#log");
  const div = document.createElement("div");
  div.className = "ev";
  div.innerHTML = `<span class="where ${cls}">${esc(where)}</span><span>${html}</span><span class="c">${cost ?? ""}</span>`;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function logFile(view, text) {
  const box = view.querySelector("#log");
  const div = document.createElement("div");
  div.className = "file-sep";
  div.innerHTML = text;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

const callCost = (e) => `${usd(e.cost, 4)}${e.cached ? " · cache" : " · live"}`;

function handle(view, e) {
  switch (e.kind) {
    case "run_start": {
      const sub = view.querySelector("#node-claude .sub");
      if (sub) sub.textContent = e.config.model ? `${e.config.model.replace("claude-", "").replace(/-(\d)-(\d)$/, " $1.$2")}${e.config.batch ? " · batch" : ""}` : "not used by this config";
      const rsub = view.querySelector("#node-rules .sub");
      if (rsub) rsub.textContent = e.config.mapper === "baseline" ? "synonym table · $0" : "not used by this config";
      log(view, "run", "", `${esc(CONFIG_LABEL[e.config.name])} on ${e.files.length} ${e.split} file${e.files.length > 1 ? "s" : ""}${e.live ? " · <b class='accent'>live calls allowed</b>" : " · replay from cache"}`);
      return 0;
    }
    case "file_start":
      R.file = e.file;
      R.order.push(e.file);
      R.rows[e.file] = { file: e.file, source: e.source, traps: e.traps, flights: e.flights, route: [], calls: 0, status: "running" };
      logFile(view, `${esc(e.file)} <span class="muted" style="font-weight:400">· ${e.flights} flights</span> ${srcTag(e.source)} ${e.traps.map(trapTag).join(" ")}`);
      moveToken(view, "raw");
      renderResults(view);
      return 1;
    case "read":
      moveToken(view, "read");
      log(view, "read", "", `${e.segments.filter((s) => s.role === "flights").length} flight segment(s) · ${esc(e.encoding)}${e.delimiter ? ` · '${e.delimiter === "\t" ? "tab" : esc(e.delimiter)}'` : ""}${e.segments.length > 1 ? ` · ${e.segments.map((s) => esc(s.why)).join("; ")}` : ""}${e.segments.some((s) => !s.has_header) ? " · <span class='accent'>no header row</span>" : ""}`);
      return 1;
    case "fingerprint":
      moveToken(view, "known");
      log(view, "layout", "", e.known ? `segment ${e.segment}: layout seen before (${esc(e.fingerprint)})` : `segment ${e.segment}: new layout`);
      return 1;
    case "saved":
      moveToken(view, "saved");
      R.rows[e.file].route.push("saved");
      log(view, "saved", "end", `reused the mapping approved by ${esc(e.approved_by)} · no model call`, "$0");
      return 1;
    case "mapper": {
      moveToken(view, e.via === "rules" ? "rules" : "claude");
      const row = R.rows[e.file];
      if (e.via === "rules") {
        row.route.push("rules");
        log(view, "rules", "", `synonym table matched ${e.matched} of ${e.fields} fields`, "$0");
      } else {
        row.route.push(e.retry ? "claude retry" : "claude");
        row.calls += 1;
        addCost(view, "claude", e.cost);
        const low = e.low_fields?.length ? ` · unsure: ${e.low_fields.slice(0, 6).map(esc).join(", ")}${e.low_fields.length > 6 ? "…" : ""}` : " · every field ≥ 0.9";
        log(view, e.retry ? "retry" : "claude", "ai", `${esc(e.model)}${e.batch ? " (batch)" : ""} · ${e.tokens_in.toLocaleString()} in / ${e.tokens_out.toLocaleString()} out · ${secs(e.latency)} · min confidence ${e.min_confidence == null ? "n/a" : e.min_confidence.toFixed(2)}${low}`, callCost(e));
      }
      return 1;
    }
    case "validate":
      moveToken(view, "validate", !e.passed);
      log(view, "validate", e.passed ? "end" : "err", e.error ? esc(e.error) :
        `${e.passed ? "pass" : "<b class='bad'>fail</b>"} (${esc(e.stage)}) · ${e.rows_in} rows in → ${e.rows_out} out, ${e.dropped} dropped${Object.keys(e.drop_reasons || {}).length ? ` (${Object.entries(e.drop_reasons).map(([k, v]) => `${v} ${esc(k)}`).join(", ")})` : ""}, ${e.quarantined} quarantined${e.issues?.length ? ` · ${e.issues.slice(0, 2).map(esc).join("; ")}` : ""}`);
      return 1;
    case "retry":
      moveToken(view, "retry");
      log(view, "retry", "ai", "sending the validation errors back to Claude");
      return 1;
    case "agent_step":
      moveToken(view, "agent");
      R.rows[e.file].calls += 1;
      if (!R.rows[e.file].route.includes("agent")) R.rows[e.file].route.push("agent");
      addCost(view, "agent", e.cost);
      log(view, `agent ${e.step}`, "ai", e.tools.length ? `calls ${e.tools.map((t) => `<span class="mono">${esc(t)}</span>`).join(", ")}` : "thinks, no tool call", callCost(e));
      return 1;
    case "agent_end":
      log(view, "agent", "ai", `${esc(e.status)} after ${e.steps} steps${e.limit ? ` (limit: ${esc(e.limit)})` : ""}${e.questions ? ` · asked a person ${e.questions}×` : ""}`, usd(e.cost, 4));
      return 1;
    case "route":
      moveToken(view, "gate");
      log(view, "gate", "", `${e.valid ? "valid" : "not valid"} · lowest confidence ${e.min_confidence == null ? "none (rules)" : e.min_confidence.toFixed(2)} → ${e.decision === "import" ? "<b class='good'>import</b>" : "<b class='accent'>ask people</b>"}`);
      return 1;
    case "queue":
      moveToken(view, "queue");
      R.rows[e.file].route.push("queue");
      log(view, "queue", "people", `${e.questions.length} question(s): ${e.questions.slice(0, 5).map((q) => `<span class="mono">${esc(q.field)}</span>`).join(", ")}${e.questions.length > 5 ? "…" : ""}<br><span class="muted">e.g. “${esc(e.questions[0]?.question)}” · ${esc(e.questions[0]?.why)}</span>`);
      return 1;
    case "answer":
      log(view, "answer", "people", `<span class="mono">${esc(e.field)}</span> → ${esc(e.answer)}`, `${e.minutes} min`);
      return 0.35;
    case "manual":
      moveToken(view, "manual");
      R.rows[e.file].route.push("manual");
      log(view, "manual", "people", "sent whole to a person", `${e.minutes} min`);
      return 1;
    case "done":
      if (e.status === "auto" || e.status === "answered") moveToken(view, "import");
      log(view, "done", "end", `${statusTag(e.status)} · ${e.rows.toLocaleString()} flights · ${e.calls} model call(s)`, usd(e.cost, 4));
      return 1;
    case "scored": {
      const { route: fullRoute, ...rest } = e;
      Object.assign(R.rows[e.file], rest, { fullRoute });
      renderResults(view);
      log(view, "eval", "end", `against the truth: ${pct(e.accuracy, 2)} of cells right${e.perfect ? " · perfect" : ""} · automatic output before people ${pct(e.auto_accuracy, 2)}`);
      return 0.5;
    }
    case "error":
      moveToken(view, R.at || "raw", true);
      if (R.rows[e.file]) { R.rows[e.file].status = "error"; R.rows[e.file].error = e.message; }
      log(view, "error", "err", esc(e.message));
      renderResults(view);
      return 1;
    case "run_done":
      R.totals = e;
      R.done = true;
      renderTotals(view);
      view.querySelectorAll(".node.active").forEach((x) => x.classList.remove("active"));
      log(view, "run", "", `done · ${e.files} file(s) · ${e.errors} error(s) · spent now ${usd(e.spent_now_usd, 4)}`);
      explain(view);
      ui.running = false;
      syncControls(view);
      refreshOverview();
      return 0;
    default:
      return 0;
  }
}

function pump(view) {
  if (R.busy) return;
  const e = R.queue.shift();
  if (!e) return;
  R.busy = true;
  const weight = handle(view, e);
  if (e.kind === "scored" || e.kind === "run_done") renderTotals(view);
  setTimeout(() => { R.busy = false; pump(view); }, SPEED[ui.speed] * weight);
}

function renderTotals(view) {
  const rows = Object.values(R.rows).filter((r) => r.accuracy != null);
  const n = rows.length;
  const cells = rows.reduce((a, r) => a + r.flights * 17, 0);
  const correct = rows.reduce((a, r) => a + r.accuracy * r.flights * 17, 0);
  const t = [
    ["Files done", `${n}${R.totals?.errors ? ` <span class="bad" style="font-size:14px">+${R.totals.errors} err</span>` : ""}`],
    ["No person", n ? pct(rows.filter((r) => r.status === "auto").length / n, 0) : "–"],
    ["Field accuracy", n ? pct(correct / cells, 2) : "–"],
    ["Model cost (recorded)", usd(rows.reduce((a, r) => a + (r.cost || 0), 0), 4)],
    ["Human minutes", n ? rows.reduce((a, r) => a + r.minutes, 0).toFixed(0) : "–"],
  ];
  view.querySelector("#runbar").innerHTML = t.map(([l, v]) => `<div class="card tight stat"><div class="v" style="font-size:20px">${v}</div><div class="l">${l}</div></div>`).join("");
}

function renderResults(view) {
  const body = view.querySelector("#results");
  body.innerHTML = R.order.map((f) => {
    const r = R.rows[f];
    const route = [...new Set(r.route)].map((x) => `<span class="tag ${x.startsWith("claude") || x === "agent" ? "src" : x === "queue" || x === "manual" ? "trap" : x === "saved" ? "ok" : ""}">${esc(x)}</span>`).join("");
    return `<tr class="click ${f === R.file && !R.done ? "sel" : ""}" data-file="${esc(f)}">
      <td><span class="mono">${esc(f)}</span> ${srcTag(r.source)}</td>
      <td><div class="route">${route}</div></td>
      <td class="num">${r.cost == null ? "…" : usd(r.cost, 4)}</td>
      <td class="num">${r.minutes == null ? "…" : r.minutes}</td>
      <td class="num">${r.auto_accuracy == null ? "…" : pct(r.auto_accuracy, 1)}</td>
      <td class="num">${r.accuracy == null ? "…" : pct(r.accuracy, 1)}</td>
      <td>${r.status === "running" ? '<span class="spinner"></span>' : r.status === "error" ? '<span class="tag no">error</span>' : statusTag(r.status)}</td></tr>`;
  }).join("") || `<tr><td colspan="7" class="empty">Run some files to fill this table.</td></tr>`;
}

function explain(view) {
  const [title, how, bullets] = EXPLAIN[ui.nodeSel];
  const files = R?.visits[ui.nodeSel]?.size || 0;
  const cost = R?.costs[ui.nodeSel] || 0;
  view.querySelector("#explain").innerHTML = `<div class="kicker">Under the hood</div><h3>${esc(title)}</h3>
    <p class="how">${esc(how)}</p>${bullets.length ? `<ul>${bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}
    ${R ? `<p class="mono muted" style="margin-top:12px; font-size:12px">This run: ${files} file${files === 1 ? "" : "s"}${cost ? ` · ${usd(cost, 4)}` : ""}</p>` : ""}`;
  view.querySelectorAll(".node").forEach((g) => g.classList.toggle("selected", g.dataset.node === ui.nodeSel));
}

// ------------------------------------------------------------------- controls

function selectedFiles() {
  const files = state.overview.files[ui.split].map((f) => f.file);
  if (ui.mode === "one") return [ui.file || files[0]];
  if (ui.mode === "n") return files.slice(0, Math.max(1, Math.min(files.length, ui.n)));
  return files;
}

// The test set ran once, with the chosen configuration: other configurations have nothing cached there.
function neverRan() {
  const cache = ui.cache[ui.config];
  return !!cache && !state.overview.live_allowed && state.overview.files[ui.split].every((f) => !cache[f.file]);
}

function cacheNote() {
  const cache = ui.cache[ui.config];
  if (!cache) return "Checking the cache…";
  if (neverRan()) return `${CONFIG_LABEL[ui.config]} never ran on the ${ui.split} set: the test set ran once, with the configuration chosen on dev. Pick that one, or the dev set.`;
  const sel = selectedFiles();
  if (ui.mode === "one") {
    return cache[sel[0]] ? "This file's model calls are in the cache: the run replays them for $0, with their real cost and latency."
      : `This file's first model call is not in the cache (in the eval it reused a saved mapping). Run it in order with others${state.overview.live_allowed ? ", or allow live calls" : ""}.`;
  }
  return `Files run in eval order, so saved mappings are reused exactly as in the eval and every call replays from the cache for $0.`;
}

function syncControls(view) {
  view.querySelector("#run-btn").disabled = ui.running || neverRan();
  view.querySelector("#run-btn").textContent = ui.running ? "Running…" : `Run ${selectedFiles().length} file${selectedFiles().length > 1 ? "s" : ""}`;
  view.querySelector("#cache-note").textContent = cacheNote();
}

async function loadCache(view) {
  if (!ui.cache[ui.config]) ui.cache[ui.config] = await api(`api/cache/${ui.config}`);
  const sel = view.querySelector("#one-file");
  const files = state.overview.files[ui.split];
  sel.innerHTML = files.map((f) => `<option value="${esc(f.file)}" ${f.file === ui.file ? "selected" : ""}>${esc(f.file)} · ${esc(f.source)}${ui.cache[ui.config][f.file] ? "" : " · needs a live call"}</option>`).join("");
  syncControls(view);
}

const PRESETS = [
  { label: "Clean file, no person", split: "dev", config: "sonnet", mode: "one", file: "dev_02.csv" },
  { label: "No header row → questions", split: "dev", config: "sonnet", mode: "one", file: "dev_13.txt" },
  { label: "Agent harness at work", split: "dev", config: "haiku_agent", mode: "one", file: "dev_09.csv" },
  { label: "Rules only, all dev", split: "dev", config: "baseline", mode: "all" },
  { label: "Final config, all test", split: "test", config: "sonnet_agent_batch", mode: "all" },
];

// Static copy: runs were recorded by the build in eval order. "First N" is the start of the "all" run.
async function recordedEvents(files) {
  const base = `api/replay/${ui.config}/${ui.split}`;
  if (ui.mode === "one") return api(`${base}/one/${encodeURIComponent(files[0])}`);
  const all = await api(`${base}/all`);
  const keep = [];
  let started = 0;
  for (const e of all) {
    if (e.kind === "file_start" && ++started > files.length) break;
    if (e.kind !== "run_done") keep.push(e.kind === "run_start" ? { ...e, files } : e);
  }
  keep.push({ kind: "run_done", files: keep.filter((e) => e.kind === "scored").length,
    errors: keep.filter((e) => e.kind === "error").length, spent_now_usd: 0 });
  return keep;
}

async function start(view) {
  if (ui.running) return;
  const files = selectedFiles();
  let res, recorded;
  try {
    if (STATIC) recorded = await recordedEvents(files);
    else res = await api("api/runs", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ split: ui.split, files, config: ui.config, live: ui.live }) });
  } catch (err) {
    view.querySelector("#log").innerHTML = `<div class="ev"><span class="where err">error</span><span>${esc(err.message)}</span><span></span></div>`;
    return;
  }
  ui.running = true;
  R = freshRun();
  view.querySelector("#tokens").innerHTML = "";
  view.querySelectorAll(".node .count, .node .cost").forEach((t) => (t.textContent = ""));
  view.querySelector("#log").innerHTML = "";
  renderTotals(view);
  renderResults(view);
  explain(view);
  syncControls(view);
  if (recorded) { R.events.push(...recorded); R.queue.push(...recorded); pump(view); return; }
  const es = new EventSource(`api/runs/${res.run_id}/events`);
  es.onmessage = (m) => { const e = JSON.parse(m.data); R.events.push(e); R.queue.push(e); pump(view); if (e.kind === "run_done") es.close(); };
  es.onerror = () => es.close();
}

export async function renderPipeline(view) {
  const o = state.overview;
  ui.config ||= o.best_config || "sonnet";
  const parts = location.hash.split("/");
  if (parts.length === 3) { ui.split = parts[1]; ui.file = decodeURIComponent(parts[2]); ui.mode = "one"; }
  ui.file ||= o.files[ui.split][0].file;

  view.innerHTML = `
    <p class="lede" style="margin-bottom:18px;">Run files through the same pipeline the evals used and watch where each one goes.
      <span class="muted">Blue nodes call Claude; violet nodes cost a person's time. Click a node to see how it works.</span></p>
    <div class="pills" style="margin-bottom:16px; align-items:center;"><span class="muted" style="font-size:12.5px; margin-right:4px;">Try:</span>
      ${PRESETS.map((p, i) => `<button class="pill" data-preset="${i}">${esc(p.label)}</button>`).join("")}</div>
    <div class="card controls">
      <div class="field"><span class="label">Data</span><div class="pills">
        <button class="pill" data-split="dev">Dev · 25</button><button class="pill" data-split="test">Test · 15</button></div></div>
      <div class="field"><span class="label">Configuration</span><div class="pills">
        ${["baseline", "haiku", "sonnet", "haiku_agent", "sonnet_agent", "sonnet_agent_batch"].map((c) => `<button class="pill" data-config="${c}">${esc(CONFIG_LABEL[c])}${c === o.best_config ? " <small>· chosen</small>" : ""}</button>`).join("")}</div></div>
      <div class="field"><span class="label">Files</span><div class="pills">
        <button class="pill" data-mode="one">1 file</button><button class="pill" data-mode="n">First N</button><button class="pill" data-mode="all">All</button></div>
        <div id="one-wrap"><select id="one-file" style="width:100%"></select></div>
        <div id="n-wrap"><input type="number" id="n-files" min="1" max="25" value="${ui.n}" style="width:90px"> <span class="muted" style="font-size:12px">first files, in eval order</span></div></div>
      <div class="field"><span class="label">Speed</span><div class="pills">
        <button class="pill" data-speed="slow">Slow</button><button class="pill" data-speed="normal">Normal</button><button class="pill" data-speed="fast">Fast</button></div></div>
      <div class="field run-col">
        <button class="btn primary" id="run-btn" style="width:100%; padding:11px;">Run</button>
        ${o.live_allowed
          ? `<label class="toggle"><input type="checkbox" id="live"> <span>Allow live API calls <span class="muted">(real money)</span></span></label>`
          : `<p class="muted" style="font-size:12px">${STATIC ? "This copy replays runs recorded from the cache: same events, same costs, $0 now." : "Live API calls are off on this server: runs replay from the cache ($0)."}</p>`}
      </div>
      <p class="muted cache-note" id="cache-note"></p>
    </div>
    <div class="card diagram-card" style="margin-top:16px;">${diagramSvg()}</div>
    <div class="runbar" id="runbar" style="margin-top:16px;"></div>
    <div class="grid" style="grid-template-columns: minmax(0,1.6fr) minmax(0,1fr); margin-top:16px; align-items:start;">
      <div class="card"><div class="kicker">What happens, step by step</div><div class="log" id="log"><div class="empty">Press Run, or pick one of the examples above.</div></div></div>
      <div class="card explain" id="explain"></div>
    </div>
    <div class="section">
      <div class="section-head"><h2>Files in this run</h2><p>Accuracy against the truth: before any person touched the file, and final.</p></div>
      <div class="card table-wrap" style="padding:6px 10px;">
        <table><thead><tr><th>File</th><th>Route</th><th class="num">Model $</th><th class="num">Human min</th><th class="num">Before people</th><th class="num">Final</th><th>Outcome</th></tr></thead>
        <tbody id="results"></tbody></table>
      </div>
    </div>`;

  const press = () => {
    view.querySelectorAll("[data-split]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.split === ui.split)));
    view.querySelectorAll("[data-config]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.config === ui.config)));
    view.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === ui.mode)));
    view.querySelectorAll("[data-speed]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.speed === ui.speed)));
    view.querySelector("#one-wrap").hidden = ui.mode !== "one";
    view.querySelector("#n-wrap").hidden = ui.mode !== "n";
    view.querySelector("#n-files").max = o.files[ui.split].length;
    syncControls(view);
  };
  view.querySelectorAll("[data-split]").forEach((b) => b.onclick = () => { ui.split = b.dataset.split; ui.file = o.files[ui.split][0].file; press(); loadCache(view); });
  view.querySelectorAll("[data-config]").forEach((b) => b.onclick = () => { ui.config = b.dataset.config; press(); loadCache(view); });
  view.querySelectorAll("[data-mode]").forEach((b) => b.onclick = () => { ui.mode = b.dataset.mode; press(); });
  view.querySelectorAll("[data-speed]").forEach((b) => b.onclick = () => { ui.speed = b.dataset.speed; press(); });
  view.querySelector("#one-file").onchange = (ev) => { ui.file = ev.target.value; syncControls(view); };
  view.querySelector("#n-files").oninput = (ev) => { ui.n = Number(ev.target.value) || 1; syncControls(view); };
  if (!o.live_allowed) ui.live = false;
  view.querySelector("#live")?.addEventListener("change", (ev) => {
    if (ev.target.checked && !confirm(`Live calls spend real money on the Claude API (spent so far: ${usd(state.overview.spend_usd, 2)} of $${state.overview.budget_usd}). Only calls missing from the cache are made. Allow them?`)) ev.target.checked = false;
    ui.live = ev.target.checked;
  });
  view.querySelector("#run-btn").onclick = () => start(view);
  view.querySelectorAll("[data-preset]").forEach((b) => b.onclick = async () => {
    const p = PRESETS[Number(b.dataset.preset)];
    Object.assign(ui, { split: p.split, config: p.config, mode: p.mode, file: p.file || o.files[p.split][0].file });
    press();
    await loadCache(view);
    start(view);
  });
  view.querySelector(".diagram").addEventListener("click", (ev) => {
    const g = ev.target.closest(".node");
    if (g) { ui.nodeSel = g.dataset.node; explain(view); }
  });

  if (!R) R = freshRun();
  press();
  explain(view);
  renderTotals(view);
  renderResults(view);
  await loadCache(view);
}
