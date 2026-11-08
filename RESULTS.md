# Results

All numbers come from `runs/*/metrics.json`, `runs/failure_analysis*.json`, `runs/dev_haiku_agent/agent_replay.json`
and `runs/costs.jsonl`. The final run used the configuration picked on dev (`sonnet_agent_batch`: Claude Sonnet 5.5
mapper, agent loop for files that fail twice, Message Batches API) and ran once on the 15 held-out test files.

## 1. The target table (held-out test set, 15 files)

| Target (brief) | Threshold | Test result | Status |
|---|---|---|---|
| Imports with no human touch | ≥ 80% | **60.0%** (9 of 15) | ❌ missed |
| Accuracy per field (lowest field) | ≥ 99% | **100.0%** (every field, 3,021 flights) | ✅ met |
| Average human time per import | ≤ 2 min | **2.73 min** | ❌ missed |
| Model cost per import | ≤ $0.25 | **$0.0267** | ✅ met |
| Imports finished within 10 minutes (no person time) | ≥ 95% | **100%** (p50 136 s, p95 271 s) | ✅ met |

Other test metrics:

- Perfect files: 15 of 15. Missing rows: 0. Extra rows: 0.
- Silent errors (wrong output imported with no person): **0**.
- Routing: recall 1.00 (the one file whose automatic output was wrong went to a person),
  precision 0.17 (5 of the 6 files sent to a person would have been right on their own).
- No file failed validation twice, so no test file reached the agent loop. No file went whole to a person.

What the misses mean: the system never imported a wrong logbook, but it asked people too often.
Each file it sent to a person needed 2–10 one-minute questions (41 minutes in all, over 6 files).
On dev, the same configuration reached 84% no-touch and 1.16 minutes. The test set has 3 no-header
files out of 15 (20%), and every no-header file goes to a person (section 4). With only 15 files,
one file moves the no-touch rate by 6.7 points.

## 2. Run comparison on dev (25 files)

| Run | Config | No-touch | Accuracy (lowest field) | Perfect files | Human min / import | Model $ / import | Time p50 / p95 | Routing P / R | Targets met |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Baseline (rules only) | 76% | 100% | 100% | 4.80 | $0.0000 | 0.02 s / 0.05 s | 1.00 / 1.00 | 3 of 5 |
| 2 | Claude mapper, Haiku 5.5 | 36% | 100% | 100% | 2.72 | $0.0039 | 13 s / 52 s | 0.13 / 1.00 | 3 of 5 |
| 3 | Claude mapper, Sonnet 5.5 | **84%** | 100% | 100% | **1.08** | $0.0438 | 10 s / 21 s | 0.00 / n/a | **5 of 5** |
| 4 | Sonnet + agent loop | 84% | 100% | 100% | 1.08 | $0.0438 | 10 s / 21 s | 0.00 / n/a | 5 of 5 |
| 5 | Sonnet + agent, Batches API | 84% | 100% | 100% | 1.16 | **$0.0219** | 105 s / 210 s | 0.00 / n/a | 5 of 5 |
| extra | Haiku + agent loop | 36% | 100% | 100% | 2.72 | $0.0045 | 13 s / 68 s | 0.13 / 1.00 | 3 of 5 |

Notes:

- Every run has 100% final accuracy because every file that was not imported automatically was fixed by
  (simulated) people. The differences are in how much human time that took.
- The baseline is strong on known layouts: its synonym table was written from the six source formats.
  It cannot ask questions, so every file it cannot read (no header row, route in the remarks, h.mm hours)
  goes whole to a person (5 files, 20 minutes each). On a source it has never seen it would do worse.
- Haiku is cheap and right, but under-confident: 16 of 25 files went to people, and 14 of those were already correct.
- Sonnet is calibrated much better. No Sonnet file failed validation twice, so run 4 equals run 3:
  the agent loop never started. I added the Haiku + agent run so the loop ran on real files.
- Batch halves the model cost and adds about 95 seconds per import (the batch wait).
- `--select-best` picked run 5 by a fixed rule: most targets met, then no-touch, then accuracy, then lowest cost.
  Runs 3, 4 and 5 tied on the first three, so cost decided.

