"""Write a Power BI dashboard as files, from a design.

Power BI can save a dashboard as a "project" (.pbip): plain text files instead of one closed
.pbix file. That is why Python can write it. A project has two parts:

  AutoHeal.SemanticModel   the data: tables, measures (formulas) and how tables are connected
  AutoHeal.Report          what you see: pages, charts, positions and colours

A design is a dictionary that says what to show:
    name      name of the dashboard
    tables    CSV file -> its columns and their types
    measures  name -> (table, formula, number format)
    pages     title -> rows of charts
    colours   measure -> colour (blue when not listed)
    calendar  formula for the Dates table, and the tables connected to it (can be left out)
The AutoHeal design is in dashboard_design.py. For any other dataset, ai_dashboard.py makes the design.
"""
import json
import shutil

from pipeline.dashboard_design import BLUE, COLOURS, DATED_TABLES, MEASURES, PAGES, TABLES

SCHEMAS = "https://developer.microsoft.com/json-schemas/fabric/"
REPORT = SCHEMAS + "item/report/definition/"

PAGE_WIDTH = 1280
PAGE_HEIGHT = 720
GAP = 12
TITLE_HEIGHT = 50

# our type name -> (type in the data model, type in the CSV reading step)
TYPES = {"text": ("string", "type text"), "whole": ("int64", "Int64.Type"), "decimal": ("double", "type number"),
         "date": ("dateTime", "type date")}

# our chart name -> (Power BI's name, name of the slot for "by", name of the slot for the values)
VISUALS = {
    "card": ("card", None, "Values"),
    "filter": ("slicer", None, "Values"),
    "table": ("tableEx", None, "Values"),
    "matrix": ("pivotTable", "Rows", "Values"),
    "line": ("lineChart", "Category", "Y"),
    "bar": ("clusteredBarChart", "Category", "Y"),
    "stacked bar": ("barChart", "Category", "Y"),
    "column": ("clusteredColumnChart", "Category", "Y"),
}


def write_json(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2), encoding="utf-8")


# ---- part 1: the data model -----------------------------------------------------------------------

def table_definition(name, design):
    """One table: its columns, how to read its CSV file, and its measures."""
    table_columns = design["tables"][name]
    columns = []
    types = []
    for column in table_columns:
        model_type, csv_type = TYPES[table_columns[column]]
        definition = {"name": column, "dataType": model_type, "sourceColumn": column, "summarizeBy": "none"}
        if model_type == "dateTime":
            definition["formatString"] = "dd MMM yyyy"
        columns.append(definition)
        types.append('{"' + column + '", ' + csv_type + "}")

    names = ", ".join('"' + column + '"' for column in table_columns)
    read_csv = [
        "let",
        f'    File = Csv.Document(File.Contents(DataFolder & "\\{name}.csv"), '
        '[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    WithHeaders = Table.PromoteHeaders(File, [PromoteAllScalars = true]),",
        "    Needed = Table.SelectColumns(WithHeaders, {" + names + "}),",
        "    Typed = Table.TransformColumnTypes(Needed, {" + ", ".join(types) + '}, "en-US")',
        "in",
        "    Typed"]

    measures = []
    for measure in design["measures"]:
        table, formula, number_format = design["measures"][measure]
        if table == name:
            measures.append({"name": measure, "expression": formula, "formatString": number_format})
    return {"name": name, "columns": columns, "measures": measures,
            "partitions": [{"name": name, "mode": "import", "source": {"type": "m", "expression": read_csv}}],
            "annotations": [{"name": "PBI_ResultType", "value": "Table"}]}


def dates_table(formula):
    """A calendar table, so one date filter works on every dated table."""
    return {"name": "Dates",
            "columns": [{"type": "calculatedTableColumn", "name": "Date", "dataType": "dateTime",
                         "isNameInferred": True, "sourceColumn": "[Date]", "summarizeBy": "none",
                         "formatString": "dd MMM yyyy"}],
            "partitions": [{"name": "Dates", "mode": "import", "source": {"type": "calculated",
                                                                         "expression": formula}}]}


def write_model(folder, csv_folder, design):
    tables = [table_definition(name, design) for name in design["tables"]]
    relationships = []
    if "calendar" in design:
        formula, dated_tables = design["calendar"]
        tables.append(dates_table(formula))
        for name in dated_tables:
            relationships.append({"name": name + "_date", "fromTable": name, "fromColumn": "batch_date",
                                  "toTable": "Dates", "toColumn": "Date"})
    data_folder = f'"{csv_folder}" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]'
    model = {"culture": "en-US", "defaultPowerBIDataSourceVersion": "powerBI_V3", "sourceQueryCulture": "en-US",
             "tables": tables,
             "relationships": relationships,
             "expressions": [{"name": "DataFolder", "kind": "m", "expression": data_folder,
                              "annotations": [{"name": "PBI_ResultType", "value": "Text"}]}],
             "annotations": [{"name": "__PBI_TimeIntelligenceEnabled", "value": "0"},
                             {"name": "PBI_QueryOrder", "value": json.dumps(["DataFolder"] + list(design["tables"]))}]}
    write_json(folder / "definition.pbism",
               {"$schema": SCHEMAS + "item/semanticModel/definitionProperties/1.0.0/schema.json", "version": "4.0"})
    write_json(folder / "model.bim", {"compatibilityLevel": 1601, "model": model})


