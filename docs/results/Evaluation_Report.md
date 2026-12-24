# AutoHeal: Evaluation Report (Phase 3)

Date: 23 December 2026. Command: `python experiments/evaluate.py` (5–7 minutes on a 10-core laptop).

The Phase 2 demo ran each problem day once. This evaluation repeats the experiment with **20 random seeds** and reports the metrics promised in the project plan. Each seed is a different shop: other products, other orders, other damage.

---

## 1. Summary

| Metric (planned scenarios) | AutoHeal, mean of 20 seeds | 95% interval |
|---|---|---|
| Detection precision | **100%** | no false detections |
| Detection recall | **99.96%** | 99.92 – 100 |
| Detection F1 | **99.98%** | 99.96 – 100 |
| Diagnosis: right fault type | **100%** | – |
| Diagnosis: right cause | **97.5%** | 96.8 – 98.3 |
| Auto-heal success rate | **70.4%** | 69.7 – 71.1 |
| False repair rate | **0.08%** (8 of 9,944 automatic repairs) | 0.02 – 0.14 |
| MTTR (machine time) | **2.0 s** | 1.7 – 2.3 |
| Wrong values written per damaged day | **0.03** (normal cleaning: 78.7) | 0.01 – 0.06 |

Limits (section 5):
1. In a shop with festival, sale and slow days, **83%** of price-rise and lost-order days are noticed (55% before the calendar was added). It needs at least 4 past festivals to work well.
2. Of the **wrong values that look normal**, only wrong countries are noticed.
3. AutoHeal takes about **84% of the run time**. The plan asked for less than 10%.

---

## 2. How it was tested

For each seed:
1. Make 180 past days and train the bad-day detector.
2. Run 21 healthy days. Any alarm here is a false alarm.
3. Damage 14 of those days and run them again. The warehouse is put back to healthy before each one, so one damaged day cannot affect the next.
4. Compare AutoHeal's log with the **answer key**: the exact list of what was broken, and why.

| Shop | Healthy days | Damaged days | Used for |
|---|---|---|---|
| Steady: normal days only, as in Phase 2 | 420 | 240 planned + 40 subtle | Detection, diagnosis, repair, recovery |
| Varied: also festivals (2.5x orders), sales (1.6x orders, 20% off), slow days (0.6x orders) | 420 | 280 (price rise, lost orders) | Whole-day alarms |

Total: 1,400 pipeline days. Repeating a seed gives identical results, apart from timings.

### What each metric means
| Metric | Meaning |
|---|---|
| Precision | Of everything AutoHeal reported, how much was really broken |
| Recall | Of everything broken, how much AutoHeal reported |
| Right cause | It also gave the right reason, e.g. "decimal point shifted" |
| Auto-heal success | Injected faults repaired with no person, and the value is correct |
| False repair rate | Automatic repairs that were wrong or not needed |
| MTTR | Machine time from starting the damaged day until good data is in the warehouse |

---

## 3. Results by type of fault

| Fault | Injected | Recall | Right cause | Fixed automatically | Marked "unknown" | Sent to a person | Set aside | Wrong | Fixed by normal cleaning |
|---|---|---|---|---|---|---|---|---|---|
| Exact duplicate | 2,000 | 100% | 100% | **100%** | – | – | – | 0% | 50% |
| Badly written value | 2,400 | 100% | 100% | **100%** | – | – | – | 0% | 0.5% |
| Renamed column | 240 | 100% | 100% | **83.8%** | – | 16.3% | – | 0% | 0% |
| Near duplicate | 640 | 99.5% | 100% | **50.8%** | – | 48.8% | – | 0% | 0% |
| Extreme value | 2,160 | 100% | 99.5% | **48.3%** | – | 51.3% | 0.5% | 0% | 1.1% |
| Missing value | 2,400 | 99.95% | 93.2% | **40.0%** | 36.1% | 19.1% | 4.5% | 0.33% | 7.6% |

Recall and "right cause" also count missing payment methods and duplicates that the generated days had before any damage.

**Why is success 70% and not 100%?** The rest is mostly caution, not mistakes:
- An impossible quantity (999) or a missing quantity cannot be worked out from other data, so a person decides.
- A missing customer or payment method is marked "unknown" instead of guessed.
- Only 0.08% of injected faults got a wrong value and 0.03% were missed.

**The 8 wrong repairs** were all missing countries. Germany and France both use the euro, so the currency does not settle which one it is.

**Normal cleaning** fixed 12.4% of the same faults. It could not load any day with renamed columns (one third of the damaged days).

---

## 4. Recovery

