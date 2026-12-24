# AutoHeal: Improvements and Real-Data Results

This document explains, in plain words, how AutoHeal was improved and tested, with before-and-after numbers.

---

## Summary

| What we measured | Before | After |
|---|---|---|
| Time to clean one full year of real orders (513,530 orders) | about 48 minutes (estimated) | **59 seconds** |
| Time to clean the busiest real day (3,337 orders) | 6.2 seconds | **0.46 seconds** |
| Good orders kept on the busiest day | 2,966 | **3,200** |
| Orders sent to a person on the busiest day | 259 | **25** |
| Lost-order days caught by the AI model alone (test data) | 38% | **90%** |
| Unusual-price days caught by the AI model alone (test data) | 54% | **98%** |
| False alarms on normal days (test data) | 0.5% | **0%** |
| Mistakes on real data: AutoHeal vs normal cleaning | not tested | **49 vs 4,845** |

---

## Part 1: Improving the "bad day" AI model

### The problem
AutoHeal uses an AI model (Isolation Forest) to spot days where the data looks wrong, such as many lost orders or prices that jumped. It had learned from only **30 days**, which is too few to know what a normal day looks like.

### What we tried first
We gave it more days (180 and 365). On its own, this made the model **worse**:

| Training days | Unusual prices caught | Lost orders caught |
|---|---|---|
| 30 | 54% | 38% |
| 180 (more data only) | 32% | 28% |
| 365 (more data only) | 18% | 16% |

**Why it got worse:**
- The model only raised an alarm if a day was stranger than the strangest normal day it had seen. More history meant a stranger "strangest day", so the bar kept rising.
- Weekends are naturally busier. A weekend with lost orders still looked about as busy as a normal weekday, so the drop was hidden.

### What fixed it
1. **Compare like with like.** Weekdays are compared with weekdays and weekends with weekends.
2. **A fairer alarm level.** With 100+ days of history, a day is flagged if it is stranger than 99% of normal days.
3. **180 days of history.** This was the best amount: 365 days started causing false alarms (1.5%).

### Result (tested on 200 new normal days and 50 bad days of each kind)
The AI model working alone:

| Kind of bad day | Before (30 days) | After (180 days + fixes) |
|---|---|---|
| Mixed data problems | 100% | 100% |
| Unusual prices or quantities | 54% | **98%** |
| Lost orders | 38% | **90%** |
| Real price rises | 14% | **28%** |
| False alarms on normal days | 0.5% | **0%** |

AutoHeal also has a simple backup check (z-score). With both together, it catches 100% of mixed problems, unusual values and lost orders, and 98% of price rises.

---

## Part 2: Testing on real data

### The real dataset
- **Source:** UCI Online Retail dataset, a real UK online shop, December 2010 to December 2011. It is free from https://archive.ics.uci.edu/dataset/352/online+retail with no login.
- **Size:** 541,909 order lines. After keeping UK, Germany and France (95% of rows): **513,530 orders over 305 days, 3,807 products**.
- **Mess already in the data** (left in on purpose, for AutoHeal to find):

| Real problem | Count |
|---|---|
| Missing customer ID | 135,080 (25%) |
| Duplicate lines | 5,268 |
| Negative quantities (cancellations and stock corrections) | 10,624 |
| Zero or negative prices | 2,517 |

### How the test works (`python experiments/test_real_data.py`)
| Part | What it does |
|---|---|
| A | Cleans every real day as it is, and times it |
| B | Takes clean real orders from 20 days, damages them on purpose, then checks who repaired them correctly: AutoHeal or normal cleaning |
| C | Teaches the bad-day model the first 180 days, then checks the other 125 |

---

## Part 3: Problems the real data revealed, and the fixes

Fake data is tidy. Real data showed four problems the fake data never triggered:

