# Decisions

Each line: context → decision → reason.

## Setup

- The spec folder had no `logbook-import/` → I made it in `~/Developer/logbook-import` and copied `SPEC.md` into it → the spec layout puts SPEC.md in the repo.
- `uv` was already in `~/.local/bin`, not on PATH → I call it with an explicit PATH and do not edit shell files → editing shell config is outside the task.
- The API key: no `.env` and no environment variable at the start → I built and tested everything offline first, then asked once for the key → the user's rules say to ask for keys and never to read `.env` myself. The code loads `.env` with python-dotenv; I never printed or read the value.
- Installed SDK is `anthropic` 2.14.0 → I use `messages.create` with `output_config.format` (JSON schema) for structured outputs, `strict: true` on every agent tool, and `messages.batches` for the Message Batches API, as the current docs show → the spec asks for the documented syntax.
- Generated data files are stored byte for byte (`.gitattributes`: `data/** -text`) → git would otherwise rewrite CRLF line ends and change the files.
- Added `src/logbook/llm.py` (cached client) and `src/logbook/pipeline.py` (the per-file flow) beyond the spec layout → both are shared by the mapper, the agent and the evals; putting them in `mapper.py` or `evals.py` would create import cycles.

## Synthetic data

- No files in `samples/` → I invented column names and formats for all six sources (below) → the spec says to invent and record them when there are no samples.
- ForeFlight: CSV, UTF-8, a title row, an "Aircraft Table" (AircraftID, TypeCode, Year, Make, Model, Category, Class, GearType, EngineType) and a "Flights Table" (Date `%Y-%m-%d`, AircraftID, From, To, Route, TimeOut, TimeIn, TotalTime, PIC, SIC, Night, Solo, CrossCountry, ActualInstrument, SimulatedInstrument, DualGiven, DualReceived, DayTakeoffs, DayLandingsFullStop, NightTakeoffs, NightLandingsFullStop, AllLandings, Approaches, InstructorName, PilotComments). Rows padded to the same width, zeros left blank → close to the real ForeFlight import format.
- LogTen: tab-separated `.txt` in UTF-16, Date `%m/%d/%Y`, "Aircraft ID", "Aircraft Type", "From", "To", "Total Time", "PIC", "Dual Received", "Solo", "Cross Country", "Night", "Actual Instrument", "Simulated Instrument", "Day Landings", "Night Landings", "Approaches", "Remarks" → UTF-16 tests encoding detection.
- MyFlightbook: CSV, Date `%-m/%-d/%Y`, the route always in one "Route" column with spaces ("KSFO KOAK"), a total "Landings" column plus "FS Day Landings" / "FS Night Landings", unused "Hold", "Ground Simulator", "CFI", "SIC" columns → MyFlightbook really keeps the route in one column; the total-landings column is a trap for header matching.
- Garmin Pilot: CSV, "Flight Date" as `%Y-%m-%d %H:%M`, "Tail", "Make/Model", "Origin", "Destination", "Total", "Pilot In Command", "Dual Rcvd", "Solo", "XC", "Night", "Actual IMC", "Simulated IMC", "Landings Day", "Landings Night", "Approach Count", "Notes" → a date with a time part.
- ZuluLog: semicolon CSV, lower-case short names (date, tail, type, dep, arr, total, pic, dual_rcvd, solo, xc, night, imc, hood, ldg_day, ldg_night, apps, notes), Date `%m/%d/%Y` → tests delimiter detection and terse headers.
- Hand-typed: paper-logbook columns in capitals ("DATE", "AIRCRAFT MAKE & MODEL", "AIRCRAFT IDENT", "FROM", "TO", "NR INST APP", "REMARKS, PROCEDURES, MANEUVERS", ...), `.xlsx` (real Excel dates and numbers) or `.csv` in cp1252, 2-digit years, some 3-letter FAA codes ("SFO"), "C-172" style types, lower-case tails, zeros blank → how people type logbooks.
- Hours are whole tenths in the truth → every value has an exact h:mm form (6-minute steps), so the hh:mm trap has one right answer.
- The ambiguous "1.30": the hh:mm trap has two variants: colons with 10% written as "1.30", or every value written as "h.mm" → the second is the silent-error case from the brief (it looks like decimal hours). I added the all-dots variant after the first baseline run because my first version only had the 10% case; the spec asks for the ambiguous "1.30" explicitly.
- In an h:mm column, "1.3" means 1:30 → Excel drops the trailing zero of a typed "1.30".
- Route trap: "in one column" (`KSFO-KOAK`) or "buried in remarks" (`KSFO-KOAK ...` or `Route KSFO-KOAK. ...`, with no From/To columns) → both forms the spec names. When the route is in the remarks, the truth remarks keep that text → it is what the pilot wrote.
- Truth: duplicates, typos and the second copy of overlapping appended rows are never in `*.truth.csv` → the truth is the clean logbook.
- (date, tail, total_time) is unique in every truth file → the evals match rows on it.
- Each trap is planned into 4 dev and 3 test files (spec minimum: 3 and 2); MyFlightbook files also count for the route trap → margin above the minimum. `no_header` never goes with `two_header_rows`, `units_in_header` or ForeFlight → they contradict.
- Generated with a fixed clock (2026-11-28) and seed 42 → re-runs give identical bytes.

