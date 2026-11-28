// Tabs, shared state and the header chips.
import { api, usd, CONFIG_LABEL, STATIC } from "./util.js";
import { renderEngagement } from "./engagement.js";
import { renderData } from "./data.js";
import { renderPipeline } from "./pipeline.js";
import { renderEvals } from "./evals.js";
import { renderHandoff } from "./handoff.js";

const TABS = {
  engagement: { render: renderEngagement, context: "What the client asked, how success is judged, and what was decided" },
  data: { render: renderData, context: "40 messy logbooks, 13 traps, and what the model is allowed to see" },
  pipeline: { render: renderPipeline, context: "Run files through the system and watch where each one goes" },
  evals: { render: renderEvals, context: "Manual today against the AI system, on every kind of metric" },
  handoff: { render: renderHandoff, context: "What to do next, and how support runs it" },
};

export const state = { overview: null, evals: null };

export async function refreshOverview() {
  state.overview = await api("api/overview");
  const o = state.overview;
  document.getElementById("spend-chip").textContent = `API spend ${usd(o.spend_usd, 2)} of $${o.budget_usd.toFixed(0)}`;
  document.getElementById("best-chip").textContent = `Chosen on dev: ${CONFIG_LABEL[o.best_config] || o.best_config}`;
  return o;
}

export async function getEvals() {
  if (!state.evals) state.evals = await api("api/evals");
  return state.evals;
}

let current = null;

async function show() {
  const name = (location.hash || "#engagement").slice(1).split("/")[0];
  const tab = TABS[name] ? name : "engagement";
  document.querySelectorAll(".tabs a").forEach((a) => a.setAttribute("aria-selected", String(a.dataset.tab === tab)));
  document.getElementById("tab-context").textContent = TABS[tab].context;
  if (current === tab && name === tab && !location.hash.includes("/")) return;
  current = tab;
  const view = document.getElementById("view");
  view.innerHTML = `<div class="empty"><span class="spinner"></span>Loading…</div>`;
  try {
    await TABS[tab].render(view);
  } catch (e) {
    view.innerHTML = `<div class="card"><h3>Could not load this tab</h3><p class="muted">${String(e.message || e)}</p></div>`;
  }
}

if (STATIC) document.getElementById("api-link")?.remove();

window.addEventListener("hashchange", () => { current = null; show(); });
await refreshOverview();
show();
