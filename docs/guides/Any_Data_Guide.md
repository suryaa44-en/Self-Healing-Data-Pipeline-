# AutoHeal for any data

Give it any table: hospital, students, weather, taxis, sales. It finds the problems, fixes what it is sure about, asks you about the rest, and makes a dashboard.

```
any table file ──► 1. READ       CSV, TSV, Excel, JSON or Parquet
                   2. LEARN      what is each column? number, date, category, ID or text. What is normal in it?
                   3. FIND       copies, missing values, wrong formats, typing mistakes, extreme values
                   4. FIX        80% sure or more: fix it.  Less: ask a person, or leave it empty
                   5. CHECK      look at every repair again; undo it if it is not normal
                   6. DASHBOARD  the local AI chooses the charts
```

## Use it

```bash
python heal_any.py patients.csv                      # one file
python heal_any.py my_folder                         # every table in a folder
python heal_any.py march.csv --like february.csv     # also recognise renamed columns
python heal_any.py patients.csv --no-dashboard       # only clean
```

Results are in `data/anydata/<file name>/`. Your own file is never changed.

| File | What is in it |
|---|---|
| `clean.csv` | the repaired table |
| `repairs.csv` | every problem, the reason, and what was done |
| `to_review.csv` | questions for you |

**Answering questions:** open `to_review.csv` in Excel. Type `yes`, `no` or the right value in the column `your_answer`. Save it, close Excel, and run the same command again. Until you answer, the value stays as it was. Row 1 is the first row below the column names; row 0 means the question is about the whole column.

## What it does with each problem

| Problem | How it decides |
|---|---|
| Exact copy of a row | Removed if some column (ID, time, exact amount) tells the rows apart. If not, it asks: two real people can have the same age, sex and class |
| Number written differently (`$1,200`, `70 kg`) | Fixed. Asks if the unit is different from the rest of the column |
| Date written differently | Fixed. For `02/08/2026` it looks at the dates around it. Asks if that does not help |
| Capital letters, typing mistakes (`northast`) | Fixed when it is one letter away from a common value |
| Extreme value (age 4500) | **Always asks.** It suggests 45, but the real value is not in the data |
| Missing value | Hides 25% of the known values and tests several methods on them (most common value, same group, neighbours, Random Forest). Uses the best one if it is right at least 80% of the time. If not, the cell stays empty |
| Renamed column | Compares the names and values with an earlier file |

It is the same idea as the shop version: a confidence for every repair, 0.8 as the limit, and a second check.

## Test results

Clean public datasets were damaged on purpose, 20 times each, so the right answers are known. The method was adjusted on 3 datasets only. The other 5 were kept apart to see how it does on data it was not made for. The first try on them crashed on one column. The crash was fixed, and nothing else in the method was changed after that.

| All damage together | 3 practice datasets | **5 unseen datasets** |
|---|---|---|
| Damaged cells and rows | 6,915 | 21,476 |
| Fixed correctly | 63.3% | **62.7%** |
| Sent to a person | 14.6% | 21.6% |
| Left empty | 20.5% | 14.3% |
| Missed | 1.5% | 1.0% |
| **Repaired wrongly** | 0.1% | **0.4%** |
| Wrong values left without a warning, per test | 1.9 | **3.1** |
| The same for normal cleaning | 211.1 | 606.1 |

Unseen datasets, per kind of damage:

| Damage | Fixed | Asked | Left empty | Missed | Wrong |
|---|---|---|---|---|---|
| Wrong format | 99.8% | 0.1% | – | 0.1% | 0% |
| Typing mistake | 85.3% | 14.0% | – | 0.7% | 0% |
| Missing value | 51.9% | – | 46.7% | – | 1.4% |
| Exact copy | 45.5% | 54.5% | – | – | 0% |
| Extreme value (x100) | – | 91.0% | – | 9.0% | 0% |

Practice: insurance, weather, Titanic. Unseen: penguins, diamonds, cars (mpg), taxis, restaurant tips. Large files were cut to 5,000 rows. A filled number counts as right when it is within 10% of the true one.

"Normal cleaning" fills gaps with the average or most common value and cuts off high and low numbers. That also changes many correct values, which is why its number is so high.

Repeat it: `python experiments/evaluate_anydata.py *.csv --seeds 20`

## Limits

- **Tables only.** No photos, sound, PDF or long texts. For Excel, only the first sheet.
- It does not know the subject. It can see that an age of 4500 is strange, but not that a medicine does not fit an illness.
- Wrong values that look normal (age 45 instead of 54) are not found.
- Extreme but real values also lead to questions. In the 5,000 diamonds there were about 38 needless questions per test.
- With very few rows (less than about 40) it can not learn enough, so it mostly leaves values empty.
- When nearly all values are the same (99% "no"), the common value is filled in. The rare "yes" is then easy to miss.
- It handles one file at a time. The daily pipeline, the festival calendar and the strange-day alarm are only for the shop.
- The damage was made by us. Real data can have other problems.

## The code

| File | What it does |
|---|---|
| `heal_any.py` | the command |
| `pipeline/anydata/files.py` | reads the file |
| `pipeline/anydata/columns.py` | finds out what each column is and what is normal |
| `pipeline/anydata/guess.py` | fills missing values and measures how good the guesses are |
| `pipeline/anydata/healer.py` | find, explain, fix, check again |
| `pipeline/anydata/run.py` | saves the results and reads your answers |
| `pipeline/anydata/faults.py`, `experiments/evaluate_anydata.py` | the test |
