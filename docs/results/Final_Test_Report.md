# AutoHeal: Final Test Report

Date: 15 November 2026. Every number below was measured on the final code.

---

## 1. What was tested

| Test | Data | What it checks |
|---|---|---|
| Automatic tests (`pytest`) | Small built-in examples | Each part works on its own |
| Full pipeline, small real data | 2 weeks of a real UK shop, 34,725 orders | All the parts work **together**, end to end |
| Full year, real data | 1 year of the same shop, 513,530 orders | Speed, accuracy and bad-day detection at full size |
| Fake-data demo | 186 days, 6 planned problem days | AutoHeal vs normal cleaning, with known answers |

Real data: UCI Online Retail dataset (https://archive.ics.uci.edu/dataset/352/online+retail).

---

## 2. Automatic tests
| Result |
|---|
| **48 passed**, 1 optional Spark test skipped by default (it passes when switched on) |
| Code checker (pyflakes): **0 problems**, no unused imports |

---

## 3. Full pipeline on a small real dataset (connection check)

Commands:
```
python prepare_data/prepare_real_data.py --start 2011-11-01 --days 14
python run_pipeline.py --config config/uci_small.yaml --start 2011-11-01 --end 2011-11-14
python reports/export_powerbi.py --config config/uci_small.yaml
```

### Every step connected
read files → record statistics → **AutoHeal** → final checks → convert prices → daily totals → save to warehouse → Power BI export

| Day type | Days | Result |
|---|---|---|
| Shop open | 12 | **all succeeded** |
| Saturday (shop closed, no file) | 2 | pipeline retried 3 times, then reported "file not found" (correct behaviour) |

### Numbers
| Measure | Value |
|---|---|
| Real orders read | 34,725 |
| Total time for 14 days (including retry waits and internet calls) | **29.2 seconds** |
| Time spent by AutoHeal itself | 4.3 seconds (about 8,000 orders per second) |
| Slowest step | Getting exchange rates from the internet (7.1 s) |
| Quality before → after | 81.3% → **100%** (worst day 57.8% → 100%) |
| Orders saved to the warehouse | 33,619 |
| Sales in the warehouse | about $955,600 (about £592,500) |
| Exchange rates | all 14 days fetched live from the internet |
| Power BI tables exported | 10 |

### Where every order went (all accounted for)
| | Orders |
|---|---|
| Kept (cleaned) | 33,627 |
| Duplicates removed | 548 |
| Set aside (price with no known cause, e.g. £0.00) | 397 |
| Waiting for a person to check | 153 |
| **Total** | **34,725** = every order read |

8 of the kept orders were then set aside in a later step: their product never sold at a positive price in the whole year, so it has no catalogue price.

### What AutoHeal did
| Problem | Fixed automatically | Sent to a person | Set aside |
|---|---|---|---|
| Missing customer ID | 6,571 (marked "unknown") | 0 | 0 |
| Duplicate orders | 548 | 24 | 0 |
| Badly written values | 52 | 0 | 0 |
| Extreme values | 2 | 139 | 397 |

---

### Fully connected pipeline (no manual steps)
Results were wiped, the last day's file was held back, and then:

| Check | Result |
|---|---|
| `run_pipeline.py --new` | ran all 11 days that had a file, skipped the 2 Saturdays without retry waits: **11.8 s** |
| Detector retrains itself | waited until 10 good days, trained itself on 11 Nov, used it from the next day |
| `run_pipeline.py --watch`, then the held-back file was dropped in | picked up within 1 s, ran every step, Power BI files updated 2 s after the drop |
| A person approves a repair in `review.py` | that day re-ran by itself; the order (quantity 3000 → 498) reached the warehouse and the Power BI file |
| Power BI step | ran after every good day, 0.4–0.6 s each |

The review check found a bug (an approved fix was undone by the double-check). It is fixed; see CHANGES.md.

## 4. Full year of real data (513,530 orders)

Command: `python experiments/test_real_data.py`

### Speed
| | Before improvements | Final |
|---|---|---|
| Whole year | about 48 minutes (estimated) | **57 seconds** in the latest run (59–65 s in earlier runs) |
| Orders per second | about 180 | **7,900** |
| Whole test script (all 3 parts) | not measured | 95 seconds |

### Cleaning
| Measure | Value |
|---|---|
| Quality before → after | 75.4% → **100%** |
| Orders kept | 490,471 |
| Problems fixed automatically | 133,522 |
| Orders sent to a person | 5,559 |
| Orders set aside | 11,688 |

### Accuracy (20 real days, damaged on purpose, then repaired)
| | AutoHeal | Normal cleaning |
|---|---|---|
| Correct values | **99.95%** | 98.24% |
| Wrong values written | **49** | 4,845 |
| Duplicates left behind | **0** | 160 |
| Orders kept | 98.93% | 99.43% |

### Bad-day detection
Trained on the first 180 days, it checked the last 125: **12 days flagged**, almost all in November and December, which was the real Christmas rush (4 to 7 times the usual spread of orders).

---

## 5. Fake-data demo (known answers)
Command: `python experiments/run_experiment.py` (186 days through the full pipeline, 3 min 24 s)

| Problem day | AutoHeal wrong values | Normal cleaning wrong values |
|---|---|---|
| Mixed problems | **0** | 113 |
| Renamed columns | **0** | whole day failed |
| Extreme values | **0** | 99 |
| Real price rise | **0** (flagged as a change) | 106 |
| 60% of orders lost | **0** (flagged) | 39 |
| Mixed + renamed columns | **0** (renames remembered) | whole day failed |

False alarms on the 180 normal days used for training: 2 (about 1%, as designed).

---

## 6. Things found that are not fixed
| Finding | Effect | Suggestion |
|---|---|---|
| The data-change (drift) check is very sensitive on real data | It raised an alert on 9 of the 11 real days that had history to compare with, because a real shop's product mix changes every day | Use a longer reference period, or only alert on larger changes |
| One "too many items" limit per day | Real wholesale orders vary a lot, so 139 orders in 2 weeks waited for review | Use a limit per product |
| 8 products never sold at a positive price | They have no catalogue price, so their orders were set aside | Expected with real data; a person can add the price |
| The AI model alone catches 28% of real price rises | The backup check catches the rest | More varied training data |

---

## 7. How to repeat everything
```
.venv\Scripts\activate
python -m pytest -q
python experiments/run_experiment.py
python experiments/test_real_data.py --xlsx "path/to/Online Retail.xlsx"     # first time only needs --xlsx
python prepare_data/prepare_real_data.py --start 2011-11-01 --days 14
python run_pipeline.py --config config/uci_small.yaml --start 2011-11-01 --end 2011-11-14
python reports/export_powerbi.py --config config/uci_small.yaml
```
