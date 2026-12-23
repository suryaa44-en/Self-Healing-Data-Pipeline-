import json

import pandas as pd
import pytest

from pipeline import ai_dashboard, ollama
from pipeline.ai_questions import choose_charts, describe, problem_with, write_prompt


@pytest.fixture
def patients(tmp_path):
    """A small dataset that has nothing to do with the shop."""
    rows = [{"patient id": 100 + i * 7, "Visit Date": f"{i + 1:02d}/03/2026", "ward": ["heart", "bones"][i % 2],
             "age": 30 + i * i % 17, "bill (USD)": f"${1000 + i * 10:,}", "zip": f"00{i}12"} for i in range(20)]
    file = tmp_path / "patients.csv"
    pd.DataFrame(rows).to_csv(file, index=False)
    return file


def suggest(question, chart, calculation, number="none", group="none"):
    return {"question": question, "chart": chart, "calculation": calculation, "number_column": number,
            "group_by": group}


def test_column_types_are_found(patients):
    data, types = ai_dashboard.read_dataset(patients)
    assert types == {"patient_id": "whole", "Visit_Date": "date", "ward": "text", "age": "whole",
                     "bill_USD": "whole", "zip": "text"}
    assert data["Visit_Date"].iloc[-1] == "2026-03-20"          # day first
    assert data["bill_USD"].iloc[0] == 1000
    roles = {name: role for name, (role, _) in describe(data, types).items()}
    assert roles == {"patient_id": "unused", "Visit_Date": "time", "ward": "group", "age": "number",
                     "bill_USD": "number", "zip": "group"}


def test_ai_sees_a_summary_and_no_ids(patients):
    data, types = ai_dashboard.read_dataset(patients)
    prompt = write_prompt("Patients", len(data), describe(data, types))
    assert "- ward: groups" in prompt and "patient_id" not in prompt


def test_bad_suggestions_are_refused(patients):
    data, types = ai_dashboard.read_dataset(patients)
    columns = describe(data, types)
    assert problem_with(suggest("Which ward earns most?", "bar", "sum", "bill_USD", "ward"), columns, data) is None
    for bad in [suggest("Total age?", "card", "sum", "age"),                      # meaningless sum
                suggest("Bill over time?", "line", "sum", "bill_USD", "ward"),    # a line without dates
                suggest("Average height?", "card", "average", "height"),          # no such column
                suggest("Average ward?", "card", "average", "ward"),              # not a number
                suggest("", "card", "count"),
                suggest("Pie?", "pie", "count", "none", "ward")]:
        assert problem_with(bad, columns, data) is not None, bad


def test_good_ai_answers_are_used_and_bad_ones_replaced(patients, tmp_path, monkeypatch):
    answer = {"charts": [suggest("Which ward earns most?", "bar", "sum", "bill_USD", "ward"),
                         suggest("Best ward?", "bar", "sum", "bill_USD", "ward"),          # the same again
                         suggest("Total age?", "card", "sum", "age")]}
    monkeypatch.setattr(ollama, "ask", lambda *args: answer)
    file, charts, thrown_out = ai_dashboard.build_ai_dashboard(patients, "Patients", tmp_path / "out", {})
    assert file.exists()
    assert [c["question"] for c in charts if c["chosen_by"] == "AI"] == ["Which ward earns most?"]
    kinds = [c["chart"] for c in charts]
    assert kinds.count("card") == 2 and len(kinds) == 6           # rules filled up the rest
    assert len(thrown_out) == 2
    model = json.loads((tmp_path / "out/Dashboard.SemanticModel/model.bim").read_text(encoding="utf-8"))
    formulas = [m["expression"] for m in model["model"]["tables"][0]["measures"]]
    assert "SUM('records'[bill_USD])" in formulas


def test_number_codes_and_missing_values_become_labels(tmp_path, monkeypatch):
    file = tmp_path / "rooms.csv"
    pd.DataFrame({"floor": [1, 2, None, 2, 3, 1], "size": [10.5, 20, 30, 40, 50, 60]}).to_csv(file, index=False)
    monkeypatch.setattr(ollama, "ask", lambda *args: {"charts": [suggest("Rooms?", "bar", "count", "none", "floor")]})
    ai_dashboard.build_ai_dashboard(file, "Rooms", tmp_path / "out", {})
    saved = pd.read_csv(tmp_path / "out" / "records.csv", dtype=str)
    assert list(saved["floor"]) == ["1", "2", "(missing)", "2", "3", "1"]


def test_too_many_cards_are_refused(patients, monkeypatch):
    data, types = ai_dashboard.read_dataset(patients)
    cards = [suggest(f"{c} {n}?", "card", c, n) for n in ["age", "bill_USD"] for c in ["average", "highest", "lowest"]]
    monkeypatch.setattr(ollama, "ask", lambda *args: {"charts": cards})
    charts, thrown_out = choose_charts("Patients", data, types, {})
    assert [c["chart"] for c in charts].count("card") == 4 and len(thrown_out) == 2


def test_works_without_ollama(patients, config):
    data, types = ai_dashboard.read_dataset(patients)
    charts, _ = choose_charts("Patients", data, types, config["ollama"])
    assert len(charts) == 6 and all(c["chosen_by"] == "rules" for c in charts)


def test_broken_ai_dashboard_does_not_stop_the_pipeline(config, capsys):
    orders = config["paths"]["powerbi_dir"] / "fact_orders.csv"
    orders.parent.mkdir(parents=True)
    orders.write_text("wrong,columns\n1,2\n")
    ai_dashboard.update_sales_ai_dashboard(config)              # no error
    assert "AI dashboard not updated" in capsys.readouterr().out


def test_pipeline_dashboard_is_made_once_then_only_the_data_is_renewed(config, monkeypatch):
    calls = []
    monkeypatch.setattr(ollama, "ask", lambda *args: calls.append(1))
    orders = config["paths"]["powerbi_dir"] / "fact_orders.csv"
    orders.parent.mkdir(parents=True)
    copy = config["paths"]["ai_dashboard_dir"] / "clean_sales" / "records.csv"

    def save_days(days):
        pd.DataFrame([{"order_date": f"2026-09-{d:02d}", "status": status, "country": country, "revenue_usd": 10.5 * d}
                      for d in range(1, days + 1) for status in ["completed", "cancelled"]
                      for country in ["India", "UK"]]).to_csv(orders, index=False)
        ai_dashboard.update_sales_ai_dashboard(config)

    save_days(5)
    assert not copy.exists()                                     # too few days
    save_days(14)
    assert len(pd.read_csv(copy)) == 28 and len(calls) == 1      # cancelled orders are left out
    save_days(15)
    assert len(pd.read_csv(copy)) == 30 and len(calls) == 1      # new data, the AI was not asked again