| Measure | AutoHeal | Normal cleaning |
|---|---|---|
| Damaged days loaded | **100%** | 66.7% |
| Loaded without any approval | 87.9% | 66.7% |
| Correct values in the loaded data | **99.92%** | 98.15% |
| Rows waiting for a person | 1.6% | 0% (it guesses) |

MTTR was measured with 8 tests running at once, so it depends on how busy the laptop is: the first evaluation measured 1.3 s, and so did one seed run alone. It leaves out internet time, the Power BI step, and **the time a person takes to approve**, which cannot be measured here. In 29 of the 240 planned damaged days, a renamed column needed approval first.

---

## 5. Two weak points, and the fixes

The first evaluation showed two weak points. Both were fixed and the same 20 seeds were run again. The fixes were tried out on other seeds first, so these numbers are a fair test.

### 5.1 Festival and sale days
**Problem:** after seeing festivals and slow days, the detector no longer found a day with 60% of its orders missing strange. It also raised alarms on festivals and sales, when nothing was broken.

**Fix:** the settings file now has a `calendar` of festival and sale days. The detector compares a festival with past festivals and a sale with past sales, as it already did for weekends. Slow days are not in the calendar, because nobody knows them in advance.

| Varied shop | Before | After |
|---|---|---|
| Lost-order days noticed | 14.3% | **65.7%** |
| Price-rise days noticed | 96.4% | **100%** |
| Both together (recall) | 55.4% | **82.9%** (72.7 – 93.1) |
| Precision of the alarms | 80.7% | **93.5%** |
| F1 | 65.2% | **86.6%** |
| False alarms on healthy days | 9.3% | **3.6%** |
| – on festival days | 17 of 18 | 7 of 18 |
| – on sale days | 19 of 24 | **0 of 24** |
| – on slow days | 2 of 21 | 6 of 21 |

**What is still missed:** the detector needs at least 4 past festivals to learn what a festival looks like.

| Festivals in the 180 past days | Shops | Lost-order days noticed | Detector false alarms on festivals |
|---|---|---|---|
| 4 or more | 13 | **93.4%** | **0 of 12** |
| Fewer than 4 | 7 | 14.3% | 6 of 6 |

Slow days are flagged a little more often now. They really are unusual and are not in the calendar, so a person should look.

**Next idea:** leave festivals out of the training until there are 4 of them. This needs testing on new seeds.

### 5.2 Country and currency that do not fit
**Problem:** a separate "subtle" test injected 1,600 errors that look normal, and AutoHeal noticed 0%.

**Fix:** a new step checks that country and currency fit (UK must be in GBP). If not, one of the two is wrong and AutoHeal cannot know which, so a person decides.

| Subtle error | Injected | Noticed before | Noticed after |
|---|---|---|---|
| Wrong but valid country | 400 | 0% | **98.3%** (all sent to a person) |
| Doubled price, or quantity 3 too high | 800 | 0% | 0% |
| Duplicate sent 3–10 minutes later | 400 | 0% | 0% |

- The 7 missed countries were France changed to Germany. Both use the euro.
- There were no false detections.
- The check is a setting (`check_country_currency`). It is off for the real UK shop, which charges every country in pounds.

The other subtle errors are still a limit. The planned faults are the kinds AutoHeal was built to catch, so near-perfect detection is expected there. It does not mean every possible error is found.

### Nothing else got worse
- All repairs on the planned scenarios are identical before and after.
- The full year of real data (513,530 orders) gives exactly the same results as before.

### 5.3 AutoHeal's share of the run time
AutoHeal takes about 84% of the measured run time (without internet and Power BI), or one to two seconds per day here. The planned limit (NFR4) was less than 10%. The other steps are very quick, so a percentage is hard to meet. A limit in seconds per 1,000 orders would be a fairer requirement.

### 5.4 Still generated data
An answer key is only possible with generated damage. Results on real shop data are in [Final_Test_Report.md](Final_Test_Report.md).

---

## 6. Files

Saved in `data/evaluation/`. The `evaluation_*` files are also copied to `data/powerbi/`, now and after every pipeline run.

| File | Contents |
|---|---|
| `evaluation_summary.csv` | Every metric: mean, 95% interval, lowest and highest seed |
| `evaluation_by_fault.csv` | Section 3 |
| `evaluation_by_scenario.csv` | Alarms, recovery and wrong values per scenario and kind of day |
| `evaluation_runs.csv` | One row per pipeline day |
| `details_faults.csv`, `details_false_detections.csv` | Every single fault, for looking into mistakes |

Quick check with fewer seeds: `python experiments/evaluate.py --seeds 5`
