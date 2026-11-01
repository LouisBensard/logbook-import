# Run dev_sonnet_agent

## Headline

- files: 25
- no_touch_rate: 0.84
- accuracy: 1.0
- min_field_accuracy: 1.0
- perfect_rate: 1.0
- routing_precision: 0.0
- routing_recall: None
- human_minutes_per_import: 1.08
- model_cost_per_import: 0.0438
- time_p50_s: 10.44
- time_p95_s: 21.02
- share_within_10_min: 1.0
- manual_files: 0
- answered_files: 4
- silent_errors: 0
- missing_rows: 0
- extra_rows: 0
- model_calls: 27
- saved_mapping_hits: 3
- files_reaching_agent: 0

## Targets

| Target | Threshold | Result | Met |
|---|---|---|---|
| Imports with no human touch | >= 0.8 | 0.84 | met |
| Accuracy per field (lowest field) | >= 0.99 | 1.0 | met |
| Average human minutes per import | <= 2.0 | 1.08 | met |
| Model cost per import (USD) | <= 0.25 | 0.0438 | met |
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
| foreflight | 5 | 1.0 | 1.0 | 1.0 | 0.0 | 0.05188 |
| garmin | 4 | 1.0 | 1.0 | 0.75 | 0.5 | 0.038 |
| handtyped | 4 | 1.0 | 1.0 | 0.75 | 2.0 | 0.03817 |
| logten | 4 | 1.0 | 1.0 | 0.5 | 4.25 | 0.04892 |
| myflightbook | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.04787 |
| zululog | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03596 |

## Per trap

| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |
|---|---|---|---|---|---|---|
| hhmm_hours | 4 | 1.0 | 1.0 | 0.75 | 2.0 | 0.02879 |
| day_first_dates | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03844 |
| appended_exports | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.07669 |
| no_header | 4 | 1.0 | 1.0 | 0.25 | 4.75 | 0.04224 |
| route_combined | 6 | 1.0 | 1.0 | 1.0 | 0.0 | 0.04491 |
| landings_slash | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03726 |
| totals_row | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03084 |
| two_header_rows | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03903 |
| blank_rows | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.03748 |
| duplicates | 4 | 1.0 | 1.0 | 0.5 | 4.5 | 0.0524 |
| airport_typos | 4 | 1.0 | 1.0 | 0.75 | 0.5 | 0.03845 |
| units_in_header | 4 | 1.0 | 1.0 | 1.0 | 0.0 | 0.04026 |
| extra_columns | 4 | 1.0 | 1.0 | 0.75 | 1.75 | 0.06615 |

## Files

| File | Source | Status | Accuracy | Perfect | Minutes | Cost | Route |
|---|---|---|---|---|---|---|---|
| dev_01.csv | zululog | auto | 1.0 | True | 0.0 | 0.036506 | seg0: sonnet mapper > imported automatically |
| dev_02.csv | foreflight | auto | 1.0 | True | 0.0 | 0.042558 | seg1: sonnet mapper > imported automatically |
| dev_03.csv | garmin | auto | 1.0 | True | 0.0 | 0.036376 | seg0: sonnet mapper > imported automatically |
| dev_04.txt | logten | auto | 1.0 | True | 0.0 | 0.076192 | seg0: sonnet mapper > seg1: sonnet mapper > imported automatically |
| dev_05.csv | foreflight | auto | 1.0 | True | 0.0 | 0.043378 | seg1: sonnet mapper > imported automatically |
| dev_06.csv | foreflight | auto | 1.0 | True | 0.0 | 0.043022 | seg1: sonnet mapper > imported automatically |
| dev_07.csv | handtyped | auto | 1.0 | True | 0.0 | 0.037156 | seg0: sonnet mapper > imported automatically |
| dev_08.csv | zululog | auto | 1.0 | True | 0.0 | 0.035908 | seg0: sonnet mapper > imported automatically |
| dev_09.csv | garmin | answered | 1.0 | True | 2.0 | 0.04947 | seg0: sonnet mapper > 2 questions to the queue > imported after answers |
| dev_10.csv | garmin | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 31d9668368e314c2 > imported automatically |
| dev_11.csv | handtyped | answered | 1.0 | True | 8.0 | 0.040382 | seg0: sonnet mapper > 8 questions to the queue > imported after answers |
| dev_12.csv | handtyped | auto | 1.0 | True | 0.0 | 0.037798 | seg0: sonnet mapper > imported automatically |
| dev_13.txt | logten | answered | 1.0 | True | 7.0 | 0.062724 | seg0: sonnet mapper > 7 questions to the queue > imported after answers |
| dev_14.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.038812 | seg0: sonnet mapper > imported automatically |
| dev_15.csv | zululog | auto | 1.0 | True | 0.0 | 0.035716 | seg0: sonnet mapper > imported automatically |
| dev_16.txt | logten | answered | 1.0 | True | 10.0 | 0.05677 | seg0: sonnet mapper > 10 questions to the queue > imported after answers |
| dev_17.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.038178 | seg0: sonnet mapper > imported automatically |
| dev_18.csv | handtyped | auto | 1.0 | True | 0.0 | 0.037346 | seg0: sonnet mapper > imported automatically |
| dev_19.csv | zululog | auto | 1.0 | True | 0.0 | 0.03573 | seg0: sonnet mapper > imported automatically |
| dev_20.csv | foreflight | auto | 1.0 | True | 0.0 | 0.042086 | seg1: sonnet mapper > imported automatically |
| dev_21.txt | logten | auto | 1.0 | True | 0.0 | 0 | seg0: saved mapping 8038d1860497c1e1 > imported automatically |
| dev_22.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.076072 | seg0: sonnet mapper > seg1: sonnet mapper > imported automatically |
| dev_23.csv | foreflight | auto | 1.0 | True | 0.0 | 0.088334 | seg1: sonnet mapper > seg2: sonnet mapper > imported automatically |
| dev_24.csv | garmin | auto | 1.0 | True | 0.0 | 0.066152 | seg0: saved mapping 31d9668368e314c2 > seg1: sonnet mapper > saved mapping failed validation; mapping again > seg0: sonnet mapper > imported automatically |
| dev_25.csv | myflightbook | auto | 1.0 | True | 0.0 | 0.038402 | seg0: sonnet mapper > imported automatically |
