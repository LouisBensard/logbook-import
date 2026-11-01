# Run dev_haiku_agent

## Headline

- files: 25
- no_touch_rate: 0.36
- accuracy: 1.0
- min_field_accuracy: 1.0
- perfect_rate: 1.0
- routing_precision: 0.125
- routing_recall: 1.0
- human_minutes_per_import: 2.72
- model_cost_per_import: 0.00448
- time_p50_s: 12.9
- time_p95_s: 68.33
- share_within_10_min: 1.0
- manual_files: 0
- answered_files: 16
- silent_errors: 0
- missing_rows: 0
- extra_rows: 0
- model_calls: 41
- saved_mapping_hits: 3
- files_reaching_agent: 2

## Targets

| Target | Threshold | Result | Met |
|---|---|---|---|
| Imports with no human touch | >= 0.8 | 0.36 | missed |
| Accuracy per field (lowest field) | >= 0.99 | 1.0 | met |
| Average human minutes per import | <= 2.0 | 2.72 | missed |
| Model cost per import (USD) | <= 0.25 | 0.00448 | met |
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
| foreflight | 5 | 1.0 | 1.0 | 0.4 | 1.2 | 0.00468 |
| garmin | 4 | 1.0 | 1.0 | 0.75 | 2.5 | 0.00632 |
| handtyped | 4 | 1.0 | 1.0 | 0.25 | 3.0 | 0.00299 |
| logten | 4 | 1.0 | 1.0 | 0.5 | 5.5 | 0.00715 |
| myflightbook | 4 | 1.0 | 1.0 | 0.0 | 2.75 | 0.00339 |
| zululog | 4 | 1.0 | 1.0 | 0.25 | 1.75 | 0.00232 |

## Per trap

| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |
|---|---|---|---|---|---|---|
| hhmm_hours | 4 | 1.0 | 1.0 | 0.5 | 3.5 | 0.00233 |
| day_first_dates | 4 | 1.0 | 1.0 | 0.5 | 0.75 | 0.00233 |
| appended_exports | 4 | 1.0 | 1.0 | 0.5 | 1.0 | 0.00636 |
| no_header | 4 | 1.0 | 1.0 | 0.25 | 8.0 | 0.01083 |
| route_combined | 6 | 1.0 | 1.0 | 0.0 | 2.833 | 0.00322 |
| landings_slash | 4 | 1.0 | 1.0 | 0.0 | 1.75 | 0.00266 |
| totals_row | 4 | 1.0 | 1.0 | 0.75 | 0.5 | 0.00208 |
| two_header_rows | 4 | 1.0 | 1.0 | 0.25 | 1.0 | 0.00268 |
| blank_rows | 4 | 1.0 | 1.0 | 0.5 | 1.5 | 0.0024 |
| duplicates | 4 | 1.0 | 1.0 | 0.25 | 5.5 | 0.00543 |
| airport_typos | 4 | 1.0 | 1.0 | 0.5 | 3.0 | 0.00639 |
| units_in_header | 4 | 1.0 | 1.0 | 0.25 | 2.5 | 0.00287 |
| extra_columns | 4 | 1.0 | 1.0 | 0.25 | 3.5 | 0.00823 |

## Files

| File | Source | Status | Accuracy | Perfect | Minutes | Cost | Route |
|---|---|---|---|---|---|---|---|
| dev_01.csv | zululog | answered | 1.0 | True | 1.0 | 0.002328 | seg0: haiku mapper > 1 questions to the queue > imported after answers |
| dev_02.csv | foreflight | auto | 1.0 | True | 0.0 | 0.002669 | seg1: haiku mapper > imported automatically |
| dev_03.csv | garmin | auto | 1.0 | True | 0.0 | 0.002261 | seg0: haiku mapper > imported automatically |
| dev_04.txt | logten | auto | 1.0 | True | 0.0 | 0.004644 | seg0: haiku mapper > seg1: haiku mapper > imported automatically |
| dev_05.csv | foreflight | auto | 1.0 | True | 0.0 | 0.002649 | seg1: haiku mapper > imported automatically |
| dev_06.csv | foreflight | answered | 1.0 | True | 2.0 | 0.003027 | seg1: haiku mapper > 2 questions to the queue > imported after answers |
| dev_07.csv | handtyped | answered | 1.0 | True | 2.0 | 0.00262 | seg0: haiku mapper > 2 questions to the queue > imported after answers |
| dev_08.csv | zululog | answered | 1.0 | True | 4.0 | 0.002732 | seg0: haiku mapper > 4 questions to the queue > imported after answers |
| dev_09.csv | garmin | answered | 1.0 | True | 10.0 | 0.019357 | seg0: haiku mapper > retry with validation errors > seg0: agent submitted after 7 steps > 8 questions to the queue > imported after answers |
| dev_10.csv | garmin | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 31d9668368e314c2 > imported automatically |
| dev_11.csv | handtyped | answered | 1.0 | True | 8.0 | 0.003881 | seg0: haiku mapper > 8 questions to the queue > imported after answers |
| dev_12.csv | handtyped | auto | 1.0 | True | 0.0 | 0.002604 | seg0: haiku mapper > imported automatically |
| dev_13.txt | logten | answered | 1.0 | True | 10.0 | 0.013436 | seg0: haiku mapper > retry with validation errors > seg0: agent submitted after 2 steps > 10 questions to the queue > imported after answers |
| dev_14.csv | myflightbook | answered | 1.0 | True | 1.0 | 0.002766 | seg0: haiku mapper > 1 questions to the queue > imported after answers |
| dev_15.csv | zululog | auto | 1.0 | True | 0.0 | 0.001808 | seg0: haiku mapper > imported automatically |
| dev_16.txt | logten | answered | 1.0 | True | 12.0 | 0.010516 | seg0: haiku mapper > retry with validation errors > 12 questions to the queue > imported after answers |
| dev_17.csv | myflightbook | answered | 1.0 | True | 2.0 | 0.002519 | seg0: haiku mapper > 2 questions to the queue > imported after answers |
| dev_18.csv | handtyped | answered | 1.0 | True | 2.0 | 0.002837 | seg0: haiku mapper > 2 questions to the queue > imported after answers |
| dev_19.csv | zululog | answered | 1.0 | True | 2.0 | 0.002406 | seg0: haiku mapper > 2 questions to the queue > imported after answers |
| dev_20.csv | foreflight | answered | 1.0 | True | 2.0 | 0.003028 | seg1: haiku mapper > 2 questions to the queue > imported after answers |
| dev_21.txt | logten | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 8038d1860497c1e1 > imported automatically |
| dev_22.csv | myflightbook | answered | 1.0 | True | 2.0 | 0.005076 | seg0: haiku mapper > seg1: haiku mapper > 2 questions to the queue > imported after answers |
| dev_23.csv | foreflight | answered | 1.0 | True | 2.0 | 0.012023 | seg1: haiku mapper > seg2: haiku mapper > retry with validation errors > 2 questions to the queue > imported after answers |
| dev_24.csv | garmin | auto | 1.0 | True | 0.0 | 0.003677 | seg0: saved mapping 31d9668368e314c2 > seg1: haiku mapper > saved mapping failed validation; mapping again > seg0: haiku mapper > imported automatically |
| dev_25.csv | myflightbook | answered | 1.0 | True | 6.0 | 0.003187 | seg0: haiku mapper > 6 questions to the queue > imported after answers |
