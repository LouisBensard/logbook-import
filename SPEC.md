# Logbook Import · Build spec

A mini "Ode with Anthropic" engagement, built end to end by Claude Code with no input from me. It turns messy pilot-logbook exports into one clean logbook, the way an Ode team would for a client: scope it, measure it, build the simplest system that hits the target, prove it on held-out data, and hand it off.

## 1. Working rules for Claude Code

- Build everything in this spec without asking me anything. When a choice comes up, make a sensible decision and record it in `DECISIONS.md` (one line of context, the decision, the reason).
- Work in small steps, with a git commit after each one and a clear message.
- Run every script and test yourself, and fix failures before moving on.
- **The model never writes code that runs on the data.** It only fills in mappings and answers from fixed schemas.
- Keep total Claude API spend under $5. Cache every model call to disk (keyed by a hash of the request), so re-runs cost nothing.
- Read the Anthropic API key from `.env` (`ANTHROPIC_API_KEY`). Never commit it, and add `.env` to `.gitignore`.
- Check the current Anthropic docs for the exact syntax of structured outputs, strict tool use and the Message Batches API, and use them as documented.

## 2. The client brief (fictional)

Write this into `brief.md` as the first file.

- **Client:** SkyLog, a flight-training app.
- **Problem:** new students bring logbooks exported from other apps or typed into spreadsheets. A 3-person support team cleans each one by hand before importing it.
- **Today:**
  - 400 new students a month, about 20 minutes of support time each: about 133 hours a month.
  - At $36 an hour, that's about $12 per import and $4,800 a month.
  - Imports take 2–3 days. About 1 in 10 students who wait more than 2 days stop using the app.
- **Target, measured on the held-out test set:**
  - At least 80% of imports with no human touch.
  - At least 99% accuracy per field.
  - Average human time of 2 minutes or less per import.
  - Model cost of $0.25 or less per import.
  - 95% of imports finished within 10 minutes, not counting time waiting for a person.
- **Constraints:**
  - Logbooks contain personal data (names in remarks, tail numbers). The model sees only column profiles and a masked sample, never full files.
  - The support team must be able to read and approve any mapping.
- **Risks to name:** formats never seen before, exports that change format partway through, wrong but confident mappings, and silent errors in hours that would affect a pilot's legal record.

## 3. Repo layout

```
logbook-import/
  brief.md  SPEC.md  DECISIONS.md  RESULTS.md  RUNBOOK.md  README.md
  pyproject.toml  .env.example  .gitignore
  samples/                  # optional real exports from me; never used in evals
  data/
    generated/dev/          # 25 files + ground truth
    generated/test/         # 15 files + ground truth, held out until the final run
  src/logbook/
    schema.py               # target schema and normalization
    generate.py             # synthetic export generator
    read.py                 # reading and profiling files
    fingerprint.py          # layout fingerprints and saved mappings
    steps.py                # the fixed menu of mapping steps
    baseline.py             # rules-only mapper
    mapper.py               # Claude mapper (structured outputs)
    runner.py               # applies a mapping to every row
    validate.py             # file, column and row checks
    agent.py                # agent loop for hard files
    queue.py                # human question queue
    costs.py                # token and dollar accounting
    evals.py                # scoring and reports
  app/streamlit_app.py      # review screen and dashboard
  tests/                    # pytest
  runs/                     # traces, eval outputs, cost logs
```

Stack: Python 3.12, uv, anthropic, pydantic, pandas, streamlit, pytest.

## 4. Target schema

One row per flight. Normalize before comparing: hours to one decimal, dates as ISO, airport codes uppercase ICAO, tail numbers uppercase.

| Field | Type | Rule |
|---|---|---|
| date | date | Between 1970-01-01 and today |
| aircraft_type | string | For example C172, PA28, SR22 |
| tail_number | string | US format: N followed by 1–5 letters or digits |
| from_airport | string | 4-letter ICAO code |
| to_airport | string | 4-letter ICAO code |
| total_time | hours | Between 0.1 and 15.0 |
| pic | hours | Between 0 and total_time |
| dual_received | hours | Between 0 and total_time |
| solo | hours | Between 0 and total_time |
| cross_country | hours | Between 0 and total_time |
| night | hours | Between 0 and total_time |
| actual_instrument | hours | Between 0 and total_time |
| simulated_instrument | hours | Between 0 and total_time |
| day_landings | int | 0 or more |
| night_landings | int | 0 or more |
| approaches | int | 0 or more |
| remarks | string | Free text |

