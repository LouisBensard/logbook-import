// Tab 5: hand-off. The recommendation, the next 4 weeks, how support runs it, and what was delivered.
import { esc, pct, usd } from "./util.js";
import { getEvals } from "./app.js";

export async function renderHandoff(view) {
  const ev = await getEvals();
  const t = ev.runs.test_best.headline;
  const weeks = [
    ["Week 1", "Real data, real baseline", ["20 real exports per source from support, with the clean results they imported", "Time and audit 50 manual imports to replace the assumed numbers", "Rebuild the dev and test sets from real files"]],
    ["Weeks 1–2", "Fewer questions", ["Column order for no-header files from approved layouts of the same app", "One question per cause, not per field", "Schema normalization notes in the mapper prompt", "Goal on dev: under 1 human minute per import"]],
    ["Week 2", "Sharper confidence", ["Plausibility checks: training progression, cross-country, night, approaches", "Use them to raise or lower confidence", "Tune the 0.9 bar on dev with the calibration chart"]],
    ["Weeks 3–4", "Shadow, then live by source", ["Run on every new import while support still cleans by hand", "Switch on an app once shadow agreement is ≥ 99%", "Direct API, not batch; weekly audit of 20 imports"]],
  ];
  view.innerHTML = `
    <div class="grid" style="grid-template-columns: minmax(0,1.3fr) minmax(0,1fr); align-items:stretch;">
      <div class="card verdict" style="border-radius:14px; border:1px solid var(--border); border-left:3px solid var(--accent); padding:20px;">
        <div class="kicker">Recommendation</div>
        <p style="font-size:18px; font-weight:600; color:var(--text);">Go ahead with Sonnet 5.5 on the direct API, in shadow mode for 2 weeks, then live per source.</p>
        <p class="muted">It never imported a wrong logbook on the held-out set and cuts support time by about 86%. It asks people too often today: fix that in weeks 1–2, before full launch.</p>
      </div>
      <div class="card"><div class="kicker">On the held-out test set</div>
        <div class="grid g2" style="gap:14px;">
          <div class="stat"><div class="v">${pct(t.no_touch_rate, 0)}</div><div class="l">no person needed (target 80%)</div></div>
          <div class="stat"><div class="v">${pct(t.accuracy, 1)}</div><div class="l">field accuracy, ${t.silent_errors} silent errors</div></div>
          <div class="stat"><div class="v">${t.human_minutes_per_import.toFixed(2)}</div><div class="l">human minutes per import (target 2)</div></div>
          <div class="stat"><div class="v">${usd(t.model_cost_per_import, 3)}</div><div class="l">model cost per import</div></div>
        </div></div>
    </div>

    <div class="section">
      <div class="section-head"><h2>The next 4 weeks</h2><p>If this were a real engagement.</p></div>
      <div class="timeline">${weeks.map(([w, title, items]) => `<div class="card"><div class="kicker accent">${w}</div><h3>${esc(title)}</h3><ul style="margin:8px 0 0; padding-left:18px; color:var(--muted); font-size:13px;">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></div>`).join("")}</div>
    </div>

    <div class="section grid g2" style="align-items:start;">
      <div>
        <div class="section-head"><h2>How support works with it</h2></div>
        <div class="card">
          <ol style="margin:0; padding-left:18px; color:var(--text-2);">
            <li>A file with unsure fields lands in the queue: one question per field, with the column profile, sample values and why the system is unsure.</li>
            <li style="margin-top:8px">The person picks a candidate answer or writes their own (a column and a step from the menu).</li>
            <li style="margin-top:8px">Each answer is saved to the mapping of that layout. The next file with the same layout imports with no question.</li>
            <li style="margin-top:8px">If the file still fails validation, the person cleans it by hand, as today.</li>
          </ol>
          <p class="muted" style="margin-top:12px; font-size:12.5px;">In this build the queue is a JSON file and a simulated person answers it in the evals. A production queue belongs in SkyLog's admin tool, behind login. See RUNBOOK.md.</p>
        </div>
      </div>
      <div>
        <div class="section-head"><h2>Run it yourself</h2></div>
        <div class="code">uv sync
uv run python -m logbook.server            # this app, http://127.0.0.1:8000 (cache replay only)
uv run python -m logbook.server --allow-live   # also allow real API calls (costs money)
uv run pytest                              # the test suite
uv run python -m logbook.generate          # the 40 files, same bytes every time
uv run python -m logbook.evals --split dev --config sonnet
uv run python -m logbook.evals --compare
uv run python -m logbook.agent --replay runs/dev_haiku_agent</div>
        <p class="muted" style="margin-top:10px; font-size:12.5px;">Every model call is cached in runs/cache, so re-running the evals or this app costs $0. Total build spend: ${usd(ev.spend_usd, 2)} of $5.</p>
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>What was delivered</h2></div>
      <div class="grid g3">
        ${[
          ["brief.md", "The client brief, targets and risks"],
          ["DECISIONS.md", "Every decision: context, choice, reason"],
          ["RESULTS.md", "Targets, run comparison, cost math, failure analysis, next steps"],
          ["RUNBOOK.md", "Review queue, new sources, new steps, failed imports"],
          ["src/logbook/", "Reader, step menu, mapper, runner, validators, agent, evals, server"],
          ["tests/", "Every step, validator and trap; routing; agent limits"],
        ].map(([f, d]) => `<div class="card tight"><h3 class="mono" style="font-size:13.5px">${esc(f)}</h3><p class="muted">${esc(d)}</p></div>`).join("")}
      </div>
    </div>`;
}