Agent loop (Haiku + agent, replay eval in `runs/dev_haiku_agent/agent_replay.json`):

- 2 files reached the loop (both no-header). Both submitted a mapping that passed validation:
  7 steps and $0.0104 for one, 2 steps and $0.0048 for the other. One asked a person 2 questions.
- On its own, the agent was not perfect: 95.7% and 86.2% field accuracy (swapped hour columns).
  Its confidence stayed under 0.9, so both files went to people, and the final output was 100%.
- The replay re-ran both loops from the cache: same steps, same status, $0.

## 3. The cost math

Inputs: test-set results, the brief's 400 imports a month at $36 an hour, prices from `costs.py`
(Sonnet 5.5 $2 / $10 per million tokens, half price in batch).

1. Model cost per import: 19 Sonnet calls in batch for 15 files = $0.40 → **$0.0267** per import.
2. Human time per import: 41 questions × 1 minute ÷ 15 files = **2.73 minutes**.
3. Human cost per import: 2.73 min × $36 / 60 = **$1.64**.
4. Total per import: $0.0267 + $1.64 = **$1.67**, against about $12 today.
5. Monthly model cost: 400 × $0.0267 = **$10.68**.
6. Monthly human time: 400 × 2.73 min = 1,093 min = **18.2 hours**, against 133 hours today.
7. Monthly human cost: 18.2 h × $36 = **$656**.
8. Monthly total: $656 + $11 = **about $667**, against **$4,800** today: about **$4,130 saved a month (−86%)**.

Estimates and caveats:

- Saved mappings make repeat layouts free and remove their questions. On test, the store started empty and
  no layout repeated in 15 files. In production most students use the same few apps, so (estimate) the real
  cost and time should be lower.
- With the dev result (1.16 minutes), human time would be about 7.7 hours a month (estimate).
- Batch saves only about $9 a month at 400 imports, and adds about 2 minutes per import. For production
  I recommend the direct API (run 3): $17.50 a month and about 10 seconds per import.
- Speed: files with no questions finish in 2–5 minutes, not 2–3 days. Files with questions wait for
  support, but the work is a few minutes of clicks, not a 20-minute clean-up.

## 4. Failure analysis

There were no wrong final outputs. So this section looks at the **automatic output** (before any person),
and at the **questions** (human time), across the best configuration's dev and test runs
(`runs/failure_analysis.json`) and across all runs for the wrong fields (`runs/failure_analysis_all.json`).

### The 10 worst files (best config, dev and test)

| # | File | Source · traps | Outcome | Cause | Fix I would make next |
|---|---|---|---|---|---|
| 1 | test_11.txt | LogTen · no header, blank rows | 10 questions; automatic output 87.3% (pic and dual swapped in 121 rows, solo 20) | No header, and PIC and dual are two hour columns that both fit | Positional prior: an approved layout of the same source with the same column count and types gives the column order; ask 1 confirm question |
| 2 | dev_16.txt | LogTen · no header, duplicates | 10 questions; automatic output already 100% | No header: the mapper is unsure of the column order | Same positional prior; group the questions into one |
| 3 | test_13.csv | Garmin · no header, landings "2/1" | 10 questions; automatic output 100% | Same | Same |
| 4 | dev_11.csv | Hand-typed · all hours as "h.mm", duplicates | 8 questions; automatic output 100% | One decision (h.mm) asked 8 times, once per hour field | Group questions that share a cause into one question |
| 5 | test_07.csv | Hand-typed · all hours as "h.mm", two header rows, extra columns | 8 questions; automatic output 100% | Same | Same; also let the plain-code h.mm check raise confidence when it agrees |
| 6 | test_06.csv | MyFlightbook · "h.mm" hours, route, "2/1", typos | 7 questions; automatic output 100% | Same | Same |
| 7 | dev_13.txt | LogTen · no header, extra columns | 6 questions; automatic output 100% | No header | Positional prior |
| 8 | dev_09.csv | Garmin · no header, typos | 5 questions; automatic output 100% | No header | Positional prior |
| 9 | test_14.csv | Garmin · no header, blank rows | 4 questions; automatic output 100% | No header | Positional prior |
| 10 | test_15.csv | Hand-typed · appended exports, units in header | 2 questions; automatic output 100% | The mapper did not know the schema already turns "C-172" into "C172" and upper-cases tails | Say this in the mapper prompt |

