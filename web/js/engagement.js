// Tab 1: the engagement. Brief, core questions with their answers, criteria, requirements, risks, decisions.
import { api, esc, pct, usd } from "./util.js";
import { getEvals } from "./app.js";

function answerFor(metric, test) {
  if (!test || !metric) return null;
  const t = test.targets.find((x) => x.metric === metric);
  const h = test.headline;
  if (metric === "no_touch_rate") return { text: `${pct(h.no_touch_rate, 0)} on test`, met: t.met };
  if (metric === "min_field_accuracy") return { text: `${pct(h.min_field_accuracy)} · ${h.silent_errors} silent errors`, met: t.met && h.silent_errors === 0 };
  if (metric === "human_minutes_per_import") {
    const cost = test.targets.find((x) => x.metric === "model_cost_per_import");
    return { text: `${h.human_minutes_per_import.toFixed(2)} min · ${usd(h.model_cost_per_import, 3)}`, met: t.met && cost.met, partial: t.met !== cost.met };
  }
  if (metric === "share_within_10_min") return { text: `${pct(h.share_within_10_min, 0)} (p95 ${Math.round(h.time_p95_s)} s)`, met: t.met };
  return null;
}

const decision = (d) => `<div class="decision">
  <div><h3>${esc(d.title)}</h3><p class="muted" style="font-size:13px">${esc(d.context)}</p></div>
  <div><div class="k">Decision</div><p>${esc(d.decision)}</p></div>
  <div><div class="k">Why</div><p class="muted">${esc(d.why)}</p></div>
</div>`;

export async function renderEngagement(view) {
  const [e, ev] = await Promise.all([api("content/engagement.json"), getEvals()]);
  const test = ev.runs.test_best;
  const answers = {
    4: { text: "Rules for known headers; Claude for the rest", met: true, link: "evals" },
    5: { text: "Readable mappings + review questions", met: true, link: "pipeline" },
  };

  view.innerHTML = `
    <div class="grid" style="grid-template-columns: minmax(0,1.25fr) minmax(0,1fr); align-items: stretch;">
      <div class="card">
        <div class="kicker">The client · fictional</div>
        <h2 style="font-size:24px; margin-bottom:10px;">${esc(e.client.name)}: ${esc(e.client.what)}</h2>
        <p class="lede">${esc(e.client.problem)}</p>
        <p class="muted" style="margin-top:14px;">This app walks through the engagement the way an Ode team would run it: agree what success means, build a test bed,
          build the simplest system that can hit the targets, prove it on data it never saw, and hand it off.</p>
      </div>
      <div class="card">
        <div class="kicker">Today</div>
        <div class="grid g3" style="gap:18px 14px;">
          ${e.client.today.map((s) => `<div class="stat"><div class="v">${esc(s.value)}</div><div class="l">${esc(s.label)}</div></div>`).join("")}
        </div>
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>How the engagement runs</h2><p>Each phase has a tab in this app.</p></div>
      <div class="phases">
        ${e.phases.map((p, i) => `<a class="phase" href="#${p.tab}"><div class="n">0${i + 1}</div><h4>${esc(p.name)}</h4><p>${esc(p.text)}</p></a>`).join("")}
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>The core questions</h2><p>What the client needs to know, how we measure it, and the answer from the held-out test set.</p></div>
      <div class="card">
        <div class="q" style="padding-top:0;"><span></span><span class="kicker" style="margin:0">Question</span><span class="kicker" style="margin:0">Measured by · target</span><span class="kicker" style="margin:0">Answer</span></div>
        ${e.questions.map((q, i) => {
          const a = answerFor(q.metric, test) || answers[i];
          const tag = !a ? "" : a.partial ? `<span class="tag warn">partly</span>` : a.met ? `<span class="tag ok">yes</span>` : `<span class="tag no">not yet</span>`;
          return `<div class="q"><span class="n">Q${i + 1}</span><div class="t">${esc(q.q)}</div>
            <div class="m">${esc(q.measure)}<br><span class="faint">${esc(q.target)}</span></div>
            <div class="m">${tag}<div style="margin-top:4px">${esc(a?.text || "")}</div></div></div>`;
        }).join("")}
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>Constraints</h2><p>What the system must respect, whatever the design.</p></div>
      <div class="card"><div class="grid g2" style="gap:14px 28px;">
        ${e.requirements.map((r) => `<div><div style="font-weight:600">${esc(r.title)}</div><p class="muted" style="font-size:13px">${esc(r.text)}</p></div>`).join("")}
      </div></div>
    </div>

    <div class="section">
      <div class="section-head"><h2>Risks the client named</h2><p>Each risk has a part of the system that handles it.</p></div>
      <div class="card table-wrap">
        <table>
          <thead><tr><th>Risk</th><th>What handles it</th><th>Where</th></tr></thead>
          <tbody>${e.risks.map((r) => `<tr><td style="font-weight:600; width:24%">${esc(r.risk)}</td><td class="muted">${esc(r.mitigation)}</td><td><span class="tag">${esc(r.where)}</span></td></tr>`).join("")}</tbody>
        </table>
      </div>
    </div>

    <div class="section">
      <div class="section-head"><h2>Key decisions</h2><p>The five that shaped the system. Every small choice is in DECISIONS.md.</p></div>
      <div class="card">${e.decisions.slice(0, 5).map(decision).join("")}</div>
      <details class="more card" style="margin-top:10px;"><summary><span>${e.decisions.length - 5} more decisions, and the scope</span><span class="muted">Structured outputs, the agent, privacy, batch, what was out of scope.</span></summary>
        <div class="more-body">${e.decisions.slice(5).map(decision).join("")}
          <div class="grid g2" style="margin-top:14px;">
            <div><div class="kicker">In scope</div><ul style="margin:0; padding-left:18px;">${e.scope.in.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
            <div><div class="kicker">Out of scope</div><ul style="margin:0; padding-left:18px; color:var(--muted)">${e.scope.out.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
          </div></div></details>
    </div>`;
}
