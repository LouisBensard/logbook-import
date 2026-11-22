// Tab 2: the test bed. Sources, traps, and one file at a time: raw, segments, profiles, what Claude sees.
import { api, esc, pct, SOURCES, TRAPS, trapTag, srcTag } from "./util.js";
import { state } from "./app.js";

let sel = { split: "dev", file: null };

function lineClass(line, i, segs) {
  const n = i + 1;
  const cells = line.split(/[,;\t|]/).map((c) => c.trim().replace(/^"|"$/g, ""));
  const filled = cells.filter(Boolean);
  if (!filled.length) return "blank";
  if (filled.length === 1 && !/\d/.test(filled[0])) return "title";
  if (/^(page\s+)?totals?\b/i.test(filled[0])) return "total";
  for (const s of segs) {
    if (s.has_header && n >= s.first_line && n < s.first_line + s.header_rows) return "header";
  }
  return "";
}

function fileList(files) {
  return files.map((f) => `
    <button class="file-row" data-file="${esc(f.file)}" aria-pressed="${f.file === sel.file}">
      <div style="display:flex; justify-content:space-between; gap:8px;"><span class="name">${esc(f.file)}</span>${srcTag(f.source)}</div>
      <div class="tags" style="margin-top:6px;">${f.traps.map(trapTag).join("")}</div>
    </button>`).join("");
}