| # | Problem | Example | Fix |
|---|---|---|---|
| 1 | **Crash** | The same order appeared 3 times. AutoHeal removed copy 2, then could not find it when handling copy 3. | Look up orders in the original table, which never loses rows. |
| 2 | **Wrong repair** | A stock correction of `-5` was "fixed" to `5`. | A minus sign is not a typo, so these go to a person instead. |
| 3 | **Too strict** | Normal wholesale orders of 24 items were called "too many". | Order sizes grow by multiplying (1, 6, 12, 24, 48), so "too big" is now measured on a log scale (Tukey's 1.5 × IQR rule). |
| 4 | **Double-check stricter than the first check** | The re-check recalculated the limit without the big orders, so the limit shrank and good orders failed. | Both checks use the same limit. |

Effect on the busiest day (15 Nov 2011, 3,337 orders):

| | Before | After |
|---|---|---|
| Good orders kept | 2,966 | **3,200** |
| Good orders wrongly thrown out | 147 | **0** |
| Orders sent to a person | 112 | **25** |

---

## Part 4: Making it faster

### How the slow parts were found
A **profiler** measures how long each part of the code takes, like a stopwatch on every step. It pointed to three slow spots:

| Slow spot | Why it was slow | Fix |
|---|---|---|
| Duplicate search | It prepared the data again for every product (1,461 times a day) | Prepare the data once per day |
| Undo and the set-aside list | They handled rows one at a time | Handle all rows together in one step |
| Random Forest (guessing missing values) | It learned from about 1,500 product columns it did not need | Leave out columns with more than 50 different values; the "same product" method already covers products |

The code got simpler at the same time: plain loops and one-step updates, no new libraries.

### Speed before and after
| | Before | After | Faster by |
|---|---|---|---|
| Busiest day (3,337 orders) | 6.2 s | 0.46 s | 13× |
| Day with many negative numbers | 2.3 s | 0.5 s | 4.6× |
| **Whole year (513,530 orders)** | **about 48 minutes** (estimated: 100 days took 17 minutes) | **59 seconds** | **about 49×** |
| Orders cleaned per second | about 180 | **8,677** | |

---

## Part 5: Final results on real data

### What AutoHeal did with one year of real orders (59 seconds)
| | Result |
|---|---|
| Data quality | 75.4% → **100%** |
| Orders kept | 490,471 |
| Problems fixed automatically | 133,522 (mostly missing customer IDs, marked "unknown") |
| Duplicates removed | 5,812 |
| Badly written values fixed | 1,338 |
| Orders held for a person | 5,559 |
| Orders set aside as unfixable | 11,688 (mostly zero or wrong prices) |

### Accuracy: AutoHeal vs normal cleaning (20 real days, 31,445 orders)
| | AutoHeal | Normal cleaning |
|---|---|---|
| Correct values | **99.95%** | 98.24% |
| Wrong values written | **49** | 4,845 |
| Duplicate orders left behind | **0** | 160 |
| Orders kept | 98.93% | 99.43% |

On real data AutoHeal is not perfect (49 mistakes), but it makes about **100 times fewer** mistakes than normal cleaning. It keeps slightly fewer orders because it holds uncertain ones for a person instead of guessing.

### Unusual days found (last 125 days)
12 days were flagged, almost all in November and December, with 4 to 7 times the usual spread of orders. This is the **real Christmas rush**: the model correctly spotted days unlike normal ones, even though the data on those days was not broken.

---

## Part 6: Nothing else got worse
- All 44 automatic tests pass.
- The fake-data demo (`experiments/run_experiment.py`) gives the same results as before: AutoHeal 0 wrong values, normal cleaning 39–113 per day.

---

## Files changed
| File | Change |
|---|---|
| `pipeline/healing/detection.py` | Weekday/weekend comparison, fairer alarm level, faster duplicate search |
| `pipeline/healing/engine.py` | Crash fix, same limit for both checks, undo in one step, faster set-aside list |
| `pipeline/healing/imputation.py` | Random Forest skips columns with too many values |
| `pipeline/quality.py` | 4-digit product IDs, negative numbers not "fixed", log-scale size rule |
| `pipeline/real_data.py` | New: converts the real dataset to AutoHeal's format |
| `experiments/test_real_data.py` | New: the real-data test (parts A, B, C) |
| `experiments/run_experiment.py` | Uses 180 days of history |

## How to repeat the real-data test
```
pip install -r requirements.txt
python experiments/test_real_data.py --xlsx "path/to/Online Retail.xlsx"   # first time
python experiments/test_real_data.py                                         # afterwards
```
Results are saved in `data/uci/part_a_daily.csv` and `data/uci/part_b_accuracy.csv`.

## Still to improve
- The AI model alone catches only 28% of real price rises. The backup check and drift test cover these.
- The quantity rule is a single limit per day. A per-product limit would suit wholesale shops better.
