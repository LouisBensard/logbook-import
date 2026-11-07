# Run test_best

## Headline

- files: 15
- no_touch_rate: 0.6
- accuracy: 1.0
- min_field_accuracy: 1.0
- perfect_rate: 1.0
- routing_precision: 0.1667
- routing_recall: 1.0
- human_minutes_per_import: 2.733
- model_cost_per_import: 0.0267
- time_p50_s: 135.76
- time_p95_s: 271.4
- share_within_10_min: 1.0
- manual_files: 0
- answered_files: 6
- silent_errors: 0
- missing_rows: 0
- extra_rows: 0
- model_calls: 19
- saved_mapping_hits: 0
- files_reaching_agent: 0

## Targets

| Target | Threshold | Result | Met |
|---|---|---|---|
| Imports with no human touch | >= 0.8 | 0.6 | missed |
| Accuracy per field (lowest field) | >= 0.99 | 1.0 | met |
| Average human minutes per import | <= 2.0 | 2.733 | missed |
| Model cost per import (USD) | <= 0.25 | 0.0267 | met |
| Imports finished within 10 minutes | >= 0.95 | 1.0 | met |

## Per field

| Field | Accuracy |
|---|---|
| date | 1.0 |
| aircraft_type | 1.0 |
| tail_number | 1.0 |
| from_airport | 1.0 |
| to_airport | 1.0 |
| total_time | 1.0 |
| pic | 1.0 |
| dual_received | 1.0 |
| solo | 1.0 |
| cross_country | 1.0 |
| night | 1.0 |
| actual_instrument | 1.0 |
| simulated_instrument | 1.0 |
| day_landings | 1.0 |
| night_landings | 1.0 |
| approaches | 1.0 |
| remarks | 1.0 |

## Per source

| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |
|---|---|---|---|---|---|---|
| foreflight | 3 | 1.0 | 1.0 | 1.0 | 0.0 | 0.02834 |
| garmin | 2 | 1.0 | 1.0 | 0.0 | 7.0 | 0.0272 |
| handtyped | 2 | 1.0 | 1.0 | 0.0 | 5.0 | 0.03027 |
| logten | 3 | 1.0 | 1.0 | 0.6667 | 3.333 | 0.02774 |
| myflightbook | 3 | 1.0 | 1.0 | 0.6667 | 2.333 | 0.02684 |
| zululog | 2 | 1.0 | 1.0 | 1.0 | 0.0 | 0.01839 |

## Per trap

| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |
|---|---|---|---|---|---|---|
| hhmm_hours | 3 | 1.0 | 1.0 | 0.3333 | 5.0 | 0.02043 |
| day_first_dates | 3 | 1.0 | 1.0 | 1.0 | 0.0 | 0.02627 |
| appended_exports | 3 | 1.0 | 1.0 | 0.6667 | 0.667 | 0.03922 |
| no_header | 3 | 1.0 | 1.0 | 0.0 | 8.0 | 0.02735 |
| route_combined | 5 | 1.0 | 1.0 | 0.8 | 1.4 | 0.02403 |
| landings_slash | 3 | 1.0 | 1.0 | 0.3333 | 5.667 | 0.02273 |
| totals_row | 3 | 1.0 | 1.0 | 1.0 | 0.0 | 0.019 |
| two_header_rows | 3 | 1.0 | 1.0 | 0.6667 | 2.667 | 0.02665 |
| blank_rows | 3 | 1.0 | 1.0 | 0.0 | 5.333 | 0.03146 |
| duplicates | 3 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03444 |
| airport_typos | 3 | 1.0 | 1.0 | 0.6667 | 2.333 | 0.02644 |
| units_in_header | 3 | 1.0 | 1.0 | 0.6667 | 0.667 | 0.02617 |
| extra_columns | 3 | 1.0 | 1.0 | 0.6667 | 2.667 | 0.02025 |

## Files

| File | Source | Status | Accuracy | Perfect | Minutes | Cost | Route |
|---|---|---|---|---|---|---|---|
| test_01.csv | foreflight | auto | 1.0 | True | 0.0 | 0.042392 | seg1: sonnet mapper > seg2: sonnet mapper > imported automatically |
| test_02.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.019912 | seg0: sonnet mapper > imported automatically |
| test_03.txt | logten | auto | 1.0 | True | 0.0 | 0.019019 | seg0: sonnet mapper > imported automatically |
| test_04.csv | zululog | auto | 1.0 | True | 0.0 | 0.018057 | seg0: sonnet mapper > imported automatically |
| test_05.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.039865 | seg0: sonnet mapper > retry with validation errors > imported automatically |
| test_06.csv | myflightbook | answered | 1.0 | True | 7.0 | 0.020745 | seg0: sonnet mapper > 7 questions to the queue > imported after answers |
| test_07.csv | handtyped | answered | 1.0 | True | 8.0 | 0.021832 | seg0: sonnet mapper > 8 questions to the queue > imported after answers |
| test_08.txt | logten | auto | 1.0 | True | 0.0 | 0.036561 | seg0: sonnet mapper > seg1: sonnet mapper > imported automatically |
| test_09.csv | foreflight | auto | 1.0 | True | 0.0 | 0.021072 | seg1: sonnet mapper > imported automatically |
| test_10.csv | foreflight | auto | 1.0 | True | 0.0 | 0.021566 | seg1: sonnet mapper > imported automatically |
| test_11.txt | logten | answered | 1.0 | True | 10.0 | 0.027644 | seg0: sonnet mapper > 10 questions to the queue > imported after answers |
| test_12.csv | zululog | auto | 1.0 | True | 0.0 | 0.018718 | seg0: sonnet mapper > imported automatically |
| test_13.csv | garmin | answered | 1.0 | True | 10.0 | 0.026361 | seg0: sonnet mapper > 10 questions to the queue > imported after answers |
| test_14.csv | garmin | answered | 1.0 | True | 4.0 | 0.028035 | seg0: sonnet mapper > 4 questions to the queue > imported after answers |
| test_15.csv | handtyped | answered | 1.0 | True | 2.0 | 0.038715 | seg0: sonnet mapper > seg1: sonnet mapper > 2 questions to the queue > imported after answers |
