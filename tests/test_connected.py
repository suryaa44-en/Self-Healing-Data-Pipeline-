"""The pipeline runs every step by itself: Power BI update, detector retraining, picking up new files."""
from datetime import date

from pipeline.dag import build_pipeline
from pipeline.datagen import generate
from pipeline.healing.detection import BatchAnomalyModel
from run_pipeline import new_days


def test_detector_trains_itself_after_enough_days(config):
    config["learning"]["min_days"] = 5
    generate(config, date(2026, 9, 1), 6)
    pipeline = build_pipeline(config, sleep=lambda s: None)
    for day in range(1, 7):
        pipeline.run(f"2026-09-0{day}", config)

    model = BatchAnomalyModel.load(config["paths"]["anomaly_model"])
    assert model is not None
    assert model.trained_until == "2026-09-05"     # first day with 5 good days saved
    assert model.trained_on == 5


def test_new_days_finds_only_unrun_files(generated):
    assert new_days(generated, set()) == ["2026-09-01", "2026-09-02"]
    build_pipeline(generated, sleep=lambda s: None).run("2026-09-01", generated)
    assert new_days(generated, set()) == ["2026-09-02"]
    assert new_days(generated, {"2026-09-02"}) == []
