import json

from pipeline.dag import build_pipeline
from pipeline.dashboard import build_dashboard, tables_on_page
from pipeline.dashboard_design import DATED_TABLES, MEASURES, PAGES, TABLES
from pipeline.powerbi import export_tables


def fields_on(rows):
    for _, visuals in rows:
        for visual in visuals:
            yield from visual["values"] + [visual[key] for key in ["by", "columns"] if key in visual]


def test_every_field_on_the_pages_exists():
    for rows in PAGES.values():
        for field in fields_on(rows):
            if field.endswith("]"):
                table, column = field[:-1].split("[")
                assert field == "Dates[Date]" or column in TABLES[table], field
            else:
                assert field in MEASURES, field
    for name in DATED_TABLES:
        assert TABLES[name]["batch_date"] == "date"


def test_every_page_fits_on_the_screen():
    for title, rows in PAGES.items():
        assert 50 + 12 + sum(height + 12 for height, _ in rows) <= 720, title


def test_columns_match_the_real_csv_files(generated):
    build_pipeline(generated, sleep=lambda s: None).run("2026-09-01", generated)
    for path in export_tables(generated):
        if path.stem in TABLES:
            header = path.read_text(encoding="utf-8").splitlines()[0].split(",")
            assert set(TABLES[path.stem]) <= set(header), path.stem


def test_pipeline_builds_the_dashboard_once_and_never_overwrites_it(generated):
    pipeline = build_pipeline(generated, sleep=lambda s: None)
    pipeline.run("2026-09-01", generated)
    folder = generated["paths"]["dashboard_dir"]
    assert (folder / "AutoHeal.pbip").exists()
    page = folder / "AutoHeal.Report" / "definition" / "pages" / "page1" / "page.json"
    page.write_text("changed by hand", encoding="utf-8")
    pipeline.run("2026-09-02", generated)
    assert page.read_text(encoding="utf-8") == "changed by hand"


def test_page_without_data_is_left_out(config):
    folder = config["paths"]["powerbi_dir"]
    folder.mkdir(parents=True)
    for name in tables_on_page(PAGES["Sales"]) | {"quality_scores"}:
        (folder / f"{name}.csv").write_text("x\n", encoding="utf-8")
    file, left_out = build_dashboard(config)
    assert "Sales" not in left_out and "Repairs" in left_out
    pages = json.loads((file.parent / "AutoHeal.Report/definition/pages/pages.json").read_text(encoding="utf-8"))
    assert len(pages["pageOrder"]) == len(PAGES) - len(left_out)
