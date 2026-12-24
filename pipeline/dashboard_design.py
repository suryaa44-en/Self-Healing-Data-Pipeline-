"""What is on the Power BI dashboard. pipeline/dashboard.py turns this list into Power BI files.

How a chart type is chosen: write down the question first, the question decides the chart.
    How much is it right now?             card     (one big number)
    How does it change over time?         line
    Which one is bigger?                  bar      (columns when the names are short)
    How is each total split up?           stacked bar
    What are the exact details?           table

Colours: blue = AutoHeal or "after", grey = normal cleaning or "before".

To change the dashboard: edit this file and run  python reports/build_dashboard.py
"""

# ---- 1. the tables: CSV file -> columns the dashboard needs, and their types ------------------------

TABLES = {
    "quality_scores": {"batch_date": "date", "score_before": "decimal", "score_after": "decimal",
                       "rows_in": "whole", "rows_out": "whole"},
    "repair_log": {"batch_date": "date", "order_id": "text", "column_name": "text", "issue_type": "text",
                   "diagnosis": "text", "action": "text", "old_value": "text", "new_value": "text",
                   "confidence": "decimal", "decision": "text"},
    "review_queue": {"batch_date": "date", "order_id": "text", "column_name": "text", "issue_type": "text",
                     "original_value": "text", "proposed_value": "text", "diagnosis": "text", "status": "text"},
    "batch_monitoring": {"batch_date": "date", "source": "text", "row_count": "whole", "anomaly_score": "decimal",
                         "threshold": "decimal", "is_anomaly": "decimal", "detected_by": "text"},
    "drift_checks": {"batch_date": "date", "column_name": "text", "psi": "decimal", "drifted": "whole"},
    "daily_sales_summary": {"batch_date": "date", "category": "text", "country": "text", "orders": "whole",
                            "revenue_usd": "decimal", "profit_usd": "decimal"},
    "method_comparison": {"scenario": "text", "description": "text", "autoheal_wrong_cells": "decimal",
                          "baseline_wrong_cells": "decimal", "autoheal_rows_retained_pct": "decimal",
                          "baseline_rows_retained_pct": "decimal", "autoheal_status": "text",
                          "baseline_status": "text"},
    "evaluation_summary": {"shop": "text", "metric": "text", "mean": "decimal"},
    "evaluation_by_fault": {"issue_type": "text", "fixed_pct": "decimal", "held_pct": "decimal",
                            "unknown_pct": "decimal", "set_aside_pct": "decimal", "wrong_pct": "decimal",
                            "missed_pct": "decimal", "baseline_fixed_pct": "decimal"},
}

# These tables have one row (or more) per day, so the date filter works on them.
DATED_TABLES = ["quality_scores", "repair_log", "review_queue", "batch_monitoring", "drift_checks",
                "daily_sales_summary"]

# ---- 2. the measures: name -> (table it belongs to, DAX formula, number format) --------------------

PERCENT = '0.0"%"'
SMALL_PERCENT = '0.00"%"'
NUMBER = "#,0"
MONEY = '"$"#,0'


def evaluation_metric(name):
    """DAX for one number out of the evaluation table."""
    return ('CALCULATE(AVERAGE(evaluation_summary[mean]), evaluation_summary[metric] = "' + name + '", '
            'evaluation_summary[shop] = "steady")')


