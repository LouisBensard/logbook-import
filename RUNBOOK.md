# Runbook

For the SkyLog support team and the engineers who keep the import running.

## 1. How support uses the review queue

> **Status:** this build has no support-facing review screen. The Streamlit screen was removed on
> 2026-11-14: the web app (`uv run python -m logbook.server`) explains the system and replays runs,
> with a simulated support person answering the questions. A production review screen belongs in
> SkyLog's admin tool, behind login, on top of the same queue file and the same `apply_answer()` code.

How the queue works:

1. A student uploads a logbook and says which app it came from. The pipeline imports it:
   ```bash
   uv run python -m logbook.pipeline path/to/export.csv --source foreflight
   ```
   If every field is sure (confidence ≥ 0.9) and the file passes validation, it imports with no person.
   Otherwise its questions go to `runs/live/queue.json`, and its mapping waits, not yet approved, in
   `runs/live/mappings/<fingerprint>.json`.
2. Each question holds:
   - the field and the question,
   - **why the system is unsure** (the mapper's confidence and reason),
   - the mapper's current choice and the column profile,
   - 1–4 candidate answers, each a source column and steps from the menu.
3. The person picks the right candidate, or gives their own answer: a column and a step (for example
   `parse_date` with `%d/%m/%Y`).
4. Each answer goes into the saved mapping for that layout (`queue.apply_answer`). When the last question
   of a file is answered, the file runs again. If it passes, the mapping is approved, the flights are
   imported, and the same layout never asks again. If it still fails, the person cleans the file by hand.
5. A saved mapping is a readable JSON file: one entry per field with the source column, the steps,
   the confidence and who approved it.

To see the whole flow, open the web app, go to **Pipeline**, and run the "No header row → questions"
example: every question, the answer and the minutes it cost appear in the step-by-step log.

Time budget: about 1 minute per question. A file cleaned by hand is about 20 minutes.

## 2. How to add a new export source

1. Put two or three real exports in `samples/<source>/` (never in the evals).
2. Import one with `--source <new name>`. The Claude mapper handles unknown layouts; answer its
   questions in the review queue. The approved mapping then covers every file with that layout.
3. If the source is common, add its header names to `SYNONYMS` in `src/logbook/baseline.py` so the
   rules-only mapper also knows it.
4. To test it in the evals, add a `source_style()` branch in `src/logbook/generate.py` that copies the
   sample's exact column names and formats, add the name to `SOURCES`, run
   `uv run python -m logbook.generate`, and run the dev evals. Record the formats in `DECISIONS.md`.

## 3. How to add a step to the menu

The model can only use steps on the menu. A new step needs code, a test and docs, in one change.

1. In `src/logbook/steps.py`:
   - add the name to `StepName`,
   - write the function `step_<name>(value, params) -> value`; raise `StepError` for a value it cannot handle,
   - add it to `MENU` and describe it in `STEP_DOCS` (the model and the runbook read this text),
   - if it needs a new parameter, add it to `StepParams` and to `OutParams` in `mapper.py`.
2. Add tests in `tests/test_steps.py`, for example:
   ```python
   def test_parse_minutes() -> None:
       assert step_parse_minutes("90", StepParams()) == 1.5
       with pytest.raises(StepError):
           step_parse_minutes("abc", StepParams())
   ```
3. Run `uv run pytest`. `test_menu_has_every_step` fails if the step is not in `MENU`, and
   `test_step_names_are_an_enum_of_the_menu` fails if the mapper schema does not list it.
4. Run the dev evals and compare with the last run before you merge.

## 4. What to do when a client's import fails

1. Open the app, **File inspector** (for eval runs) or read the log line of the import: it lists the
   route the file took (saved mapping, mapper, retry, agent, queue).
2. Read the validation summary. The common causes:
   - **rows quarantined**: a rule broke (for example `pic + dual_received > total_time + 0.1`). Look at
     the quoted lines; often a column is mapped to the wrong field.
   - **"looks like h.mm but is read as decimal hours"**: the file writes 1:30 as `1.30`. Answer the
     hours questions with `parse_duration(unit=hhmm)`.
   - **"required field is skipped"**: the mapper found no column for date, tail, airports, type or total.
   - **saved mapping failed validation**: the client's app changed its export. The file is mapped
     again; answer the new questions.
3. Never import a file whose hours you have not checked: they are a pilot's legal record. If the
   questions do not fix it, clean the file by hand and add a note to the client's ticket.
4. If the same failure repeats across clients, it needs a fix in code: a new step (section 3), a new
   synonym, or a new trap in the generator so the evals cover it.
5. Spend: every model call is logged in `runs/costs.jsonl`. The client stops new calls at $4.50
   total in this build; raise `BUDGET_STOP_USD` in `costs.py` for production.