## Reading and profiling

- ForeFlight's Aircraft table is joined into the flights segment as `Aircraft.<column>` by plain code → the menu has no join step, and the join is a reading task, not a mapping choice.
- A table title row, a header-like row after data, or a value-format change in a column (windows of 50 rows, ≥80% one format in each window) starts a new segment → the spec's segment rules. Only formats with a separator (`/ - . :`) count, so tail numbers and text do not cause false splits.
- Stacked header rows are combined as "Group / Name", with group labels filled forward → keeps both parts readable for a person.
- Shapes use `d` for digits, `A`/`a` for letters, `text` for free text → like the spec's `dd/dd/dddd` and `d:dd`.
- The declared source comes from the upload (in the evals, from `meta.json`) → SkyLog's upload form asks which app the export came from; the fingerprint needs it.
- Masking: tail numbers become fake ones of the same shape (same real tail → same fake tail in a file); in free text every word is replaced by fake letters of the same length, except aviation words, airport codes, routes and numbers → the model needs routes in remarks to choose `extract_from_remarks`, and names must never reach it. Profile examples are masked too.
- I ran the reader once over the test files to check segment counts → a smoke test of reading, with no scoring; nothing was tuned on test.

## Mapping and steps

- A field mapping is a short chain of steps (for example `split` then `fix_airport_code`) instead of one step → a route with a typo needs both; every step is still from the fixed menu.
- `parse_landings(pattern)` patterns are `integer`, `day_of_day_night`, `night_of_day_night`; `extract_from_remarks` patterns are `route_from`, `route_to`, `approach_count` → named and tested regexes, readable by support.
- Blank hours and counts mean 0 → logbooks leave zero cells empty.
- Aircraft types are normalized by removing spaces and dashes ("C-172" → "C172") → part of the schema normalization, not a model choice.
- `fix_airport_code` adds K to 3-letter codes and tries digit-for-letter swaps (0→O, 1→I, 5→S, 8→B); it accepts the fix only when exactly one known airport matches → no guessing.
- Totals rows: a cell starting with "Total"/"Totals"/"Page total" and no date in the row → a remark like "Total landings practice" is not a totals row.
- Dedupe runs after mapping, across all segments of a file, on (date, tail, from, to, total) by default → duplicates in appended exports are written in two date formats.

## Pipeline and routing

