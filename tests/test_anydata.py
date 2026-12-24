"""AutoHeal for any table. The data here has nothing to do with the shop."""
import json

import numpy as np
import pandas as pd
import pytest

from pipeline.anydata import columns as cols
from pipeline.anydata.faults import damage
from pipeline.anydata.files import read_table
from pipeline.anydata.healer import Healer, match_columns, one_letter_apart
from pipeline.anydata.run import heal_file


@pytest.fixture
def patients():
    """200 patients. The room price follows from the ward, so a missing price can be worked out."""
    rng = np.random.default_rng(1)
    ward = rng.choice(["heart", "bones", "children"], 200)
    return pd.DataFrame({
        "patient_id": [str(5000 + i) for i in range(200)],
        "admitted": pd.date_range("2026-01-01", periods=200).strftime("%Y-%m-%d"),
        "ward": ward,
        "age": rng.integers(20, 80, 200).astype(str),
        "room_price": pd.Series(ward).map({"heart": "900", "bones": "400", "children": "250"}),
        "note": [f"patient said {i} words today" for i in range(200)]})


def heal(table, **options):
    clean, repairs = Healer(table, **options).run()
    return clean, repairs


def test_columns_are_recognised(patients):
    types = {name: column.type for name, column in cols.learn(patients).items()}
    assert types == {"patient_id": "id", "admitted": "date", "ward": "category", "age": "number",
                     "room_price": "number", "note": "text"}


def test_clean_data_is_not_changed(patients):
    clean, repairs = heal(patients)
    assert repairs.empty
    pd.testing.assert_frame_equal(clean, patients)


@pytest.mark.parametrize("column, written, right", [
    ("age", "45 years", "45"), ("age", "$45", "45"), ("room_price", "$900.00", "900"),
    ("ward", "HEART", "heart"), ("ward", "childern", "children"), ("admitted", "25/01/2026", "2026-01-25"),
])
def test_wrong_formats_are_fixed(patients, column, written, right):
    row = 24
    patients.at[row, column] = written
    if column in ["ward", "room_price"]:
        patients.at[row, "ward"] = {"HEART": "HEART", "childern": "childern"}.get(written, "heart")
    clean, repairs = heal(patients)
    assert clean.at[row, column] == right
    assert (repairs["decision"] == "fixed").all()


def test_unclear_date_uses_its_neighbours(patients):
    patients.at[33, "admitted"] = "03/02/2026"                       # 3 February, not 2 March
    assert heal(patients)[0].at[33, "admitted"] == "2026-02-03"


def test_missing_value_is_filled_only_when_it_can_be_known(patients):
    truth = patients.at[10, "room_price"]
    patients.at[10, "room_price"] = ""
    patients.at[11, "age"] = "N/A"
    patients.at[12, "patient_id"] = ""
    clean, repairs = heal(patients)
    assert clean.at[10, "room_price"] == truth
    decisions = repairs.set_index("column")["decision"].to_dict()
    assert decisions == {"room_price": "fixed", "age": "left empty", "patient_id": "left empty"}


def test_extreme_value_is_asked_and_the_answer_is_used(patients):
    patients.at[5, "age"] = "4500"
    clean, repairs = heal(patients)
    assert clean.at[5, "age"] == "4500" and list(repairs["decision"]) == ["ask"]
    question = (6, "age", "Extreme value")
    assert heal(patients, decisions={question: "yes"})[0].at[5, "age"] == "45"
    assert heal(patients, decisions={question: "46"})[0].at[5, "age"] == "46"
    kept, repairs = heal(patients, decisions={question: "no"})
    assert kept.at[5, "age"] == "4500" and list(repairs["decision"]) == ["kept by a person"]


def test_copies_are_removed_only_when_rows_can_be_told_apart(patients):
    twice = pd.concat([patients, patients.head(3)], ignore_index=True)
    assert len(heal(twice)[0]) == 200
    no_key = twice[["ward", "age", "room_price"]]
    clean, repairs = heal(no_key)
    assert len(clean) == 203 and set(repairs["decision"]) == {"ask"}


def test_typing_mistakes():
    assert one_letter_apart("heart", "haert") and one_letter_apart("bones", "bone")
    assert not one_letter_apart("room1", "room2") and not one_letter_apart("austria", "australia")


@pytest.mark.parametrize("text, number, unit", [
    ("1,234.50", 1234.5, ""), ("Rs.1,23,456", 123456, ""), ("12,5", 12.5, ""), ("1.234,50", 1234.5, ""),
    ("-$20", -20, ""), ("70 kg", 70, "kg"), ("hello", None, ""), ("1.2.3", None, ""),
])
def test_written_numbers(text, number, unit):
    assert cols.read_number(text) == (number, unit)


def test_renamed_columns_are_matched(patients):
    now = patients.rename(columns={"admitted": "admission_date", "ward": "department"})
    matches = {new: (old, confidence) for new, old, confidence in match_columns(now, patients)}
    assert matches["admission_date"][0] == "admitted" and matches["department"][0] == "ward"


def test_all_file_types_give_the_same_table(patients, tmp_path):
    patients.to_csv(tmp_path / "a.csv", index=False)
    patients.to_csv(tmp_path / "b.csv", index=False, sep=";")
    patients.to_csv(tmp_path / "c.tsv", index=False, sep="\t")
    patients.astype({"age": int}).to_excel(tmp_path / "d.xlsx", index=False)
    patients.to_json(tmp_path / "e.json", orient="records")
    patients.to_json(tmp_path / "f.jsonl", orient="records", lines=True)
    patients.astype({"age": int}).to_parquet(tmp_path / "g.parquet")
    for file in sorted(tmp_path.iterdir()):
        pd.testing.assert_frame_equal(read_table(file), patients, check_dtype=False, obj=file.name)


def test_other_files_are_refused(tmp_path):
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"\xff\xd8")
    with pytest.raises(ValueError, match="not supported"):
        read_table(photo)


def test_whole_run_with_answers(patients, tmp_path):
    patients.at[5, "age"] = "4500"
    file, folder = tmp_path / "patients.csv", tmp_path / "out"
    patients.to_csv(file, index=False)
    before = file.read_bytes()
    summary, _ = heal_file(file, folder)
    assert summary["decisions"] == {"ask": 1} and file.read_bytes() == before

    review = pd.read_csv(folder / "to_review.csv", dtype=str)
    review["your_answer"] = "yes"
    review.to_csv(folder / "to_review.csv", index=False)
    for _ in range(2):                                               # the answer is remembered
        summary, _ = heal_file(file, folder)
        assert summary["decisions"] == {"fixed by a person": 1}
        assert read_table(folder / "clean.csv").at[5, "age"] == "45"
    assert json.loads((folder / "summary.json").read_text())["quality_after"] == 100.0

    patients.head(150).to_csv(file, index=False)                     # another file: old answers do not count
    assert heal_file(file, folder)[0]["decisions"] == {"ask": 1}


def test_random_damage_is_repaired_without_wrong_values(patients):
    dirty, key = damage(patients, seed=3)
    clean, repairs = heal(dirty)
    assert len(key) > 15 and len(clean) == 200
    fixed = repairs[(repairs["decision"] == "fixed") & (repairs["column"] != "(entire row)")]
    for repair in fixed.to_dict("records"):
        assert clean.at[repair["row"] - 1, repair["column"]] == patients.at[repair["row"] - 1, repair["column"]]