**Cross-field rules:**
- pic + dual_received ≤ total_time + 0.1.
- day_landings + night_landings ≥ 1 when total_time > 0.
- night_landings = 0 when night = 0.

## 5. The synthetic data

`generate.py` creates clean flights first, then exports them in each source's style with traps applied. The clean flights are the ground truth.

- **Seed:** fixed (42), so every run is reproducible.
- **Files:** 40 in total, 25 for dev and 15 for test. Each file holds one student's logbook of 20–400 flights.
- **Realism:**
  - About 60 real US airports, by ICAO code.
  - Aircraft: C152, C172, PA28, DA40, SR22, BE36.
  - Plausible hours, landings and night flights. Training-heavy logbooks: lots of dual early, then solo and PIC.
  - Names of instructors and students only in remarks, all fake.
- **Six export sources:**
  1. **ForeFlight:** CSV with a separate Aircraft table and Flights table in the same file.
  2. **LogTen:** a tab-separated `.txt` export.
  3. **MyFlightbook:** CSV.
  4. **Garmin Pilot:** CSV.
  5. **ZuluLog:** CSV.
  6. **A hand-typed spreadsheet** from a paper logbook: `.xlsx` or `.csv`.
  - If `samples/` holds a real export for a source, copy its exact column names and formats. Otherwise invent realistic ones and record them in `DECISIONS.md`.
- **Traps:** each appears in at least 3 dev files and 2 test files. Some files combine several.
  - hh:mm hours instead of decimal (1:30 vs 1.5), and an ambiguous "1.30".
  - Day-first dates.
  - Two exports appended, with the date format changing partway through.
  - A file with no header row.
  - The route in one column ("KSFO-KOAK"), or buried in remarks.
  - Landings as "2/1" (day/night).
  - A totals row at the bottom.
  - Two header rows.
  - Blank rows.
  - Duplicate flights.
  - Airport-code typos ("KSF0" with a zero).
  - A header with units in it ("Night (hrs)").
  - Extra columns that map to nothing (custom fields).
- **Ground truth:** for each file, `*.truth.csv` holds the clean flights, after removing duplicates and fixing typos. `*.meta.json` lists the source and the traps applied.

## 6. The pipeline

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

1. **Read and profile (plain code):**
   - Detect the encoding, the delimiter and the header rows.
   - Split files with two tables or two appended exports into segments. Use repeated header rows, plus format changes found by profiling in windows of 50 rows.
   - Profile each column: inferred type, value shapes (like `dd/dd/dddd` or `d:dd`), share of blanks, distinct count, min and max, and 5 example values.
2. **Fingerprint:**
   - Hash the source, the column count and the header names, or the value shapes when there's no header.
   - If an approved mapping exists for that fingerprint, reuse it with no model call.
3. **The fixed menu of steps** (`steps.py`, each unit-tested):
   - `rename`
   - `parse_date(format)`
   - `parse_duration(unit: decimal|hhmm)`
   - `split(separator, part)`
   - `parse_landings(pattern)`
   - `extract_from_remarks(pattern_name)`, using a named, tested regex
   - `fix_airport_code`, which checks against the known airport list
   - `constant(value)`
   - `skip`
   - **Row-level steps:** `drop_totals_row`, `drop_blank_rows`, `dedupe(keys)`
4. **Baseline mapper:** rules only. It matches header names with a synonym table, guesses formats from the profiles, and assigns no confidence.
5. **Claude mapper:**
   - **Input:** the target schema with its rules, the column profiles, and a masked 30-row sample.
     - Remarks are replaced with fake text of the same length.
     - Tail numbers are swapped for fake ones in the same format.
   - **Output:** structured output matching a pydantic schema.
     - One entry per target field: source column, step, parameters, and confidence from 0 to 1.
     - The row-level steps to apply.
     - A list of questions for a person.
     - The step names are an enum of the menu.
   - Run the same files with `claude-haiku-5-5` and `claude-sonnet-5-5`.
6. **Runner:** applies the mapping to every row by looking up steps in the menu. An unknown step raises an error.
7. **Validators:**
   - The field and cross-field rules from section 4.
   - Rows in = rows out + rows dropped, with a reason for each drop.
   - A file fails if more than 2% of its rows break a rule.
8. **Retry:** if validation fails, send the errors back to the mapper once. If it fails again, the file goes to the agent loop.
9. **Routing:**
   - Every field has confidence ≥ 0.9 and validation passes → import automatically.
   - Otherwise, the questions go to the human queue.

