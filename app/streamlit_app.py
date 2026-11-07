"""SkyLog import: review queue, dashboard and file inspector.

uv run streamlit run app/streamlit_app.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from logbook.costs import COST_LOG, total_spend
from logbook.evals import RUNS_DIR, list_files, load_truth, match_rows
from logbook.fingerprint import Answer, MappingStore
from logbook.pipeline import LIVE_DIR, FileOutcome, run_and_validate
from logbook.queue import HumanQueue, QueueItem, apply_answer
from logbook.read import column_values, read_file
from logbook.schema import FIELDS, values_equal
from logbook.steps import Candidate, DurationUnit, PatternName, StepCall, StepName, StepParams

st.set_page_config(page_title="SkyLog import", layout="wide")


# ------------------------------------------------------------------- helpers


def run_dirs() -> list[Path]:
    return sorted(p.parent for p in RUNS_DIR.glob("*/metrics.json"))


def steps_text(steps: list[StepCall]) -> str:
    parts = []
    for s in steps:
        params = ", ".join(f"{k}={v}" for k, v in s.params.model_dump(mode="json", exclude_none=True).items())
        parts.append(f"{s.step.value}({params})")
    return " → ".join(parts)


def mapping_table(mapping: Any) -> pd.DataFrame:
    return pd.DataFrame([
        {"field": f.field.value, "source column": f.source_column or "", "steps": steps_text(f.steps),
         "confidence": f.confidence, "reason": f.reason}
        for f in mapping.fields
    ])


def finish_file(queue: HumanQueue, store: MappingStore, item: QueueItem) -> str:
    """When every question of a file has an answer, re-check the file and approve its mappings."""
    left = [i for i in queue.pending() if i.file == item.file]
    if left:
        return f"{len(left)} more questions for {item.file}."
    file_path = next((sm.pending_file for sm in store.all() if sm.pending_file and Path(sm.pending_file).name == item.file), None)
    if file_path is None:
        return "Answers saved."
    raw = read_file(file_path)
    fps = {i.segment: i.fingerprint for i in queue.items if i.file == item.file}
    mappings = {}
    for seg in raw.flight_segments:
        sm = store.load(fps.get(seg.index, ""))
        if sm is None:
            return f"No saved mapping for segment {seg.index}."
        mappings[seg.index] = sm.mapping
    v, rows, err = run_and_validate(raw, mappings)
    if v is None or not v.passed:
        return f"Still fails validation: {err or v.error_summary()}. Send the file to a person."
    for seg in raw.flight_segments:
        sm = store.load(fps[seg.index])
        store.approve(fps[seg.index], sm.source, seg, sm.mapping, by="support", file=item.file)
    out = LIVE_DIR / "imported"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{item.file}.json").write_text(json.dumps(rows, indent=1))
    return f"All answered. {item.file} passed validation: {v.rows_out} flights imported; the mapping is approved."


def save_answer(queue: HumanQueue, store: MappingStore, item: QueueItem, chosen: Candidate | None, text: str) -> str:
    queue.record_answer(item, chosen, text, by="support")
    sm = store.load(item.fingerprint)
    if sm is not None and chosen is not None and item.field:
        sm.mapping = apply_answer(sm.mapping, item.field, chosen)
        sm.answers.append(Answer(question=item.question, field=item.field, answer=text, by="support", at=item.answered_at or ""))
        store.save(sm)
    return finish_file(queue, store, item)


# ------------------------------------------------------------------- review queue


def review_screen() -> None:
    st.header("Review queue")
    sources = {"live imports": LIVE_DIR} | {p.name: p for p in run_dirs()}
    which = st.selectbox("Queue", list(sources), help="Live imports wait for you. Eval runs show what the simulated human answered.")
    qdir = sources[which]
    queue = HumanQueue(qdir / "queue.json")
    store = MappingStore(qdir / "mappings")
    pending = queue.pending()
    answered = [i for i in queue.items if i.status == "answered"]
    c1, c2 = st.columns(2)
    c1.metric("Waiting", len(pending))
    c2.metric("Answered", len(answered))
    if msg := st.session_state.pop("review_msg", None):
        st.success(msg)
    if not pending:
        st.info("No questions are waiting." + (" Import a file with `uv run python -m logbook.pipeline <file> --source <app>`." if which == "live imports" else ""))
        if answered:
            st.subheader("Answered")
            st.dataframe(pd.DataFrame([{"file": i.file, "field": i.field, "question": i.question, "answer": i.answer, "by": i.answered_by} for i in answered]), hide_index=True)
        return
    item = pending[0]
    st.subheader(f"{item.file} · segment {item.segment} · field `{item.field}`")
    st.markdown(f"**{item.question}**")
    st.warning(f"Why the system is unsure: {item.why_unsure}")
    ev = item.evidence
    cur = ev.get("current_mapping")
    left, right = st.columns(2)
    with left:
        st.caption("The mapper's current choice")
        if cur:
            st.code(f"column: {cur.get('source_column')}\nsteps:  {steps_text([StepCall.model_validate(s) for s in cur['steps']])}\nconfidence: {cur.get('confidence')}")
        for p in ev.get("column_profiles", []):
            st.caption(f"Profile of column '{p['name']}'")
            st.json({k: p[k] for k in ("inferred_type", "shapes", "blank_share", "distinct", "min", "max", "notes")}, expanded=False)
    with right:
        sm = store.load(item.fingerprint)
        path = sm.pending_file if sm else None
        if path and Path(path).exists():
            raw = read_file(path)
            seg = next(s for s in raw.segments if s.index == item.segment)
            cols = sorted({c.source_column for c in item.candidates if c.source_column} | ({cur["source_column"]} if cur and cur.get("source_column") else set()))
            if cols:
                st.caption("Sample values (first 12 rows)")
                st.dataframe(pd.DataFrame({c: column_values(seg, c)[:12] for c in cols if c in seg.columns}), hide_index=True)
    st.markdown("#### Pick an answer")
    for k, cand in enumerate(item.candidates):
        label = f"{cand.label}: {cand.source_column or '—'} · {steps_text(cand.steps)}"
        if st.button(label, key=f"cand{k}", use_container_width=True):
            st.session_state["review_msg"] = save_answer(queue, store, item, cand, f"candidate: {cand.label}")
            st.rerun()
    with st.expander("Other answer (free text)"):
        columns = sm.columns if sm else []
        col = st.selectbox("Source column", ["(none)"] + columns, key="ft_col")
        step = st.selectbox("Step", [s.value for s in StepName], key="ft_step")
        fmt = st.text_input("Date format (parse_date)", "%m/%d/%Y", key="ft_fmt")
        unit = st.selectbox("Unit (parse_duration)", [u.value for u in DurationUnit], key="ft_unit")
        sep = st.text_input("Separator (split)", "-", key="ft_sep")
        part = st.number_input("Part (split)", value=0, step=1, key="ft_part")
        pattern = st.selectbox("Pattern", [p.value for p in PatternName], key="ft_pat")
        value = st.text_input("Constant value", "", key="ft_val")
        add_fix = st.checkbox("Then fix_airport_code", value=item.field in ("from_airport", "to_airport"), key="ft_fix")
        note = st.text_area("Note for the team", key="ft_note")
        if st.button("Save this answer", key="ft_save"):
            sname = StepName(step)
            params = StepParams(
                format=fmt if sname == StepName.parse_date else None,
                unit=DurationUnit(unit) if sname == StepName.parse_duration else None,
                separator=sep if sname == StepName.split else None,
                part=int(part) if sname == StepName.split else None,
                pattern=PatternName(pattern) if sname in (StepName.parse_landings, StepName.extract_from_remarks) else None,
                value=value if sname == StepName.constant else None,
            )
            steps = [StepCall(step=sname, params=params)] + ([StepCall(step=StepName.fix_airport_code)] if add_fix else [])
            cand = Candidate(label="support answer", source_column=None if col == "(none)" else col, steps=steps)
            st.session_state["review_msg"] = save_answer(queue, store, item, cand, f"free text: {note or steps_text(steps)}")
            st.rerun()


# ------------------------------------------------------------------- dashboard


def dashboard_screen() -> None:
    st.header("Dashboard")
    dirs = run_dirs()
    if not dirs:
        st.info("No runs yet. Run `uv run python -m logbook.evals --split dev --config baseline`.")
        return
    names = [d.name for d in dirs]
    default = names.index("test_best") if "test_best" in names else 0
    pick = st.selectbox("Run", names, index=default)
    m = json.loads((RUNS_DIR / pick / "metrics.json").read_text())
    h = m["headline"]
    st.caption(f"{h['files']} files · config {m['config']['name']} · model {m['config'].get('model') or 'none'}")
    st.markdown("#### Targets (from the brief)")

    def fmt(metric: str, val: Any) -> str:
        if val is None:
            return "n/a"
        if metric in ("no_touch_rate", "min_field_accuracy", "share_within_10_min"):
            return f"{val:.1%}"
        if "cost" in metric:
            return f"${val:.4f}"
        return f"{val}"

    st.table(pd.DataFrame([
        {"Target": t["target"], "Threshold": t["threshold"].replace(">=", "≥").replace("<=", "≤"), "Result": fmt(t["metric"], t["result"]),
         "Status": "✅ met" if t["met"] else "❌ missed"}
        for t in m["targets"]
    ]).set_index("Target"))
    st.markdown("#### All metrics")
    st.table(pd.DataFrame([{"metric": k, "value": "n/a" if v is None else str(v)} for k, v in h.items()]).set_index("metric"))
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Per field")
        pf = pd.DataFrame([{"field": f, "accuracy": v} for f, v in m["per_field"].items()])
        st.dataframe(pf.style.map(lambda v: "background-color: #f8d7da" if isinstance(v, float) and v < 0.99 else "", subset=["accuracy"]), hide_index=True, use_container_width=True)
    with c2:
        st.markdown("#### Per source")
        st.dataframe(pd.DataFrame(m["per_source"]).T, use_container_width=True)
        st.markdown("#### Per trap")
        st.dataframe(pd.DataFrame(m["per_trap"]).T, use_container_width=True)
    st.markdown("#### Cost")
    runs = []
    for d in dirs:
        mm = json.loads((d / "metrics.json").read_text())
        runs.append({"run": d.name, "model cost per import ($)": mm["headline"]["model_cost_per_import"],
                     "human cost per import ($)": round(mm["headline"]["human_minutes_per_import"] * 36 / 60, 4)})
    st.bar_chart(pd.DataFrame(runs).set_index("run"))
    if COST_LOG.exists():
        log = pd.DataFrame([json.loads(x) for x in COST_LOG.read_text().splitlines() if x.strip()])
        log["cumulative spend ($)"] = log["cost_usd"].cumsum()
        st.caption(f"Real API spend so far: ${total_spend():.4f} (budget $5.00)")
        st.line_chart(log[["cumulative spend ($)"]])
    st.markdown("#### Files")
    st.dataframe(pd.DataFrame(m["files"]), hide_index=True, use_container_width=True)


# ------------------------------------------------------------------- file inspector


def inspector_screen() -> None:
    st.header("File inspector")
    dirs = run_dirs()
    if not dirs:
        st.info("No runs yet.")
        return
    names = [d.name for d in dirs]
    pick = st.selectbox("Run", names, index=names.index("test_best") if "test_best" in names else 0, key="insp_run")
    split = pick.split("_")[0]
    files = [m["file"] for m in list_files(split)]
    fname = st.selectbox("File", files)
    meta = next(m for m in list_files(split) if m["file"] == fname)
    o = FileOutcome.model_validate_json((RUNS_DIR / pick / "files" / f"{fname}.json").read_text())
    st.caption(f"source {meta['source']} · traps {', '.join(meta['traps'])} · status **{o.status}** · {o.human_minutes:.0f} human minutes · ${o.model_cost_usd:.4f}")
    st.write(" → ".join(o.route))
    tab_raw, tab_map, tab_out, tab_trace = st.tabs(["Raw file", "Mapping", "Output vs truth", "Agent trace"])
    with tab_raw:
        path = Path(meta["path"])
        if path.suffix == ".xlsx":
            st.dataframe(pd.read_excel(path, header=None, dtype=str).head(200), use_container_width=True)
        else:
            raw_text = path.read_bytes().decode(meta["encoding"] if meta["encoding"] not in ("xlsx",) else "utf-8", errors="replace")
            st.code("\n".join(raw_text.splitlines()[:200]), language=None)
    with tab_map:
        for si, mp in o.mappings.items():
            st.markdown(f"**Segment {si}** · fingerprint `{o.fingerprints.get(si, '')}`")
            st.dataframe(mapping_table(mp), hide_index=True, use_container_width=True)
            st.caption("Row steps: " + ", ".join(r.step.value for r in mp.row_steps))
    with tab_out:
        truth = load_truth(split, fname)
        before = st.toggle("Show the automatic output (before any person touched the file)", value=False)
        out_rows = o.auto_rows if before else o.final_rows
        pairs, missing, extra = match_rows(out_rows, truth)
        st.caption(f"{len(pairs)} matched · {len(missing)} missing · {len(extra)} extra" + (" · manual file: output is the person's work" if o.status == "manual" else ""))
        by_truth = {ti: oi for oi, ti in pairs}
        table = []
        wrong: list[tuple[int, str]] = []
        for ti, t in enumerate(truth):
            oi = by_truth.get(ti)
            got = out_rows[oi] if oi is not None else {}
            r = {}
            for f in FIELDS:
                r[f] = got.get(f) if oi is not None else None
                r[f"{f} (truth)"] = t[f]
                if oi is None or not values_equal(f, got.get(f), t[f]):
                    wrong.append((ti, f))
            table.append(r)
        df = pd.DataFrame(table)
        only_wrong = st.checkbox("Only rows with a wrong cell", value=bool(wrong))
        rows_wrong = sorted({ti for ti, _ in wrong})
        view = df.loc[rows_wrong] if only_wrong and rows_wrong else df
        wrong_set = set(wrong)

        def color(data: pd.DataFrame) -> pd.DataFrame:
            styles = pd.DataFrame("", index=data.index, columns=data.columns)
            for ti in data.index:
                for f in FIELDS:
                    if (ti, f) in wrong_set:
                        styles.loc[ti, f] = "background-color: #f8d7da"
            return styles

        st.dataframe(view.head(500).style.apply(color, axis=None), use_container_width=True)
        if extra:
            st.markdown("Extra output rows (not in the truth)")
            st.dataframe(pd.DataFrame([out_rows[i] for i in extra]), use_container_width=True)
    with tab_trace:
        traces = sorted((RUNS_DIR / pick / "traces").glob(f"{fname}.seg*.jsonl")) if (RUNS_DIR / pick / "traces").exists() else []
        if not traces:
            st.info("This file did not reach the agent loop.")
        for tp in traces:
            st.markdown(f"**{tp.name}**")
            events = [json.loads(x) for x in tp.read_text().splitlines() if x.strip()]
            rows = []
            for e in events:
                rows.append({"step": e.get("step"), "event": e.get("event"), "tool": e.get("tool"),
                             "input": json.dumps(e.get("input"))[:300] if e.get("input") else "",
                             "output": json.dumps(e.get("output"))[:300] if e.get("output") else (e.get("text") or e.get("status") or ""),
                             "tokens": json.dumps(e.get("tokens")) if e.get("tokens") else "",
                             "cost_usd": e.get("cost_usd"), "seconds": e.get("latency_s") or e.get("seconds")})
            st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


SCREENS = {"Review queue": review_screen, "Dashboard": dashboard_screen, "File inspector": inspector_screen}
choice = st.sidebar.radio("Screen", list(SCREENS))
st.sidebar.caption(f"API spend so far: ${total_spend():.4f} of $5.00")
SCREENS[choice]()
