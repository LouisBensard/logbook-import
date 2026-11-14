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

    <div class="section grid g2" style="align-items:start;">
      <div>
        <div class="section-head"><h2>Success criteria</h2></div>
        <div class="card">
          <table>
            <thead><tr><th>#</th><th>Target from the brief</th><th class="num">Threshold</th><th class="num">Test result</th></tr></thead>
            <tbody>${e.criteria.map((c, i) => {
              const t = test?.targets[i];
              const val = !t ? "" : ["no_touch_rate", "min_field_accuracy", "share_within_10_min"].includes(t.metric) ? pct(t.result) : t.metric.includes("cost") ? usd(t.result) : t.result.toFixed(2) + " min";
              return `<tr><td class="mono accent">${c.id}</td><td>${esc(c.label)}</td><td class="num">${esc(c.threshold)}</td>
                <td class="num">${val} ${t ? (t.met ? '<span class="tag ok">met</span>' : '<span class="tag no">missed</span>') : ""}</td></tr>`;
            }).join("")}</tbody>
          </table>
        </div>
        <div class="section-head" style="margin-top:28px;"><h2>Scope</h2></div>
        <div class="grid g2">
          <div class="card tight"><div class="kicker">In</div><ul style="margin:0; padding-left:18px;">${e.scope.in.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></div>
          <div class="card tight"><div class="kicker">Out</div><ul style="margin:0; padding-left:18px; color:var(--muted)">${e.scope.out.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></div>
        </div>
      </div>
      <div>
        <div class="section-head"><h2>Requirements and constraints</h2></div>
        <div class="grid" style="gap:10px;">
          ${e.requirements.map((r) => `<div class="card tight"><div style="display:flex; justify-content:space-between; gap:10px;"><h3>${esc(r.title)}</h3><span class="tag ${r.kind === "constraint" ? "warn" : "src"}">${esc(r.kind)}</span></div><p class="muted">${esc(r.text)}</p></div>`).join("")}
        </div>
      </div>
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
      <div class="section-head"><h2>Key decisions</h2><p>The full log, with every small choice, is in DECISIONS.md.</p></div>
      <div class="card">
        ${e.decisions.map((d) => `<div class="decision">
          <div><h3>${esc(d.title)}</h3><p class="muted" style="font-size:13px">${esc(d.context)}</p></div>
          <div><div class="k">Decision</div><p>${esc(d.decision)}</p></div>
          <div><div class="k">Why</div><p class="muted">${esc(d.why)}</p></div>
        </div>`).join("")}
      </div>
    </div>`;
}
