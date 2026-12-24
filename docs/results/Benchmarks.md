# AutoHeal: Benchmarks

Accuracy and speed on one page. AutoHeal is compared with **normal cleaning**: a typical fixed script that removes copies, fills gaps with the average or most common value, and cuts off high and low numbers.

**In short:** AutoHeal writes far fewer wrong values, but it is much slower than a simple script. One damaged day of about 500 shop orders takes about a second.

---

## 1. Accuracy

The data was damaged on purpose, so the right answers are known.

### Shop orders (1,400 generated days, 20 random seeds)

The six planned kinds of damage, 240 damaged days:

| Measure | AutoHeal | Normal cleaning |
|---|---|---|
| Damage found (recall) | **99.96%** | – |
| False detections | **0** | – |
| Right cause named | **97.5%** | – |
| Damage repaired correctly without a person | **70.4%** | 12.4% |
| Automatic repairs that were wrong | **0.08%** | not measured |
| Wrong values per loaded damaged day | **0.03** | 78.7 |
| Damaged days it could load | **100%** | 66.7% |
| Correct values in the loaded data | **99.92%** | 98.15% |

Most of the other 30% is caution: AutoHeal asks a person, writes "unknown", or sets the order aside. In 29 of the 240 days, a person first had to confirm a renamed column.

### Real shop orders (31,445 orders from 20 days, damaged on purpose)

| Measure | AutoHeal | Normal cleaning |
|---|---|---|
| Correct values | **99.95%** | 98.24% |
| Wrong values written | **49** | 4,845 |
| Copies left behind | **0** | 160 |
| Orders kept | 98.93% | **99.43%** |

### Any table (5 public datasets the method was not adjusted for, 20 tests each)

| Dataset | Damaged cells and rows | Repaired correctly | Asked or left empty | Repaired wrongly | Wrong values left without a warning, per test: AutoHeal / normal |
|---|---|---|---|---|---|
| Diamonds | 9,615 | 54.1% | 44.8% | 0.0% | **5.4** / 568.0 |
| Cars | 742 | 48.5% | 50.8% | 0.7% | **0.2** / 27.8 |
| Penguins | 659 | 60.5% | 38.4% | 1.1% | **0.4** / 20.1 |
| Taxi trips | 10,000 | 73.2% | 24.9% | 0.8% | **9.6** / 2,381.4 |
| Restaurant tips | 460 | 39.3% | 60.6% | 0.0% | **0.0** / 33.4 |
| **All together** | **21,476** | **62.7%** | **35.9%** | **0.4%** | **3.1** / 606.1 |

The rest was missed. Much of the high number for normal cleaning comes from cutting off high and low numbers, which also changes correct values.

### What it does not find

| Damage that looks normal (shop orders) | Found |
|---|---|
| Wrong but valid country | 98.3% (sent to a person) |
| Doubled price, or quantity 3 too high | **0%** |
| Copy sent 3–10 minutes later | **0%** |

---

## 2. Speed

Laptop: Intel Core i5-13450HX (10 cores), 24 GB memory, Windows 11, Python 3.13. Measured on 24 December 2026 while other programs were open. Each case was timed 3 times and the middle time taken. The whole test was run twice; where the two runs differ, both times are shown. Only the repair is timed: no reading of files, internet, database or Power BI.

The times depend on how busy the computer is. In a later single check under a heavier load, some cases took up to about 3 times as long (10,782 rows: 20 s).

### Shop orders, one damaged day

| Rows | AutoHeal | Rows per second | Normal cleaning |
|---|---|---|---|
| 560 | 0.9–1.3 s | 430–600 | under 0.02 s |
| 2,187 | 1.7–2.2 s | 1,000–1,300 | 0.02 s |
| 10,782 | 5.4–8.2 s | 1,300–2,000 | 0.03–0.05 s |
| 53,572 (timed in one run only) | 43 s | 1,200 | 0.14 s |

### Any table

| Dataset | Rows × columns | AutoHeal | Normal cleaning |
|---|---|---|---|
| Restaurant tips | 248 × 7 | 0.6 s | 0.01 s |
| Penguins | 351 × 7 | 1.1–1.2 s | under 0.02 s |
| Cars | 406 × 9 | 1.3–1.5 s | under 0.03 s |
| Titanic | 800 × 15 | 2.2–2.8 s | under 0.03 s |
| Insurance | 1,364 × 7 | 2.3–2.5 s | 0.02–0.06 s |
| Weather | 1,490 × 6 | 1.0–1.1 s | under 0.02 s |
| Diamonds | 5,100 × 10 | 9.1–10.5 s | 0.06–0.07 s |
| Taxi trips | 5,100 × 14 | 11.0 s | 0.07–0.09 s |

### Longer runs, from the earlier reports

| Test | Time |
|---|---|
| One full pipeline run for one generated day, without internet and Power BI (average of 1,400) | 1.5 s, of which 1.3 s is AutoHeal |
| One year of real orders as received (513,530 orders, 305 days) | 57–103 s in different runs, about 5,000–9,000 orders per second |
| 14 real days through the full pipeline, with internet and waiting times | 29 s |

The real year is faster per order because it was not damaged further, so fewer missing values have to be predicted.

### Why is AutoHeal slower?

Mainly because of missing values. It hides some known values, tries several methods on them (including a Random Forest), and uses the best one. Normal cleaning only fills in an average. Filling missing values took about 80% of the repair time for shop orders, and 94–99% for the four other tables that were checked (tips, taxi trips, diamonds, insurance). The second check of every repair took only 1–5% of the time for shop orders, and less for the other tables. For a daily file this costs seconds. For very large files, speed is a real limit: above about 10,000 orders in one day, the time grows faster than the number of orders.

---

## 3. Repeat it

```bash
python experiments/evaluate.py                                                         # accuracy, shop orders
python experiments/evaluate_anydata.py data/test_datasets/unseen/*.csv --seeds 20      # accuracy, any table
python experiments/test_real_data.py                                                   # real shop orders, accuracy and speed
python experiments/benchmark_speed.py                                                  # speed, 2-3 minutes
python experiments/benchmark_speed.py --full                                           # speed, also 50,000 orders
```

The datasets are not on GitHub. Insurance, weather, Titanic and the five seaborn example datasets are public; put them as CSV files in `data/test_datasets/`. The first run of `test_real_data.py` needs `--xlsx` with the [UCI Online Retail](https://archive.ics.uci.edu/dataset/352/online+retail) file.

More detail: [evaluation report](Evaluation_Report.md) · [final test report](Final_Test_Report.md) · [guide for any table](../guides/Any_Data_Guide.md)
