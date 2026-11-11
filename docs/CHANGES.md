# AutoHeal: Change Notes

## 2026-11-12: Tested on real data, faster and more accurate

Full details: [Improvements_and_Real_Data_Results.md](Improvements_and_Real_Data_Results.md)

- Tested on the UCI Online Retail dataset: 513,530 real orders over 305 days
- One full year now cleans in 59 seconds, about 49× faster than before (about 48 minutes)
- Fixed 4 problems found by real data: crash on triple copies, negative numbers "fixed", normal wholesale sizes called too big, re-check stricter than the first check
- On real data, AutoHeal wrote 49 wrong values; normal cleaning wrote 4,845
- All 44 tests pass; fake-data demo results unchanged

## 2026-11-09: Better bad-day detection

### What changed
| Change | File | Why |
|---|---|---|
| Train on 180 days instead of 30 | `run_experiment.py` | 30 days is too little history to learn what normal looks like |
| Compare order counts with the same kind of day (weekday or weekend) | `pipeline/healing/detection.py` | Busy weekends were hiding lost orders |
| With 100+ days of history, flag a batch below the lowest 1% of normal days | `pipeline/healing/detection.py` | The old cut-off got harder to reach as history grew |
| Pass the batch date to the detector | `pipeline/healing/engine.py`, `build_baseline.py` | It needs the date to know the day type |
| Fix a crash when copying a row with a damaged date | `pipeline/faults.py` | Found while testing many days |
| Update results | `README.md`, `docs/Phase2_AI_Diagnosis_Self_Healing.md` | Keep the documents accurate |

### Before and after
The Isolation Forest working alone, tested on 200 new normal days and 50 bad days of each type:

| Problem | Before (30 days) | After (180 days) |
|---|---|---|
| Mixed data problems | 100% | 100% |
| Crazy prices and quantities | 54% | 98% |
| Lost orders | 38% | 90% |
| Real price rises | 14% | 28% |
| False alarms on normal days | 0.5% | 0% |

With the backup z-score check, the system catches 100% of mixed problems, outliers and lost orders, and 98% of price rises.

### Other findings
- Adding days without the other two changes made the Isolation Forest worse.
- 365 days added false alarms (1.5%), so 180 days is the chosen setting.
- AutoHeal still wrote 0 wrong values in the 6-day demo. Rule-based cleaning wrote 39-113 on the days it could process.

### Test results
44 tests passed, and the optional Spark test passed. The full 180-day experiment ran with Spark.

### Still weak
- The Isolation Forest alone catches only 28% of price rises. The z-score and drift checks cover these.
- The data is synthetic, so results on real data may differ.
