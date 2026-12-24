"""Turn the raw evaluation tables (made by experiments/evaluate.py) into the result tables for the report.

  summarise      every metric: average over the seeds, with a 95% confidence interval
  by_fault_type  one row per kind of fault
  by_scenario    one row per scenario and kind of day
"""
import pandas as pd

from pipeline.faults import HARD_SCENARIOS
from pipeline.metrics import OUTCOMES, mean_and_ci, percent, precision_recall_f1

# When the source really changed, AutoHeal should raise an alarm that names one of these numbers
SOURCE_CHANGES = {"price_drift": ["mean_price_usd", "unit_price_usd"], "volume_drop": ["row_count"]}


def share(mask):
    """Percentage of True values."""
    return percent(int(mask.astype(bool).sum()), len(mask))


def alarm_metrics(runs):
    """Whole-day alarms for one seed: did AutoHeal notice the price rise and the lost orders?"""
    alarm = runs["detector_alarm"] | runs["drift_alarm"]
    changed = runs["scenario"].isin(list(SOURCE_CHANGES))
    healthy = runs["scenario"] == "healthy"
    hits = int((alarm & changed).sum())
    false_alarms = int((alarm & healthy).sum())
    precision, recall, f1 = precision_recall_f1(hits, false_alarms, int(changed.sum()) - hits)

    right = 0
    for row in runs[alarm & changed].to_dict("records"):
        if any(name in row["named"] for name in SOURCE_CHANGES[row["scenario"]]):
            right += 1
    return {"Alarm recall (%)": recall, "Alarm precision (%)": precision, "Alarm F1 (%)": f1,
            "Alarm on healthy days (%)": percent(false_alarms, int(healthy.sum())),
            "Alarm names the right change (%)": percent(right, hits)}


def repair_metrics(runs, faults, false_detections):
    """Detection, diagnosis, repair and recovery for one seed of the steady shop."""
    m = {}
    subtle = faults[faults["cause"] == "subtle"]
    m["Subtle faults noticed (%)"] = share(subtle["found"])

    # everything below is about the 6 planned scenarios only
    hard = list(HARD_SCENARIOS)
    runs = runs[~runs["scenario"].isin(hard)]
    faults = faults[~faults["scenario"].isin(hard)]
    false_detections = false_detections[~false_detections["scenario"].isin(hard)]
    damaged = runs[runs["scenario"] != "healthy"]
    recovered = damaged[damaged["status"] == "success"]
    injected = faults[~faults["natural"]]
    found = faults[faults["found"]]

    precision, recall, f1 = precision_recall_f1(len(found), len(false_detections), len(faults) - len(found))
    m["Detection precision (%)"] = precision
    m["Detection recall (%)"] = recall
    m["Detection F1 (%)"] = f1
    m["Diagnosis: right fault type (%)"] = share(found["type_right"])
    m["Diagnosis: right cause (%)"] = share(found["cause_right"])
    for outcome in OUTCOMES:
        m["Injected faults: " + outcome + " (%)"] = share(injected["outcome"] == outcome)
    m["Injected faults: fixed by normal cleaning (%)"] = share(injected["baseline_fixed"])
    m["False repair rate (%)"] = percent(runs["wrong_repairs"].sum() + runs["unneeded_repairs"].sum(),
                                         runs["auto_repairs"].sum())
    m["Damaged days loaded (%)"] = share(damaged["status"] == "success")
    m["Damaged days loaded without approval (%)"] = percent(int((~recovered["needed_approval"]).sum()), len(damaged))
    m["Damaged days loaded by normal cleaning (%)"] = share(~damaged["baseline_failed"].astype(bool))
    m["MTTR, machine time (s)"] = recovered["recovery_s"].mean()
    m["AutoHeal share of run time (%)"] = percent(runs["heal_s"].sum(), runs["run_s"].sum())
    m["Rows waiting for a person (%)"] = percent(damaged["rows_pending"].sum(), damaged["rows_in"].sum())
    for name, title in [("autoheal", "AutoHeal"), ("baseline", "normal cleaning")]:
        m["Correct cells, " + title + " (%)"] = damaged[name + "_cell_accuracy_pct"].astype(float).mean()
        m["Wrong values per damaged day, " + title] = damaged[name + "_wrong_cells"].astype(float).mean()
    return m


def summarise(runs, faults, false_detections):
    rows = []
    for shop in ["steady", "varied"]:
        per_seed = []
        for seed in runs["seed"].unique():
            r, f, d = [t[(t["shop"] == shop) & (t["seed"] == seed)] for t in [runs, faults, false_detections]]
            metrics = alarm_metrics(r)
            if shop == "steady":        # the varied shop only tests the alarms
                metrics.update(repair_metrics(r, f, d))
            per_seed.append(metrics)
        table = pd.DataFrame(per_seed).astype(float)
        for name in table.columns:
            mean, low, high = mean_and_ci(table[name].tolist())
            if low is not None and "(%)" in name:      # a percentage cannot leave 0-100
                low = max(low, 0.0)
                high = min(high, 100.0)
            rows.append({"shop": shop, "metric": name, "mean": mean, "ci_low": low, "ci_high": high,
                         "lowest_seed": table[name].min(), "highest_seed": table[name].max()})
    return pd.DataFrame(rows).round(3)


def by_fault_type(faults, false_detections):
    """All seeds of the steady shop together (the varied shop has no damaged cells)."""
    rows = []
    faults = faults[faults["shop"] == "steady"]
    false_detections = false_detections[false_detections["shop"] == "steady"]
    for issue, group in faults.groupby("issue_type"):
        found = group[group["found"]]
        injected = group[~group["natural"]]
        wrong = int((false_detections["issue_type"] == issue).sum())
        precision, recall, f1 = precision_recall_f1(len(found), wrong, len(group) - len(found))
        row = {"issue_type": issue, "faults": len(group), "precision_pct": precision, "recall_pct": recall,
               "f1_pct": f1, "right_cause_pct": share(found["cause_right"]), "injected": len(injected)}
        for outcome in OUTCOMES:
            row[outcome + "_pct"] = share(injected["outcome"] == outcome)
        row["baseline_fixed_pct"] = share(injected["baseline_fixed"])
        rows.append(row)
    return pd.DataFrame(rows).round(2)


def by_scenario(runs):
    """All seeds together."""
    rows = []
    for (shop, scenario, kind), group in runs.groupby(["shop", "scenario", "day_kind"]):
        rows.append({"shop": shop, "scenario": scenario, "day_kind": kind, "days": len(group),
                     "loaded_pct": share(group["status"] == "success"),
                     "needed_approval": int(group["needed_approval"].sum()),
                     "detector_alarm_pct": share(group["detector_alarm"]),
                     "drift_alarm_pct": share(group["drift_alarm"]),
                     "any_alarm_pct": share(group["detector_alarm"] | group["drift_alarm"]),
                     "mean_recovery_s": group["recovery_s"].mean(),
                     "autoheal_wrong_total": group["autoheal_wrong_cells"].astype(float).sum(),
                     "baseline_wrong_total": group["baseline_wrong_cells"].astype(float).sum()})
    return pd.DataFrame(rows).round(2)