## 7. The agent loop for hard files

- **Tools,** defined with strict tool use:
  - `profile_column(column, row_start, row_end)`
  - `show_rows(start, n)`, which returns masked rows
  - `try_mapping(mapping)`, which returns the dry-run results and validator errors on a 200-row slice
  - `ask_human(question, evidence)`
  - `submit_mapping(mapping)`
- **Limits:** at most 8 steps, at most $0.10 per file, and a 120-second wall clock. If it hits a limit, the file goes to the human queue with its best mapping attached.
- **Tracing:** every step goes to `runs/traces/<file>.jsonl` with the tool, the input, the output, tokens, cost and time.
- **Replay eval:** re-run the loop on every file that reached it, and score it.

## 8. The simulated human

Evals must run with nobody present, so a simulated person answers queue questions using the ground truth.

- Each question answered costs 1 human minute.
- A file sent whole to a person costs 20 minutes and counts as handled manually. Score it as 100% accurate, but not as no-touch.
- Answers are saved to that layout's saved mapping, as in production.

## 9. Evals and metrics

- **Matching rows:** pair output rows with ground-truth rows on (date, tail_number, total_time), with a tolerance of 0.1 hours. Report missing and extra rows.
- **Metrics, reported per run, per source and per trap:**
  - Accuracy per field (correct cells ÷ cells).
  - Perfect-file rate.
  - No-touch rate.
  - Routing: precision and recall of "sent to a person", against "the automatic output would have had an error."
  - Human minutes per import.
  - Model cost per import, from the real token counts × the price table in `costs.py`.
  - Time per import: p50 and p95.
- **Runs to compare on dev:**
  1. Baseline.
  2. Claude mapper with Haiku.
  3. Claude mapper with Sonnet.
  4. The best mapper plus the agent loop.
  5. The same as 4, through the Message Batches API, for cost.
- **Final run:** pick the best configuration on dev, then run it once on the held-out test set. Those are the numbers that count. Never tune on test.
- **Prices for `costs.py`** (per million tokens):
  - Haiku 5.5: $0.10 in, $0.50 out.
  - Sonnet 5.5: $2 in, $10 out.
  - Batch API: half those prices.

## 10. The Streamlit app

- **Review queue:** one question per screen, with the evidence (the column profile, sample values, and why the system is unsure). Buttons for each candidate answer, plus a free-text option. Each answer is saved to the saved mapping.
- **Dashboard:**
  - Each metric in section 9 against its target.
  - A per-field table.
  - A per-source and per-trap breakdown.
  - A cost chart.
- **File inspector:** pick any file and see the raw file, the mapping used, the output next to the ground truth with wrong cells highlighted, and the agent trace if there is one.

## 11. Engineering standards

- Type hints everywhere, and pydantic for every model input and output.
- pytest covers each menu step, each validator, the profiler on every trap, and the runner rejecting unknown steps.
- Run with one command each:
  - `uv run python -m logbook.generate`
  - `uv run python -m logbook.evals --split dev --config <name>`
  - `uv run python -m logbook.evals --split test --config best`
  - `uv run streamlit run app/streamlit_app.py`

## 12. Hand-off documents

- **`README.md`:** what it does, how to run it in 5 commands, and a picture of the pipeline.
- **`RUNBOOK.md`:**
  - How support uses the review queue.
  - How to add a new export source.
  - How to add a step to the menu, with a test.
  - What to do when a client's import fails.
- **`RESULTS.md`:**
  - **The target table:** each target from the brief, the result on the test set, and met or missed.
  - **The run comparison on dev,** with cost per import.
  - **The cost math,** step by step. Model cost per import, human minutes per import, and the monthly total against today's $4,800 and 133 hours.
  - **Failure analysis:** the 10 worst files and the 10 most common wrong fields, each with the cause and the fix you'd make next.
  - **What I'd do in the next 4 weeks** if this were a real engagement.
- **`DECISIONS.md`:** every decision made during the build.

## 13. Done when

- [ ] `brief.md` written.
- [ ] Generator produces 40 files with ground truth and meta, and every trap appears in both splits.
- [ ] All tests pass.
- [ ] Runs 1–5 completed on dev, and the final run completed on test.
- [ ] The Streamlit app runs, with all three screens working.
- [ ] `RESULTS.md`, `RUNBOOK.md`, `README.md` and `DECISIONS.md` written.
- [ ] Total API spend under $5, shown in `RESULTS.md`.
- [ ] Every step committed to git.
