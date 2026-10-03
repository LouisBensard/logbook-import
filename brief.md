# Client brief: SkyLog logbook import (fictional)

## Client

SkyLog, a flight-training app.

## Problem

New students bring logbooks exported from other apps or typed into spreadsheets.
A 3-person support team cleans each one by hand before importing it.

## Today

- 400 new students a month, about 20 minutes of support time each: about 133 hours a month.
- At $36 an hour, that is about $12 per import and $4,800 a month.
- Imports take 2–3 days. About 1 in 10 students who wait more than 2 days stop using the app.

## Target, measured on the held-out test set

| # | Target | Threshold |
|---|---|---|
| T1 | Imports with no human touch | at least 80% |
| T2 | Accuracy per field | at least 99% |
| T3 | Average human time per import | 2 minutes or less |
| T4 | Model cost per import | $0.25 or less |
| T5 | Imports finished within 10 minutes (not counting time waiting for a person) | 95% |

## Constraints

- Logbooks contain personal data (names in remarks, tail numbers).
  The model sees only column profiles and a masked sample, never full files.
- The support team must be able to read and approve any mapping.

## Risks to name

- Formats never seen before.
- Exports that change format partway through.
- Wrong but confident mappings.
- Silent errors in hours that would affect a pilot's legal record.