MEASURES = {
    "Quality before": ("quality_scores", "AVERAGE(quality_scores[score_before])", PERCENT),
    "Quality after": ("quality_scores", "AVERAGE(quality_scores[score_after])", PERCENT),
    "Orders checked": ("quality_scores", "SUM(quality_scores[rows_in])", NUMBER),
    "Problems found": ("repair_log", "COUNTROWS(repair_log)", NUMBER),
    "Fixed automatically": ("repair_log",
                            'CALCULATE(COUNTROWS(repair_log), repair_log[decision] = "auto_applied") + 0', NUMBER),
    "Average confidence": ("repair_log", "100 * AVERAGE(repair_log[confidence])", PERCENT),
    "Waiting for a person": ("review_queue",
                             'CALCULATE(COUNTROWS(review_queue), review_queue[status] = "pending") + 0', NUMBER),
    # no "+ 0" here: rows with nothing waiting then disappear from the table
    "Items waiting": ("review_queue", 'CALCULATE(COUNTROWS(review_queue), review_queue[status] = "pending")', NUMBER),
    "Orders received": ("batch_monitoring",
                        'CALCULATE(SUM(batch_monitoring[row_count]), batch_monitoring[source] = "run")', NUMBER),
    "Bad days flagged": ("batch_monitoring",
                         'CALCULATE(COUNTROWS(batch_monitoring), batch_monitoring[source] = "run", '
                         'batch_monitoring[is_anomaly] = 1) + 0', NUMBER),
    # the detector gives lower scores to stranger days; the minus sign makes "higher = stranger"
    "How strange": ("batch_monitoring",
                    '-1 * CALCULATE(AVERAGE(batch_monitoring[anomaly_score]), batch_monitoring[source] = "run")',
                    "0.00"),
    "Alarm limit": ("batch_monitoring",
                    '-1 * CALCULATE(AVERAGE(batch_monitoring[threshold]), batch_monitoring[source] = "run")', "0.00"),
    "Size of change (PSI)": ("drift_checks",
                             "CALCULATE(MAX(drift_checks[psi]), drift_checks[drifted] = 1)", "0.00"),
    "Revenue": ("daily_sales_summary", "SUM(daily_sales_summary[revenue_usd])", MONEY),
    "Profit": ("daily_sales_summary", "SUM(daily_sales_summary[profit_usd])", MONEY),
    "Orders sold": ("daily_sales_summary", "SUM(daily_sales_summary[orders])", NUMBER),
    "Wrong values, AutoHeal": ("method_comparison", "SUM(method_comparison[autoheal_wrong_cells])", NUMBER),
    "Wrong values, normal cleaning": ("method_comparison", "SUM(method_comparison[baseline_wrong_cells])", NUMBER),
    "Orders kept, AutoHeal": ("method_comparison", "AVERAGE(method_comparison[autoheal_rows_retained_pct])", PERCENT),
    "Orders kept, normal cleaning": ("method_comparison", "AVERAGE(method_comparison[baseline_rows_retained_pct])",
                                     PERCENT),
    "Detection F1": ("evaluation_summary", evaluation_metric("Detection F1 (%)"), SMALL_PERCENT),
    "Right cause found": ("evaluation_summary", evaluation_metric("Diagnosis: right cause (%)"), PERCENT),
    "Faults fixed": ("evaluation_summary", evaluation_metric("Injected faults: fixed (%)"), PERCENT),
    "Wrong repairs": ("evaluation_summary", evaluation_metric("False repair rate (%)"), SMALL_PERCENT),
    "Recovery time": ("evaluation_summary", evaluation_metric("MTTR, machine time (s)"), '0.0" s"'),
    "Alarm result": ("evaluation_summary",
                     'CALCULATE(AVERAGE(evaluation_summary[mean]), '
                     'KEEPFILTERS(LEFT(evaluation_summary[metric], 5) = "Alarm"))', "0.0"),
    "Fixed": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[fixed_pct])", PERCENT),
    "Sent to a person": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[held_pct])", PERCENT),
    "Marked unknown": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[unknown_pct])", PERCENT),
    "Set aside": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[set_aside_pct])", PERCENT),
    "Wrong": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[wrong_pct])", PERCENT),
    "Missed": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[missed_pct])", PERCENT),
    "Fixed by AutoHeal": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[fixed_pct])", PERCENT),
    "Fixed by normal cleaning": ("evaluation_by_fault", "AVERAGE(evaluation_by_fault[baseline_fixed_pct])", PERCENT),
}

# ---- 3. the pages ----------------------------------------------------------------------------------


def card(measure):
    return {"type": "card", "values": [measure]}


def chart(kind, question, by, *measures):
    """kind: line, bar, column or stacked bar.  by: the column on the axis."""
    return {"type": kind, "question": question, "by": by, "values": list(measures)}


def table(question, *fields):
    return {"type": "table", "question": question, "values": list(fields)}


def matrix(question, rows, columns, measure):
    return {"type": "matrix", "question": question, "by": rows, "columns": columns, "values": [measure]}


def date_filter():
    return {"type": "filter", "question": "Choose dates", "values": ["Dates[Date]"]}


