# AI Dashboard: any dataset in, dashboard out

Give it any CSV file. An AI model on your own computer chooses the questions and the charts, and our code builds the Power BI dashboard.

```
any CSV file ──► 1. describe    our code writes a short summary of every column
                      │
                 2. suggest     Ollama (local AI) suggests 8 questions, each with a chart
                      │
                 3. check       our code throws out suggestions that make no sense
                      │
                 4. fill up     too few left, or no AI? simple rules add safe ones
                      │
                 5. build       our code writes the Power BI files ──► press Refresh
```

## Who does what

| Job | Who |
|---|---|
| Think of the questions, pick a chart for each | Ollama, or simple rules when it is not available |
| Check the suggestions | our code (`pipeline/ai_questions.py`) |
| Calculate the numbers | Power BI |

The AI never calculates and never sees the whole dataset, so it cannot invent numbers on the charts. It gets column names, value ranges and a few example values. Nothing is sent to the internet.

**We did not train this AI.** It is a ready-made model that already understands words such as "price" and "date".

## Use it

1. Install [Ollama](https://ollama.com) and get the model: `ollama pull qwen3.5:4b`. If it is in another place than `D:/Ollama`, that is fine: an Ollama installed the normal way is found too.
2. `python ai_dashboard.py mydata.csv --open`
3. In Power BI, press **Refresh now**.

Ollama is started when needed and stopped afterwards. The result is in `dashboard/ai/<file name>/`:
- `Dashboard.pbip`: the dashboard
- `choices.json`: every question, who chose it (AI or rules), and what was thrown out and why

## In the pipeline

The pipeline also makes one for the clean orders, in `dashboard/ai/clean_sales/`, once there are 14 days of data. The AI chooses the charts once; later runs only renew the data. Switch it off with `ai_dashboard: auto_build: false` in `config/pipeline.yaml`.

## What is checked

A suggestion is thrown out when:
- it uses a column that does not exist or does not fit (the average of a name)
- it is a line chart without dates, or a bar chart with more than 24 bars
- it adds up something that cannot be added up (everybody's age)
- it shows the same as another chart, or there are already 4 number cards

## Limits

- The checks catch charts that make no sense. They cannot tell whether a question is interesting, or whether its wording fits the chart perfectly. The name of the calculation is therefore always shown behind the question.
- This command only makes a dashboard. To repair the data first, use `heal_any.py` ([guide](Any_Data_Guide.md)).
- One CSV file at a time, with column names in the first row.