# ---- part 2: the pages and charts -----------------------------------------------------------------

def split_field(field, measures):
    """'repair_log[decision]' -> ("Column", "repair_log", "decision").  'Revenue' -> ("Measure", its table, "Revenue")"""
    if field.endswith("]"):
        table, column = field[:-1].split("[")
        return "Column", table, column
    return "Measure", measures[field][0], field


def field_reference(field, measures):
    kind, table, name = split_field(field, measures)
    return {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def readable(name):
    """Heading for a field: batch_date -> Batch date"""
    name = name.replace("_", " ")
    return name[0].upper() + name[1:]


def fields_in_slot(fields, measures):
    projections = []
    for field in fields:
        _, table, name = split_field(field, measures)
        projections.append({"field": field_reference(field, measures), "queryRef": table + "." + name, "nativeQueryRef": name,
                            "displayName": readable(name)})
    return {"projections": projections}


def literal(value):
    """Power BI writes every setting as a small expression: text in quotes, numbers with a D."""
    if isinstance(value, bool):
        text = str(value).lower()
    elif isinstance(value, str):
        text = "'" + value.replace("'", "''") + "'"
    else:
        text = str(value) + "D"
    return {"expr": {"Literal": {"Value": text}}}


def visual_settings(visual, design):
    """Colours, labels and axis titles."""
    if visual["type"] == "card":
        return {"labels": [{"properties": {"fontSize": literal(24)}}],
                "categoryLabels": [{"properties": {"show": literal(True), "fontSize": literal(11)}}]}
    if visual["type"] == "matrix":            # adding up percentages makes no sense
        return {"subTotals": [{"properties": {"rowSubtotals": literal(False), "columnSubtotals": literal(False)}}]}
    if visual["type"] not in ["line", "bar", "column", "stacked bar"]:
        return {}
    settings = {"categoryAxis": [{"properties": {"showAxisTitle": literal(False),
                                                 "preferredCategoryWidth": literal(18)}}],
                "valueAxis": [{"properties": {"showAxisTitle": literal(False)}}]}
    settings["dataPoint"] = []
    for measure in visual["values"]:
        colour = design["colours"].get(measure, BLUE)
        _, table, name = split_field(measure, design["measures"])
        settings["dataPoint"].append({"properties": {"fill": {"solid": {"color": literal(colour)}}},
                                      "selector": {"metadata": table + "." + name}})
    if visual["type"] in ["bar", "column"]:
        settings["labels"] = [{"properties": {"show": literal(True)}}]     # print the number on each bar
    if len(visual["values"]) > 1:
        settings["legend"] = [{"properties": {"show": literal(True), "position": literal("Top")}}]
    return settings


def visual_definition(name, visual, x, y, width, height, design):
    measures = design["measures"]
    power_bi_name, by_slot, value_slot = VISUALS[visual["type"]]
    slots = {value_slot: fields_in_slot(visual["values"], measures)}
    if by_slot is not None:
        slots[by_slot] = fields_in_slot([visual["by"]], measures)
    if "columns" in visual:
        slots["Columns"] = fields_in_slot([visual["columns"]], measures)
    query = {"queryState": slots}
    if visual["type"] == "line":              # oldest day first
        query["sortDefinition"] = {"sort": [{"field": field_reference(visual["by"], measures), "direction": "Ascending"}]}
    elif visual["type"] in ["bar", "column", "stacked bar"]:        # biggest first
        query["sortDefinition"] = {"sort": [{"field": field_reference(visual["values"][0], measures),
                                             "direction": "Descending"}]}

    content = {"visualType": power_bi_name, "query": query, "objects": visual_settings(visual, design),
               "drillFilterOtherVisuals": True}
    if "question" in visual:                  # the question is the title of the chart
        content["visualContainerObjects"] = {"title": [{"properties": {"show": literal(True),
                                                                      "text": literal(visual["question"])}}]}
    return {"$schema": REPORT + "visualContainer/2.4.0/schema.json", "name": name,
            "position": {"x": x, "y": y, "z": 0, "width": width, "height": height}, "visual": content}


def page_title(text):
    style = {"fontSize": "20pt", "fontWeight": "bold", "color": "#191919"}
    paragraphs = [{"textRuns": [{"value": text, "textStyle": style}]}]
    return {"$schema": REPORT + "visualContainer/2.4.0/schema.json", "name": "title",
            "position": {"x": GAP, "y": 4, "z": 0, "width": PAGE_WIDTH - 2 * GAP, "height": TITLE_HEIGHT},
            "visual": {"visualType": "textbox",
                       "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]}}}


def write_page(folder, name, title, rows, design):
    write_json(folder / "page.json", {"$schema": REPORT + "page/2.0.0/schema.json", "name": name,
                                      "displayName": title, "displayOption": "FitToPage",
                                      "width": PAGE_WIDTH, "height": PAGE_HEIGHT})
    write_json(folder / "visuals" / "title" / "visual.json", page_title(title))
    number = 0
    y = TITLE_HEIGHT + GAP
    for height, visuals in rows:
        width = (PAGE_WIDTH - GAP * (len(visuals) + 1)) / len(visuals)     # share the row equally
        x = GAP
        for visual in visuals:
            number += 1
            visual_name = f"visual{number}"
            write_json(folder / "visuals" / visual_name / "visual.json",
                       visual_definition(visual_name, visual, x, y, width, height, design))
            x += width + GAP
        y += height + GAP


def theme():
    """Colours and a white box with a thin border around every visual, on a light grey page."""
    box = {"background": [{"show": True, "color": {"solid": {"color": "#FFFFFF"}}, "transparency": 0}],
           "border": [{"show": True, "color": {"solid": {"color": "#E3E5E8"}}, "radius": 6}],
           "title": [{"fontSize": 12, "fontColor": {"solid": {"color": "#191919"}}}]}
    return {"name": "AutoHeal", "dataColors": [BLUE], "foreground": "#191919", "background": "#FFFFFF",
            "tableAccent": BLUE,
            "visualStyles": {"*": {"*": box},
                             "page": {"*": {"background": [{"color": {"solid": {"color": "#F4F5F7"}},
                                                            "transparency": 0}]}}}}


def write_report(folder, design):
    write_json(folder / "definition.pbir",
               {"$schema": SCHEMAS + "item/report/definitionProperties/2.0.0/schema.json", "version": "4.0",
                "datasetReference": {"byPath": {"path": "../" + design["name"] + ".SemanticModel"}}})
    write_json(folder / "StaticResources" / "RegisteredResources" / "AutoHealTheme.json", theme())
    definition = folder / "definition"
    write_json(definition / "version.json", {"$schema": REPORT + "versionMetadata/1.0.0/schema.json",
                                             "version": "2.0.0"})
    write_json(definition / "report.json", {
        "$schema": REPORT + "report/3.0.0/schema.json",
        "themeCollection": {"customTheme": {"name": "AutoHealTheme.json", "type": "RegisteredResources",
                                            "reportVersionAtImport": {"visual": "2.4.0", "report": "3.0.0",
                                                                      "page": "2.0.0"}}},
        "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources",
                              "items": [{"name": "AutoHealTheme.json", "path": "AutoHealTheme.json",
                                         "type": "CustomTheme"}]}]})
    names = []
    for title in design["pages"]:
        name = "page" + str(len(names) + 1)
        names.append(name)
        write_page(definition / "pages" / name, name, title, design["pages"][title], design)
    write_json(definition / "pages" / "pages.json", {"$schema": REPORT + "pagesMetadata/1.0.0/schema.json",
                                                     "pageOrder": names, "activePageName": names[0]})


# ---- both parts together --------------------------------------------------------------------------

def write_dashboard(folder, csv_folder, design):
    """Write the whole dashboard and return the file to open. An older one is replaced."""
    name = design["name"]
    for part in [name + ".SemanticModel", name + ".Report"]:
        shutil.rmtree(folder / part, ignore_errors=True)
    write_model(folder / (name + ".SemanticModel"), csv_folder, design)
    write_report(folder / (name + ".Report"), design)
    file = folder / (name + ".pbip")
    write_json(file, {"$schema": SCHEMAS + "pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                      "artifacts": [{"report": {"path": name + ".Report"}}]})
    return file


# ---- the AutoHeal dashboard ------------------------------------------------------------------------

def tables_on_page(rows):
    """Names of the CSV tables a page needs."""
    needed = set()
    for _, visuals in rows:
        for visual in visuals:
            fields = visual["values"] + [visual[key] for key in ["by", "columns"] if key in visual]
            for field in fields:
                needed.add(split_field(field, MEASURES)[1])
    needed.discard("Dates")
    return needed


def build_dashboard(config):
    """Write the AutoHeal dashboard. A page is left out when one of its CSV files does not exist yet.
    Returns (path of the file to open, pages left out)."""
    csv_folder = config["paths"]["powerbi_dir"]
    tables = {}
    for name in TABLES:
        if (csv_folder / f"{name}.csv").exists():
            tables[name] = TABLES[name]
    pages = {}
    left_out = []
    for title in PAGES:
        if tables_on_page(PAGES[title]).issubset(tables):
            pages[title] = PAGES[title]
        else:
            left_out.append(title)

    formula = "CALENDAR(MIN(quality_scores[batch_date]), MAX(quality_scores[batch_date]))"
    dated_tables = [name for name in DATED_TABLES if name in tables]
    design = {"name": "AutoHeal", "tables": tables, "measures": MEASURES, "pages": pages, "colours": COLOURS,
              "calendar": (formula, dated_tables)}
    return write_dashboard(config["paths"]["dashboard_dir"], csv_folder, design), left_out