function detail(d) {
  const m = d.meta;
  const flights = d.segments.filter((s) => s.role === "flights");
  const seg = flights[0];
  const segCards = d.segments.map((s) => `
    <div class="card tight">
      <div style="display:flex; justify-content:space-between; gap:8px;">
        <h3>Segment ${s.index} · ${s.role === "lookup" ? "lookup table" : "flights"}</h3>
        <span class="mono muted">${s.rows} rows · ${s.columns.length} cols</span>
      </div>
      <p class="muted" style="font-size:13px">Starts at line ${s.first_line}: ${esc(s.why)}${s.has_header ? (s.header_rows > 1 ? ` · ${s.header_rows} header rows combined` : "") : " · no header row"}</p>
      ${s.fingerprint ? `<p class="faint mono" style="font-size:11.5px; margin-top:4px;">layout fingerprint ${esc(s.fingerprint)}</p>` : ""}
    </div>`).join("");
  const profiles = seg ? seg.profiles.map((p) => `
    <tr><td class="mono">${esc(p.name)}</td><td><span class="tag">${esc(p.inferred_type)}</span></td>
      <td class="mono muted">${p.shapes.slice(0, 2).map((s) => `${esc(s.shape)} ${Math.round(s.share * 100)}%`).join(" · ")}</td>
      <td class="num">${pct(p.blank_share, 0)}</td>
      <td class="mono muted" style="max-width:260px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${esc(p.examples.slice(0, 3).join(" | "))}</td>
      <td class="muted" style="font-size:12px">${esc(p.notes.join("; "))}</td></tr>`).join("") : "";
  const cmpTable = (rows, cols) => `<div class="table-wrap"><table class="cmp"><thead><tr>${cols.slice(0, 9).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.slice(0, 9).map((c) => `<td title="${esc(c)}" style="max-width:${cols.length <= 5 ? 300 : 220}px">${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  // Show the columns where masking matters: the date, tail numbers and free text (remarks, names).
  const keep = seg ? seg.profiles.map((p, i) => [p, i]).filter(([p, i]) => i === 0 || ["tail_number", "text"].includes(p.inferred_type) || p.inferred_type === "route").map(([, i]) => i).slice(0, 5) : [];
  const pick = (r) => keep.map((i) => r[i]);
  const pickCols = (c) => keep.map((i) => c[i]);

  return `
    <div class="card tight" style="display:flex; align-items:center; justify-content:space-between; gap:16px; margin-bottom:16px;">
      <div>${srcTag(m.source)} <span class="mono" style="margin-left:6px">${esc(m.file)}</span>
        <span class="muted" style="margin-left:10px; font-size:13px">${m.n_flights} flights · ${m.rows_written} rows written · ${esc(m.encoding)}${m.delimiter ? ` · '${m.delimiter === "\t" ? "tab" : esc(m.delimiter)}'` : ""}</span></div>
      <a class="btn primary" style="text-decoration:none; white-space:nowrap;" href="#pipeline/${m.split}/${encodeURIComponent(m.file)}">Run it through the pipeline →</a>
    </div>

    <div class="card" style="padding:0;">
      <div style="display:flex; justify-content:space-between; align-items:center; padding:14px 18px 0;">
        <h3>The raw file, as the student uploaded it</h3>
        <span class="legend" style="margin:0;"><span><i style="background:var(--accent)"></i>header</span><span><i style="background:var(--violet)"></i>table title</span><span><i style="background:var(--red)"></i>totals</span><span><i style="background:var(--red-dim)"></i>blank</span></span>
      </div>
      <div class="raw">${d.raw_lines.map((l, i) => `<div class="${lineClass(l, i, d.segments)}">${esc(l) || " "}</div>`).join("")}</div>
    </div>

    <div class="section-head" style="margin-top:22px;"><h2 style="font-size:16px">1 · The reader finds the structure</h2><p>Plain code: encoding, delimiter, header rows, tables and format changes.</p></div>
    <div class="grid g2">${segCards}</div>
    ${d.notes.length ? `<p class="muted" style="margin-top:8px;">${d.notes.map(esc).join("; ")}</p>` : ""}


    ${seg ? `<div class="section-head" style="margin-top:22px;"><h2 style="font-size:16px">2 · What Claude is allowed to see</h2><p>Same rows, before and after masking. Names become fake words of the same length; tail numbers become fake ones of the same shape. Airport codes and routes stay, so the model can still map them.</p></div>
    <div class="grid g2">
      <div class="card"><div class="kicker">Raw (never sent)</div>${cmpTable(seg.raw_sample.map(pick), pickCols(seg.columns))}</div>
      <div class="card"><div class="kicker accent">Masked (sent to the model)</div>${cmpTable(seg.masked_sample.map(pick), pickCols(seg.columns))}</div>
    </div>` : ""}

    <details class="more card" style="margin-top:16px;"><summary><span>Column profiles</span><span class="muted">Type, value shapes (d = digit, A = letter), blanks, masked examples and hints: most of what the model gets.</span></summary>
      <div class="more-body table-wrap"><table><thead><tr><th>Column</th><th>Type</th><th>Shapes</th><th class="num">Blank</th><th>Examples (masked)</th><th>Hints</th></tr></thead><tbody>${profiles}</tbody></table></div></details>
    <details class="more card"><summary><span>The right answer</span><span class="muted">The clean flights the generator started from. The evals compare every imported cell with these.</span></summary>
      <div class="more-body">${cmpTable(d.truth_head.map((r) => d.fields.map((f) => r[f])), d.fields)}</div></details>`;
}

export async function renderData(view) {
  const o = state.overview;
  const files = o.files[sel.split];
  if (!sel.file || !files.find((f) => f.file === sel.file)) sel.file = files[0].file;
  const all = [...o.files.dev, ...o.files.test];
  const bySource = Object.keys(SOURCES).map((s) => ({ s, dev: o.files.dev.filter((f) => f.source === s).length, test: o.files.test.filter((f) => f.source === s).length }));

  view.innerHTML = `
    <p class="lede">A test bed comes first. The generator makes clean flights for 40 student logbooks (the truth),
      then writes each one in the style of an export app, with traps. Same seed, same bytes, every time.
      <span class="muted">25 files are for building (dev). 15 stay locked until the final run (test).</span></p>

    <div class="section">
      <div class="section-head"><h2>The test bed</h2><p>6 export sources × 13 traps. Each trap is in at least 4 dev and 3 test files. Hover a trap for what it looks like.</p></div>
      <div class="card">
        <div class="kicker">Sources</div>
        <div class="tags" style="gap:8px; margin-bottom:16px;">${bySource.map(({ s, dev, test }) => `<span class="tag src" style="font-size:12.5px; padding:4px 10px" title="${esc(SOURCES[s].fmt)}">${esc(SOURCES[s].name)} <span class="faint">· ${dev + test} files</span></span>`).join("")}</div>
        <div class="kicker">Traps</div>
        <div class="tags" style="gap:8px;">${Object.keys(TRAPS).map((k) => `<span class="tag trap" style="font-size:12.5px; padding:4px 10px" title="${esc(TRAPS[k][1])}">${esc(TRAPS[k][0])}</span>`).join("")}</div>
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>Open a file</h2><p>${all.reduce((a, f) => a + f.n_flights, 0).toLocaleString()} flights in all. Pick a file to see it the way the pipeline sees it.</p></div>
      <div class="split">
        <div class="card" style="padding:14px;">
          <div class="pills" style="margin-bottom:12px;">
            <button class="pill" data-split="dev" aria-pressed="${sel.split === "dev"}">Dev · 25</button>
            <button class="pill" data-split="test" aria-pressed="${sel.split === "test"}">Test · 15 (held out)</button>
          </div>
          <div class="file-list" id="file-list">${fileList(files)}</div>
        </div>
        <div id="file-detail"><div class="empty"><span class="spinner"></span>Reading the file…</div></div>
      </div>
    </div>`;

  const loadDetail = async () => {
    const box = view.querySelector("#file-detail");
    box.innerHTML = `<div class="empty"><span class="spinner"></span>Reading the file…</div>`;
    const d = await api(`/api/file/${sel.split}/${encodeURIComponent(sel.file)}`);
    box.innerHTML = detail(d);
  };
  view.querySelectorAll("[data-split]").forEach((b) => b.addEventListener("click", () => {
    sel.split = b.dataset.split;
    sel.file = null;
    renderData(view);
  }));
  view.querySelector("#file-list").addEventListener("click", (ev) => {
    const b = ev.target.closest(".file-row");
    if (!b) return;
    sel.file = b.dataset.file;
    view.querySelectorAll(".file-row").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    loadDetail();
  });
  await loadDetail();
}
