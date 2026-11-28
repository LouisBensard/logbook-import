// Small shared helpers: fetch, escaping, number formats and labels.

// "server": the FastAPI app answers /api. "static": a prebuilt copy (python -m logbook.static_site)
// where every answer is a JSON file and runs replay recorded events in the browser.
export const STATIC = document.querySelector('meta[name="logbook-mode"]')?.content === "static";

export async function api(path, opts) {
  const r = await fetch(STATIC && path.startsWith("api/") ? `${path}.json` : path, opts);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail || detail; } catch { /* not JSON */ }
    throw new Error(detail);
  }
  return r.json();
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

export const pct = (v, d = 1) => (v == null ? "n/a" : `${(v * 100).toFixed(d)}%`);
export const usd = (v, d = 4) => (v == null ? "n/a" : `$${Number(v).toFixed(d)}`);
export const usd0 = (v) => (v == null ? "n/a" : `$${Math.round(v).toLocaleString("en-US")}`);
export const num = (v, d = 2) => (v == null ? "n/a" : Number(v).toFixed(d));
export const secs = (v) => (v == null ? "n/a" : v < 1 ? `${Math.max(1, Math.round(v * 1000))} ms` : v < 60 ? `${v.toFixed(1)} s` : `${(v / 60).toFixed(1)} min`);

export const CONFIG_LABEL = {
  baseline: "Rules only",
  haiku: "Haiku 5.5 mapper",
  sonnet: "Sonnet 5.5 mapper",
  haiku_agent: "Haiku + agent",
  sonnet_agent: "Sonnet + agent",
  sonnet_agent_batch: "Sonnet + agent · Batch",
  haiku_agent_batch: "Haiku + agent · Batch",
};

export const RUN_LABEL = {
  dev_baseline: "1 · Rules only",
  dev_haiku: "2 · Haiku mapper",
  dev_sonnet: "3 · Sonnet mapper",
  dev_sonnet_agent: "4 · Sonnet + agent",
  dev_sonnet_agent_batch: "5 · Sonnet + agent · Batch",
  dev_haiku_agent: "+ · Haiku + agent",
  test_best: "Final · test set",
};

export const SOURCES = {
  foreflight: { name: "ForeFlight", fmt: "CSV with an Aircraft table and a Flights table in one file" },
  logten: { name: "LogTen", fmt: "Tab-separated .txt in UTF-16" },
  myflightbook: { name: "MyFlightbook", fmt: "CSV; the route in one column (\"KSFO KOAK\")" },
  garmin: { name: "Garmin Pilot", fmt: "CSV; dates with a time part" },
  zululog: { name: "ZuluLog", fmt: "Semicolon CSV with short lower-case headers" },
  handtyped: { name: "Hand-typed", fmt: "A paper logbook typed into .xlsx or .csv" },
};

export const TRAPS = {
  hhmm_hours: ["hh:mm hours", "\"1:30\" instead of 1.5, and the ambiguous \"1.30\" that looks like decimal hours"],
  day_first_dates: ["Day-first dates", "13/04/2023: only a day above 12 tells you the order"],
  appended_exports: ["Two exports appended", "The date format changes partway through, and flights overlap"],
  no_header: ["No header row", "Columns are only values: the order must be inferred"],
  route_combined: ["Route in one column", "\"KSFO-KOAK\" in one column, or buried in the remarks"],
  landings_slash: ["Landings as \"2/1\"", "Day and night landings in one cell"],
  totals_row: ["Totals row", "A TOTAL line at the bottom that is not a flight"],
  two_header_rows: ["Two header rows", "A group row (\"Time\", \"Landings\") above the real header"],
  blank_rows: ["Blank rows", "Empty lines between flights"],
  duplicates: ["Duplicate flights", "The same flight written twice"],
  airport_typos: ["Airport-code typos", "\"KSF0\" with a zero"],
  units_in_header: ["Units in headers", "\"Night (hrs)\""],
  extra_columns: ["Extra columns", "Custom fields that map to nothing (Hobbs, fuel, instructor names)"],
};

export const trapTag = (t) => `<span class="tag trap" title="${esc(TRAPS[t]?.[1] || "")}">${esc(TRAPS[t]?.[0] || t)}</span>`;
export const srcTag = (s) => `<span class="tag src">${esc(SOURCES[s]?.name || s)}</span>`;
export const statusTag = (s) => {
  const map = { auto: ["ok", "imported, no person"], answered: ["warn", "imported after questions"], manual: ["no", "cleaned by hand"], pending: ["warn", "waiting for answers"] };
  const [cls, text] = map[s] || ["", s];
  return `<span class="tag ${cls}">${esc(text)}</span>`;
};
