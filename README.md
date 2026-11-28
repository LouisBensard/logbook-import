# Logbook Import

Turns messy pilot-logbook exports (ForeFlight, LogTen, MyFlightbook, Garmin Pilot, ZuluLog and
hand-typed spreadsheets) into one clean logbook in SkyLog's schema. It is built for SkyLog's
support team: most files import with no person, and the rest come to them as short questions.

- Plain code reads each file, splits it into segments and profiles every column.
- A known layout reuses its approved mapping with no model call.
- A new layout is mapped by Claude. Claude sees only column profiles and a masked 30-row sample,
  and it only fills in a mapping from a fixed menu of tested steps. It never writes code.
- Every row is checked against the schema rules. Bad rows go to quarantine with a reason.
- Unsure fields become questions in a review queue. Each answer is saved to the layout's mapping.

**Live app: [louisbensard.com/logbook-import](https://louisbensard.com/logbook-import/)**

<p align="center"><img src="docs/pipeline.gif" width="100%" alt="Ten logbook files moving through the pipeline diagram: Claude mapper, saved mapping, retry, agent harness, human queue and import, with the file count and model cost at each node"></p>

Results on the held-out test set, the cost math and the failure analysis are in [RESULTS.md](RESULTS.md).
Every build decision is in [DECISIONS.md](DECISIONS.md). Support procedures are in [RUNBOOK.md](RUNBOOK.md).

## Run it in 5 commands

```bash
uv sync
```

```bash
uv run python -m logbook.generate
```

```bash
uv run pytest
```

```bash
uv run python -m logbook.evals --split dev --config haiku
```

```bash
uv run python -m logbook.server
```

The last command starts the web app at http://127.0.0.1:8000. It is self-hosted: FastAPI serves a
plain HTML/CSS/JS front end, with no build step. Five tabs follow the engagement:

1. **Engagement**: the brief, the core questions with their answers, criteria, requirements, risks, decisions.
2. **Data**: the 6 sources, 13 traps, and any file as the pipeline sees it, raw against masked.
3. **Pipeline**: run 1 file, the first N or all of them, with any configuration, and watch each file move
   through the diagram (rules, Claude, retry, agent harness, queue), with the cost of every call.
4. **Evals**: today's manual process against the AI system on every metric, the design comparison,
   routing, the dev-to-test gap, failures, how to measure after launch, and the conclusion.
5. **Hand-off**: the recommendation, the next 4 weeks, and how support runs it.

Runs started in the app replay model calls from the cache ($0). Live API calls are locked: the server
refuses them unless you start it with `uv run python -m logbook.server --allow-live`. Only then does the
"Allow live API calls" checkbox appear, and the $4.50 budget stop still applies. Never host the app with that flag on.

The hosted copy has no server. `uv run python -m logbook.static_site --out dist` writes every API answer
as a JSON file and records every run the Pipeline tab can start (from the cache, no network) for replay
in the browser. Copy `dist/` to any static host; the live site is that folder in the
`louisbensard.github.io` repo, under `logbook-import/`.

Model calls need `ANTHROPIC_API_KEY` in `.env` (see `.env.example`). Every call is cached in
`runs/cache/`, so re-running a committed run costs nothing. Other commands:

- `uv run python -m logbook.evals --split dev --config <baseline|haiku|sonnet|haiku_agent|haiku_agent_batch|sonnet_agent|sonnet_agent_batch>`
- `uv run python -m logbook.evals --compare` (dev run table) and `--select-best`
- `uv run python -m logbook.evals --split test --config best` (held-out set, runs once)
- `uv run python -m logbook.agent --replay runs/dev_<config>` (agent replay eval)
- `uv run python -m logbook.pipeline <file> --source <app>` (live import; questions wait in `runs/live/queue.json`)

## The pipeline

```mermaid
flowchart LR
    F[file] --> R[read + profile<br/>encoding, delimiter, headers,<br/>segments, column profiles]
    R --> K{known layout?<br/>fingerprint}
    K -- yes --> S[apply saved mapping]
    K -- no --> M[baseline or Claude mapper<br/>masked profiles + sample<br/>structured output]
    M --> C{validate}
    C -- fails: retry once with errors --> M
    C -- fails twice --> A[agent loop<br/>strict tools, 8 steps,<br/>$0.10, 120 s]
    S --> RU[runner<br/>fixed step menu]
    C -- passes --> RU
    A --> RU
    RU --> V[validate<br/>row, column, file checks]
    V -- all fields ≥ 0.9 and valid --> I[import]
    V -- bad rows --> Q[quarantine]
    V -- unsure --> H[human queue]
    A -- unsure --> H
    H -- answer saved --> SM[saved mapping]
    SM --> S
```

The same flow as text:

```
file → read + profile → known layout? ─ yes ─→ apply saved mapping ─┐
                              │                                      │
                              no → baseline or Claude mapper → check │
                                          │ fails twice              │
                                          ▼                          ▼
                                     agent loop ──────────────→ runner → validate → import
                                          │ unsure                              │ bad rows
                                          ▼                                     ▼
                                    human queue ── answer saved ──→ saved mapping   quarantine
```

## Layout

```
brief.md  SPEC.md  DECISIONS.md  RESULTS.md  RUNBOOK.md  README.md
src/logbook/   schema, generate, read, fingerprint, steps, baseline, mapper, llm, runner,
               validate, agent, queue, pipeline, costs, evals, server, static_site
web/                   the self-hosted web app (HTML, CSS, JS; served by src/logbook/server.py)
docs/pipeline.gif      the README animation, recorded from the static copy
data/generated/        25 dev and 15 test files with *.truth.csv and *.meta.json
runs/                  eval runs, traces, saved mappings, queue, cost log, model-call cache
tests/                 pytest
```