- Fingerprint = source + column count + header names (or column types when there is no header) + the shape family of date columns → the same headers with a different date format must not reuse a mapping.
- A saved mapping that fails validation is dropped for that file and the file is mapped again → exports change format; a stale mapping must not import bad rows.
- Each eval run starts with an empty mapping store → runs are comparable, and test numbers do not reuse dev answers.
- The baseline has no confidence → it imports when validation passes and otherwise sends the file whole to a person (it cannot ask questions).
- The mapper retry is a new single request with the previous mapping and the validation errors → simpler than a chat, and it caches cleanly.
- For every field under 0.9 confidence that the model did not ask about, the pipeline adds a question with the model's choice as the candidate → the spec routes on every field.
- A file is "answered" when people answered questions and it then passed; "manual" when it still failed or there was nothing to ask (20 minutes).
- Human minutes for a file that ends manual = questions already answered + 20 → the person's time is spent either way.
- Time per import excludes all human time (waiting and working); human time is measured by its own metric → "not counting time waiting for a person". Cached calls count their original latency → re-runs report real times.
- Traces go to `runs/<run>/traces/<file>.seg<N>.jsonl` → one folder per run keeps runs apart (the spec's `runs/traces/<file>.jsonl`, scoped by run).

## Model calls

- Effort `low` on both models, `max_tokens` 16000 → mapping is a short, well-defined task; Haiku 5.5 thinks by default and thinking counts as output.
- No assistant prefill, no forced `tool_choice` → both return 400 on Sonnet 5.5; the agent uses `auto` with strict tools and a prompt that names the tools.
- The agent loop uses top-level `cache_control` (automatic prompt caching) → each turn re-sends the growing conversation; cache reads cost 0.1x.
- Prices in `costs.py` are the spec's; cache writes 1.25x and cache reads 0.1x input → the spec gives only input and output prices.
- The disk cache key includes the API mode (direct or batch) → run 5 must really go through the Batches API, not reuse run 4's answers.
- Batch mode sends the first mapper request of every new layout in one batch up front; later requests (retries) go as one-request batches; agent turns stay direct → an agent cannot wait minutes per turn inside a 120-second limit.
- A hard stop at $4.50 total spend in `costs.py` → keeps the $5 budget with margin.
- `ask_human` takes `field` and `candidates` besides `question` and `evidence` → the simulated human (and a real one) can then answer with one click.
- Agent cost and time limits count cached responses at their recorded cost and latency → a replay hits the same limits as the first run.
- Replay eval = run the loop again with the same inputs and the same simulated human; every turn comes from the cache, so it costs nothing and must match the trace.

## Evals

- "At least 99% accuracy per field" is checked on the lowest field, not the average → stricter, and closer to "per field".
- A file sent whole to a person scores as the truth (100%) but not no-touch → spec section 8.
- Routing precision and recall compare "sent to a person" with "the output before any person would not be perfect".
- `--split test` only runs with `--config best`, and only once (it refuses if the run exists) → never tune on test.
- The model-call cache (`runs/cache/`) is committed → it holds only masked requests and model answers, and it lets anyone re-run every eval for $0.
- After the first Haiku dev run, a file imported 8 duplicate flights: the mapper left out `dedupe`, and questions only cover fields → I added a file check that fails a file when imported rows repeat a flight → plain code catches it, and the retry tells the mapper to add `dedupe`. Found on dev, not test.
- The API rejected the first agent tools: strict tools allow at most 16 nullable/union parameters, and two copies of the full mapping schema made the grammar too large → tool schemas use plain strings (`""`/`"none"` = not used, turned back into nulls in code), and `submit_mapping` takes the number of a `try_mapping` attempt instead of a second copy of the mapping → every tool stays strict, and the agent can only submit a mapping it has dry-run. Probed with 4 tiny requests ($0.0005).
- An API error inside the agent loop ends the loop with status `error`; the file then goes to the human queue → one bad request must not crash a batch of imports.
- Run 4 (best mapper + agent) is `sonnet_agent`: Sonnet meets every target on dev, Haiku does not. On dev, Sonnet never failed validation twice, so no file reached the agent → I also ran `haiku_agent` (it costs cents) so the agent loop, its traces and the replay eval run on real files.
- The best-config rule picked `sonnet_agent_batch` (ties with direct Sonnet on quality, half the cost) → I kept the rule as written before the test run. In RESULTS I recommend the direct API for production: batch saves about $9 a month at 400 imports and adds about 2 minutes per import.
- The test set missed two targets (no-touch 60%, 2.73 human minutes) → I report them as missed and did not change anything after the test run. The fixes are listed as next steps in RESULTS.
- Failure analysis uses the automatic output (before any person) → final outputs were all perfect, so they hold no failures to analyse.
- The dashboard shows targets and headline metrics as plain tables, and the inspector can show the automatic output → a canvas grid cut the labels off in a narrow window, and wrong cells only exist before people answer.

## Web app (replaces Streamlit)

- The user did not want Streamlit (the spec named it) → a self-hosted FastAPI server (`src/logbook/server.py`) serving a plain HTML/CSS/JS front end (`web/`), styled after Watch It Think (dark surfaces, orange accent, Inter and JetBrains Mono) → same look as the user's other projects; no Node build step, and the API calls the same Python code as the evals.
- The app is structured like the engagement: Engagement → Data → Pipeline → Evals → Hand-off → the reader follows the order an Ode team works in.
- The pipeline and the agent emit events through an optional callback; the server streams them over server-sent events, and the front end animates one file at a time through an SVG diagram → shows where each file goes (saved mapping, rules, Claude, retry, agent, queue) and what each call cost, from the real pipeline, not a mock-up.
- Runs in the app replay from the disk cache. Live API calls are locked behind the server's `--allow-live` start flag; without it the server refuses them (403) and the page hides the checkbox. With it, they are still opt-in per run and count against the same $4.50 stop → the app has no login, so a web request must never be able to spend the owner's money; a hosted copy can only replay.
- "First N" runs the first N files in eval order → saved-mapping reuse matches the eval exactly, so every call is in the cache.
- Today's manual metrics: the brief's numbers plus labelled assumptions (field accuracy 99.2%, 18% of imports with a wrong cell, 20 students lost a month, 4-hour answer time) in `web/content/manual_baseline.json` → the user asked for made-up company metrics; each is marked "assumed" in the app.
- The support-facing review screen was removed with Streamlit → the new app is an explainer for readers; questions and answers show in the Pipeline log. A production review screen belongs in SkyLog's admin tool (RUNBOOK section 1).
- Static files are sent with `Cache-Control: no-cache` → with no build step there are no hashed file names, and browsers kept stale JS modules.
- The diagram had one "Mapper (rules or Claude)" node → it now has separate Rules and Claude mapper nodes, and each file's dot goes to the one it used; the Claude node names the model of the run → the reader sees which mapper handled each file.
- The app showed too much at once → each tab shows the essentials and folds the rest into "Details" panels. Evals reads in 5 numbered steps (the answer, against today, how the design was chosen, why two targets were missed, how to keep measuring) with method and evidence folded below; Engagement keeps the questions, constraints, risks and top 5 decisions; Data merges sources and traps into one block; Pipeline shows 5 tiles and a 7-column table; Hand-off keeps the recommendation, plan and commands → the reader gets the answer first and the evidence on demand.

## Hosting at louisbensard.com/logbook-import

- louisbensard.com is GitHub Pages, which serves only static files → `python -m logbook.static_site` builds a static copy: every API answer is a JSON file, and every run the Pipeline tab can start is recorded once from the cache (no network) and replayed in the browser at the chosen speed. No server, no API key, and no way to spend money.
- Recorded runs: 1 file at a time, and all files of a split in eval order; "first N" is the start of the "all" run → 252 recordings, 3.9 MB, about 1 minute to build, and the same events the server would stream.
- The built copy goes into the `logbook-import/` folder of the louisbensard.github.io repo → the source repo stays private, and Pages from a private repo needs a paid plan.
- API paths in the front end are relative, and a `logbook-mode` meta tag switches to static files → the same front end works at `/` on the local server and under `/logbook-import/` on the site.
- A configuration with nothing cached on a split (every one except the chosen config on test, which ran once) now disables Run and says why → before, each file showed a "needs a live call" error.