### The 10 most common wrong fields

"Files wrong" counts files whose automatic output had that field wrong, over all six runs.
"Asked" counts questions about the field, over all runs. Each "files wrong" count includes dev_11 under
the baseline, where "h.mm" hours read as decimals made most hour fields wrong; the validator caught it and the
file went to a person. The other wrong files are no-header files mapped by Haiku (dev_09, dev_13) and test_11.

| # | Field | Files wrong | Asked | Cause | Fix I would make next |
|---|---|---|---|---|---|
| 1 | solo | 6 | 18 | No-header files: solo column skipped or mixed up with PIC | Positional prior; check that solo time only appears on flights with no dual |
| 2 | actual_instrument | 5 | 34 | No header: actual and simulated instrument are both small hour columns | Positional prior; check that actual instrument goes with approaches more often |
| 3 | simulated_instrument | 3 | 29 | Same | Same |
| 4 | dual_received | 3 | 20 | PIC and dual swapped; the rule "pic + dual ≤ total" holds either way | Training-progression check: dual comes first in a student logbook, then PIC. A swap shows PIC on the first flights |
| 5 | pic | 3 | 20 | Same | Same |
| 6 | cross_country | 3 | 16 | No-header guess | Check that cross-country time is on flights where from ≠ to |
| 7 | night | 3 | 20 | No-header guess | Check that night landings appear only on night flights (also a schema rule) |
| 8 | night_landings | 2 | 14 | No-header integer columns in the wrong order | Positional prior |
| 9 | approaches | 2 | 20 | Same | Check that approaches go with instrument time |
| 10 | total_time | 1 | 8 | The baseline read "1.30" (h.mm) as 1.3 hours | Already caught: the h.mm column check failed the file, so it went to a person. Keep the check |

The pattern: a mapping can pass every schema rule and still be wrong when two columns hold the same
kind of number. Schema rules cannot catch a swap. Confidence did catch them, at the cost of many
questions. Plausibility checks (rows 4–9) would catch swaps in plain code. They would then let the
system ask less when the checks agree, and ask more when they do not.

## 5. What I would do in the next 4 weeks

1. **Week 1: real data.** Get 20 real exports per source from SkyLog support, with the cleaned results they
   imported. Copy the exact formats into the generator. Re-run dev and keep a real held-out set.
   The synthetic data was written by the same builder as the mapper, so today's results are likely optimistic.
2. **Week 1–2: fewer questions.** Add the positional prior for no-header files, group questions that share
   a cause, and add the schema normalization notes to the prompt. Target: dev human time under 1 minute.
3. **Week 2: plausibility checks.** Add the training-progression, cross-country, night and approach checks
   as column checks. Use them to raise or lower confidence. Re-tune the 0.9 threshold on dev with a
   routing precision/recall curve.
4. **Week 3: shadow mode.** Run the pipeline on every new import while support still cleans by hand.
   Compare field by field. Train the team on the review queue (RUNBOOK section 1).
5. **Week 4: go live per source.** Switch on automatic import for each source with ≥ 99% shadow agreement.
   Use the direct API (not batch) for speed. Watch the dashboard weekly: silent errors, questions per import, spend.

## 6. Total API spend

**$2.1555 of the $5.00 budget** (117 real API calls, from `runs/costs.jsonl`). Re-running every eval now costs $0
because every call is cached.

| Model | Mode | Purpose | Calls | Spend |
|---|---|---|---|---|
| Sonnet 5.5 | direct | mapper (run 3 and one first probe) | 27 | $1.0951 |
| Sonnet 5.5 | batch | mapper and retry (run 5 and the test run) | 46 | $0.9479 |
| Haiku 5.5 | direct | mapper, retries, agent, schema probes | 44 | $0.1124 |
| **Total** | | | **117** | **$2.1555** |

Known per run: the batch dev run cost $0.55 and the test run $0.40. The rest went to the first Haiku and
Sonnet dev passes, the Haiku + agent run and the schema probes. Re-runs after the validator change were almost all cache hits.
