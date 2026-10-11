# Run dev_baseline

## Headline

- files: 25
- no_touch_rate: 0.76
- accuracy: 1.0
- min_field_accuracy: 1.0
- perfect_rate: 1.0
- routing_precision: 1.0
- routing_recall: 1.0
- human_minutes_per_import: 4.8
- model_cost_per_import: 0.0
- time_p50_s: 0.02
- time_p95_s: 0.05
- share_within_10_min: 1.0
- manual_files: 6
- answered_files: 0
- silent_errors: 0
- missing_rows: 0
- extra_rows: 0
- model_calls: 0
- saved_mapping_hits: 2
- files_reaching_agent: 0

## Targets

| Target | Threshold | Result | Met |
|---|---|---|---|
| Imports with no human touch | >= 0.8 | 0.76 | missed |
| Accuracy per field (lowest field) | >= 0.99 | 1.0 | met |
| Average human minutes per import | <= 2.0 | 4.8 | missed |
| Model cost per import (USD) | <= 0.25 | 0.0 | met |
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
| foreflight | 5 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| garmin | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |
| handtyped | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |
| logten | 4 | 1.0 | 1.0 | 0.25 | 15.0 | 0.0 |
| myflightbook | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| zululog | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |

## Per trap

| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |
|---|---|---|---|---|---|---|
| hhmm_hours | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |
| day_first_dates | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| appended_exports | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| no_header | 4 | 1.0 | 1.0 | 0.0 | 20.0 | 0.0 |
| route_combined | 6 | 1.0 | 1.0 | 0.8333 | 3.333 | 0.0 |
| landings_slash | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| totals_row | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| two_header_rows | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| blank_rows | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |
| duplicates | 4 | 1.0 | 1.0 | 0.5 | 10.0 | 0.0 |
| airport_typos | 4 | 1.0 | 1.0 | 0.5 | 10.0 | 0.0 |
| units_in_header | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 |
| extra_columns | 4 | 1.0 | 1.0 | 0.75 | 5.0 | 0.0 |

## Files

| File | Source | Status | Accuracy | Perfect | Minutes | Cost | Route |
|---|---|---|---|---|---|---|---|
| dev_01.csv | zululog | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_02.csv | foreflight | auto | 1.0 | True | 0.0 | 0 | seg1: baseline mapper > imported automatically |
| dev_03.csv | garmin | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_04.txt | logten | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > seg1: baseline mapper > imported automatically |
| dev_05.csv | foreflight | auto | 1.0 | True | 0.0 | 0 | seg1: baseline mapper > imported automatically |
| dev_06.csv | foreflight | auto | 1.0 | True | 0.0 | 0 | seg1: baseline mapper > imported automatically |
| dev_07.csv | handtyped | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_08.csv | zululog | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_09.csv | garmin | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_10.csv | garmin | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 31d9668368e314c2 > imported automatically |
| dev_11.csv | handtyped | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_12.csv | handtyped | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_13.txt | logten | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_14.csv | myflightbook | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_15.csv | zululog | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_16.txt | logten | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_17.csv | myflightbook | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_18.csv | handtyped | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_19.csv | zululog | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
| dev_20.csv | foreflight | auto | 1.0 | True | 0.0 | 0 | seg1: baseline mapper > imported automatically |
| dev_21.txt | logten | manual | 1.0 | True | 20.0 | 0 | seg0: baseline mapper > validation failed and there is nothing to ask > sent whole to a person |
| dev_22.csv | myflightbook | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > seg1: baseline mapper > imported automatically |
| dev_23.csv | foreflight | auto | 1.0 | True | 0.0 | 0 | seg1: baseline mapper > seg2: baseline mapper > imported automatically |
| dev_24.csv | garmin | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 31d9668368e314c2 > seg1: baseline mapper > saved mapping failed validation; mapping again > seg0: baseline mapper > imported automatically |
| dev_25.csv | myflightbook | auto | 1.0 | True | 0.0 | 0 | seg0: baseline mapper > imported automatically |