# Each page is a list of rows: (height, visuals from left to right). Visuals in a row share the width.
PAGES = {
    "AutoHeal overview": [
        (112, [card("Quality before"), card("Quality after"), card("Problems found"), card("Fixed automatically"),
               card("Waiting for a person"), date_filter()]),
        (252, [chart("line", "Does AutoHeal improve the data every day?", "Dates[Date]",
                     "Quality before", "Quality after")]),
        (252, [chart("bar", "Which problems happen most?", "repair_log[issue_type]", "Problems found"),
               chart("bar", "What did AutoHeal do about them?", "repair_log[decision]", "Problems found")]),
    ],
    "Repairs": [
        (250, [chart("bar", "How sure is AutoHeal for each problem?", "repair_log[issue_type]", "Average confidence"),
               table("What is waiting for a person?", "review_queue[batch_date]", "review_queue[order_id]",
                     "review_queue[issue_type]", "review_queue[original_value]", "review_queue[proposed_value]",
                     "Items waiting")]),
        (382, [table("What was repaired, and why?", "repair_log[batch_date]", "repair_log[order_id]",
                     "repair_log[column_name]", "repair_log[issue_type]", "repair_log[old_value]",
                     "repair_log[new_value]", "repair_log[decision]", "repair_log[diagnosis]",
                     "Average confidence")]),
    ],
    "Monitoring": [
        (112, [card("Orders checked"), card("Bad days flagged"), date_filter()]),
        (252, [chart("line", "Did all the orders arrive?", "Dates[Date]", "Orders received")]),
        (252, [chart("line", "How strange was each checked day? (above the limit = alarm)", "Dates[Date]",
                     "How strange", "Alarm limit"),
               table("Where did the data change?", "drift_checks[batch_date]", "drift_checks[column_name]",
                     "Size of change (PSI)")]),
    ],
    "AutoHeal vs normal cleaning": [
        (310, [chart("column", "Who writes fewer wrong values?", "method_comparison[scenario]",
                     "Wrong values, AutoHeal", "Wrong values, normal cleaning"),
               chart("column", "Who keeps more orders? (%)", "method_comparison[scenario]",
                     "Orders kept, AutoHeal", "Orders kept, normal cleaning")]),
        (322, [table("What happened on each problem day?", "method_comparison[scenario]",
                     "method_comparison[description]", "method_comparison[autoheal_status]",
                     "method_comparison[baseline_status]", "Wrong values, AutoHeal",
                     "Wrong values, normal cleaning")]),
    ],
    "Evaluation (20 test shops)": [
        (112, [card("Detection F1"), card("Right cause found"), card("Faults fixed"), card("Wrong repairs"),
               card("Recovery time")]),
        (340, [chart("stacked bar", "What happened to each kind of fault? (%)", "evaluation_by_fault[issue_type]",
                     "Fixed", "Sent to a person", "Marked unknown", "Set aside", "Wrong", "Missed"),
               chart("bar", "How much is fixed without a person? (%)", "evaluation_by_fault[issue_type]",
                     "Fixed by AutoHeal", "Fixed by normal cleaning")]),
        (164, [matrix("Do the bad-day alarms work in both shops? (%)", "evaluation_summary[metric]",
                      "evaluation_summary[shop]", "Alarm result")]),
    ],
    "Sales": [
        (112, [card("Revenue"), card("Profit"), card("Orders sold"), date_filter()]),
        (252, [chart("line", "How do sales change over time?", "Dates[Date]", "Revenue")]),
        (252, [chart("bar", "Which category sells most?", "daily_sales_summary[category]", "Revenue"),
               chart("bar", "Which country buys most?", "daily_sales_summary[country]", "Revenue")]),
    ],
}

# ---- 4. the colours --------------------------------------------------------------------------------

BLUE = "#257DE0"
GREY = "#9AA0A6"
COLOURS = {     # every measure that is not listed here is blue
    "Quality before": GREY, "Alarm limit": GREY, "Wrong values, normal cleaning": GREY,
    "Orders kept, normal cleaning": GREY, "Fixed by normal cleaning": GREY,
    "Sent to a person": "#F47230",    # orange
    "Marked unknown": "#00B894",      # green-blue
    "Set aside": "#F2A600",           # yellow
    "Wrong": "#EC4647",               # red
    "Missed": "#6A4CE2",              # violet
}
