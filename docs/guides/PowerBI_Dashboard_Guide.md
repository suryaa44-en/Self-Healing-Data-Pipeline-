# AutoHeal: Power BI Dashboard Guide

The dashboard is built by code. Nobody drags charts by hand.

```
pipeline run ──► data/powerbi/*.csv ──────────────► Power BI reads these (press Refresh)
      │
      └─ first run only ──► dashboard/powerbi/AutoHeal.pbip   (pages, charts, formulas)
                              ▲
             pipeline/dashboard_design.py  says WHAT to show
             pipeline/dashboard.py         writes it in Power BI's own file format
```

## Use it, step by step

1. Install **Power BI Desktop** (free, Windows, Microsoft Store).
2. Make the data: `python experiments/run_experiment.py` (demo). For the Evaluation page also run `python experiments/evaluate.py`.
3. Build and open the dashboard: `python reports/build_dashboard.py --open`
4. In Power BI, press **Refresh now** in the bar at the top (or **Home → Refresh**). The charts fill in.
5. After later pipeline runs, only press **Refresh**.

To show it on another computer, run step 3 there: the project stores the full path of that computer's data folder. Or use **File → Save as → .pbix**, which keeps the loaded data inside one file.

## How the charts are chosen

A person decides the questions; the kind of question decides the chart.

| The question is about... | Chart | Example |
|---|---|---|
| one number right now | card | Quality after: 100% |
| change over time | line | Does AutoHeal improve the data every day? |
| which is bigger | bar / column | Which problems happen most? |
| how a total splits up | stacked bar | What happened to each kind of fault? |
| exact details | table | What was repaired, and why? |

Three more rules:
- The title of each chart is the question it answers.
- Colours keep their meaning on every page: **blue** = AutoHeal / after, **grey** = normal cleaning / before.
- No pie or donut charts: lengths are easier to compare than angles.

## The pages

| Page | Main question | Data |
|---|---|---|
| AutoHeal overview | Is the data healthy, and what did AutoHeal do? | `quality_scores`, `repair_log`, `review_queue` |
| Repairs | What was changed, why, and what waits for a person? | `repair_log`, `review_queue` |
| Monitoring | Did all orders arrive, and was any day strange? | `batch_monitoring`, `drift_checks` |
| AutoHeal vs normal cleaning | Is AutoHeal better than simple rules? | `method_comparison` |
| Evaluation (20 test shops) | How well does it work over 20 random shops? | `evaluation_summary`, `evaluation_by_fault` |
| Sales | What does the clean data tell the business? | `daily_sales_summary` |

A page is left out while its data does not exist. Run `reports/build_dashboard.py` again once it does.

## Change the dashboard

Edit `pipeline/dashboard_design.py`, close Power BI, run `python reports/build_dashboard.py --open`, press Refresh.

Each chart is one entry in the list: type, question, what to group by, what to measure.

```python
chart("bar", "Which country buys most?", "daily_sales_summary[country]", "Revenue")
```

You can also edit by hand inside Power BI. Pipeline runs never overwrite the dashboard, but **`reports/build_dashboard.py` does**, so save a copy first if you edited by hand.

## If something looks wrong

| You see | Do this |
|---|---|
| (Blank) on every chart | Press **Refresh now** |
| "Could not find file" | The project folder was moved: run `reports/build_dashboard.py` again |
| A page is missing | Its data was not made yet: run `experiments/run_experiment.py` / `experiments/evaluate.py`, then `reports/build_dashboard.py` |
