# AutoHeal: AI-Based Self-Healing Big Data Pipeline
## Project Planning & Design Document (Phase 1 of the review presentation)

> **Updated to match the review presentation:** project name AutoHeal; three implementation phases (Section 14);
> dashboard in Power BI and history profiling in PySpark, no Kafka (Section 8); the comparison baseline is a
> conventional rule-based cleaner (Section 13); the presentation's five papers are added to the survey (rows 18–22).

---

## 1. Abstract

Modern organisations depend on automated data pipelines to move data from source systems into warehouses, dashboards and machine-learning models. These pipelines fail often and silently. A source renames a column, an API times out, a file arrives with half its values missing, or the data distribution shifts. In a traditional pipeline every such failure stops the flow (or worse, lets bad data through) until an engineer manually investigates and fixes it, which leads to hours of *data downtime*.

This project designs and builds an **AI-Based Self-Healing Data Pipeline**: a batch ETL pipeline wrapped in an intelligent control loop that continuously **monitors** pipeline runs and data, **detects** anomalies using rule-based checks, statistical tests and machine-learning models, **diagnoses** the root cause of each fault, **remediates** it automatically using a library of safe repair actions, **verifies** the repair, and **learns** from every incident. High-confidence fixes are applied automatically, and low-confidence or high-risk cases are escalated to a human with full diagnostic context. The system is evaluated by deliberately injecting faults and measuring detection accuracy, diagnosis accuracy, auto-fix success rate and Mean Time To Recovery (MTTR) against a conventional rule-based data-cleaning approach.

---

## 2. Problem Statement

Data pipelines are fragile. Common failure causes include:

| Failure type | Example |
|---|---|
| Schema drift | Source renames `unit_price` → `price`, drops a column, or changes a type |
| Data quality issues | Sudden spike in nulls, duplicate records, invalid / out-of-range values |
| Volume anomalies | A daily file arrives with 0 rows or 10× the usual rows |
| Freshness issues | Data arrives late or not at all |
| Source / infra failures | API timeout, database connection error, out-of-memory crash |
| Distribution drift | Values gradually change shape (e.g. average order value doubles) |

In conventional pipelines:
1. Failures are detected **late**, often by a downstream user noticing a wrong dashboard.
2. Root-cause analysis is **manual** and slow (reading logs, comparing schemas).
3. Fixes are **repetitive**: the same kinds of faults recur and are fixed the same way each time.
4. Silent failures let **bad data** reach reports and ML models.

**Problem:** *How can a data pipeline automatically detect, diagnose and repair its own failures, safely and with minimal human intervention, while keeping data quality high?*

---

## 3. Objectives

1. Build a modular **batch ETL pipeline** (ingest → transform → load) with full run metadata and logging.
2. Build a **fault-injection framework** that reproducibly introduces realistic pipeline faults for training and evaluation.
3. Develop a **multi-layer anomaly detection** module combining rule-based data validation, statistical drift tests and ML anomaly detection (Isolation Forest).
4. Develop an **AI diagnosis module** that classifies the fault type and its root cause (ML classifier, optionally assisted by an LLM reading error logs).
5. Develop a **self-healing remediation engine** with a playbook of safe repair actions, a confidence-based policy layer, and post-repair verification.
6. Maintain an **incident knowledge base** so the system learns from past faults and fixes.
7. Provide a **monitoring dashboard** and alerts showing pipeline health, incidents and repairs.
8. **Evaluate** the system quantitatively (Precision/Recall/F1, diagnosis accuracy, auto-fix success rate, MTTR, cell-level accuracy) against a conventional rule-based data-cleaning approach.

---

## 4. Scope

### In scope
- Batch (daily) ETL pipeline for an e-commerce sales domain.
- Data sources: CSV files, a relational database (SQLite), and a public REST API.
- Faults: schema drift, missing values, duplicates, invalid values/outliers, volume anomalies, late data, source unavailability, distribution drift, processing errors.
- Automatic remediation of the above with human-in-the-loop escalation.
- Dashboard, alerts, evaluation and documentation.

### Out of scope
- Real-time / streaming pipelines (Kafka, Spark Streaming), noted as future work.
- Self-healing of cloud infrastructure (VMs, Kubernetes clusters).
- Production-scale big-data processing (multi-TB data).

### Assumptions
- Pipeline runs once per day per batch (one "batch date" at a time).
- A history of normal runs is available (generated) to learn baselines.
- Development on a single laptop (Windows, Python 3.13).

---

## 5. Literature Survey

| # | Paper / Work | Venue, Year | Key contribution | Relevance to our project / gap |
|---|---|---|---|---|
| 1 | Kephart & Chess, *The Vision of Autonomic Computing* | IEEE Computer, 2003 | Introduced self-managing systems (self-configuring, self-healing, self-optimising, self-protecting) and the **MAPE-K** loop (Monitor–Analyse–Plan–Execute over Knowledge) | Theoretical foundation of our Monitor → Detect → Diagnose → Remediate → Learn loop |
| 2 | Sculley et al., *Hidden Technical Debt in Machine Learning Systems* | NeurIPS, 2015 | Showed that data dependencies and pipeline "glue code" are major sources of failures in ML systems | Motivates treating the data pipeline as a first-class, monitored component |
| 3 | Chu, Ilyas, Krishnan & Wang, *Data Cleaning: Overview and Emerging Challenges* | SIGMOD, 2016 | Survey of error detection and repair techniques (rules, statistics, ML) | Basis for our detection & repair actions (dedup, imputation, constraint repair) |
| 4 | Rekatsinas et al., *HoloClean: Holistic Data Repairs with Probabilistic Inference* | PVLDB, 2017 | Unified constraints, statistics and external data to automatically repair dirty data | Shows ML-driven automatic repair is feasible; operates on static datasets, not running pipelines |
| 5 | Baylor et al., *TFX: A TensorFlow-Based Production-Scale ML Platform* | KDD, 2017 | Built-in data validation (schema inference, anomaly detection) inside a production pipeline | Detects issues but leaves fixing to humans, which is the gap we address |
| 6 | Schelter et al., *Automating Large-Scale Data Quality Verification* (Amazon Deequ) | PVLDB, 2018 | Declarative "unit tests for data", metric computation and anomaly detection on data quality metrics over time | Inspires our rule-based + metric-history checks; no automatic remediation |
| 7 | Polyzotis et al., *Data Lifecycle Challenges in Production Machine Learning: A Survey* | SIGMOD Record, 2018 | Catalogued data understanding, validation and cleaning challenges in production | Identifies schema drift and data errors as recurring production issues |
| 8 | Breck et al., *Data Validation for Machine Learning* | SysML (MLSys), 2019 | Google's data-validation system: schema checks, train/serve skew and drift detection | Validation design reference for our detection layer |
| 9 | Liu, Ting & Zhou, *Isolation Forest* | IEEE ICDM, 2008 | Efficient unsupervised anomaly detection by isolating points with random trees | Core ML model for detecting anomalous pipeline runs / data profiles |
| 10 | Rabanser, Günnemann & Lipton, *Failing Loudly: An Empirical Study of Methods for Detecting Dataset Shift* | NeurIPS, 2019 | Compared drift-detection methods; simple statistical tests (e.g. KS test) work well | Justifies KS-test / PSI for distribution-drift detection |
| 11 | Koutras et al., *Valentine: Evaluating Matching Techniques for Dataset Discovery* | IEEE ICDE, 2021 | Benchmarked schema-matching techniques (name-, instance-, embedding-based) | Basis for auto-mapping renamed columns during schema-drift healing |
| 12 | Ahmed et al., *Recommending Root-Cause and Mitigation Steps for Cloud Incidents using Large Language Models* | ICSE, 2023 | Showed LLMs can suggest root causes and mitigations from incident reports | Supports optional LLM-assisted diagnosis module |
| 13 | Chen et al., *Automatic Root Cause Analysis via Large Language Models for Cloud Incidents* (RCACopilot) | EuroSys, 2024 | LLM-based RCA combining incident handlers and retrieval of historical incidents | Inspires our incident knowledge base + retrieval of past fixes |
| 14 | Mittamidi, *Machine Learning-Enabled Self-Healing Data Pipelines: An Autonomous Architecture for Failure Detection, Diagnostic Reasoning, and Automated Remediation* | AIJCST Vol. 6 No. 6, 2024 | Five-layer architecture (telemetry/lineage, knowledge, detection, diagnosis, governed remediation), fault taxonomy, fault-injection evaluation, "constrained autonomy" | Closest to our project; mostly conceptual, and we provide a working implementation and measurements |
| 15 | Eshun et al., *Agentic Self-Healing for Data and AI Pipelines: An Affordable Vendor-Agnostic Architecture using Open-Source Software* | arXiv:2608.01955, 2026 | Argues the barrier is architectural, not technological; proposes open-source reference architecture with policy checks, AI diagnosis, human approval and governed remediation | Validates our open-source, policy-gated design approach |
| 16 | Tan et al., *Safe and Adaptive Cloud Healing: Verifying LLM-Generated Recovery Plans with a Neural-Symbolic World Model* (PASE) | arXiv:2607.01595, 2026 | Verifies LLM-generated recovery plans before execution; >40% lower recovery time on fault-injection data | Supports our "verify before/after fix" safety step; targets cloud infra, not data pipelines |
| 17 | Open-source project *self-healing-data-pipeline* (Airflow + Ollama/LLaMA 3.2) | GitHub | Airflow pipeline with data-quality contracts and LLM-assisted automatic fixes | Practical reference implementation; limited evaluation |
| 18 | *Self-Healing Data Pipelines: AI-Enabled Error Detection and Recovery in Cloud* (from presentation) | 2025 | Integrated framework for detecting, diagnosing and recovering from pipeline failures | Source of our monitor → detect → diagnose → repair → verify workflow; full text not yet located (see references/README.md) |
| 19 | Abdelaal et al., *ReClean: Reinforcement Learning for Automated Data Cleaning in ML Pipelines* | ICDE Workshops (DBML) 2024 | RL agent chooses which cleaning operation to apply, judged by downstream model performance | Motivates selecting repairs intelligently instead of fixed rules; focuses on ML pipelines |
| 20 | Mecca, Papotti, Santoro & Veltri, *BUNNI: Learning Repair Actions in Rule-driven Data Cleaning* | ACM JDIQ 16(2) 2024 | ML decides how to repair rule violations; asks the user when not confident and learns from the answer | Direct model for our confidence policy and human-in-the-loop review |
| 21 | Foidl et al., *Data Pipeline Quality: Influencing Factors, Root Causes of Data-related Issues, and Processing Problem Areas for Developers* | J. Systems and Software 207, 2024 | 41 factors affecting pipeline quality; most data issues arise in cleaning and stem from incorrect data types | Justifies our focus on format/type validation, ingestion reliability and metadata |
| 22 | Côté et al., *Data Cleaning and Machine Learning: A Systematic Literature Review* | Automated Software Engineering 31, 2024 (arXiv 2023) | Review of 101 papers (2016–2022): imputation, outlier detection, entity matching, holistic cleaning | Guided our choice of imputation, outlier and duplicate-matching techniques |

### 5.1 Research gaps identified
1. **Detection without healing:** Production tools (TFX, Deequ, Great Expectations) detect data problems but leave repair to humans.
2. **Healing without pipelines:** Data-repair research (HoloClean) fixes static datasets, not running pipelines with schema, volume and infrastructure faults.
3. **Concepts without measurements:** Recent self-healing pipeline papers are largely architectural and conceptual, with few open, measured implementations.
4. **Safety:** Few works combine confidence scoring, policy gating and post-repair verification for data pipeline fixes.
5. **Cost and lock-in:** Commercial "data observability" tools are expensive and vendor-locked, which puts them out of reach for students and small teams.

**Our contribution:** an open-source, working, end-to-end self-healing batch pipeline with a fault-injection benchmark and quantitative evaluation (MTTR, auto-fix rate, detection F1) against a non-healing baseline.

---

## 6. Requirements Specification

### 6.1 Functional requirements
| ID | Requirement |
|---|---|
| FR1 | The system shall ingest data from CSV files, a SQLite database and a REST API. |
| FR2 | The system shall clean, validate and transform the data and load it into a warehouse database. |
| FR3 | The system shall orchestrate tasks as a dependency graph (DAG) with retries. |
| FR4 | The system shall record metadata for every run: status, durations, row counts, schema snapshot and data profile. |
| FR5 | The system shall inject configurable faults for testing. |
| FR6 | The system shall detect schema drift, data-quality issues, volume/freshness anomalies and distribution drift. |
| FR7 | The system shall classify the detected fault type and estimate a confidence score. |
| FR8 | The system shall select and apply a remediation action from a playbook. |
| FR9 | The system shall re-validate data after remediation and roll back if verification fails. |
| FR10 | The system shall escalate low-confidence / high-risk incidents to a human via alerts. |
| FR11 | The system shall store every incident (symptoms, diagnosis, action, outcome) in a knowledge base. |
| FR12 | The system shall display pipeline health, incidents and repairs on a dashboard. |

### 6.2 Non-functional requirements
| ID | Requirement |
|---|---|
| NFR1 | **Reliability:** Reruns of the same batch must be idempotent (no duplicate loads). |
| NFR2 | **Safety:** No destructive automatic fix without confidence ≥ threshold and successful verification. |
| NFR3 | **Auditability:** Every automatic action is logged with reason and evidence. |
| NFR4 | **Performance:** Detection + diagnosis overhead < 10% of pipeline run time. |
| NFR5 | **Modularity:** Detection, diagnosis and remediation are pluggable modules. |
| NFR6 | **Portability:** Runs on Windows/Linux with Python; containerisable with Docker. |
| NFR7 | **Usability:** Dashboard understandable by non-engineers. |

### 6.3 Hardware requirements
- Processor: Intel i5 / Ryzen 5 or above
- RAM: 8 GB minimum (16 GB recommended if running a local LLM)
- Storage: 10 GB free

### 6.4 Software requirements
- OS: Windows 10/11 or Linux
- Python 3.11+ (developed on 3.13)
- Libraries: pandas, NumPy, requests, PyYAML, scikit-learn, SciPy, Streamlit, pytest
- Database: SQLite (development), PostgreSQL (optional deployment)
- Optional: Ollama (local LLM), Docker, Apache Airflow

---

## 7. Dataset

**Domain:** E-commerce sales (orders, products and currency exchange rates).

We use a **synthetic, realistic data generator** plus a **live public API** because:
- We need a long history of *normal* runs to learn baselines, which a generator can produce for any number of days.
- We need *ground-truth labels* for injected faults to measure detection and diagnosis accuracy.
- The data is reproducible (fixed random seed) and has no privacy issues.

| Source | Type | Content |
|---|---|---|
| Daily orders | CSV file per day (`orders_YYYY-MM-DD.csv`) | order_id, customer_id, product_id, quantity, unit_price, currency, order_timestamp, country, payment_method, status |
| Product catalogue | SQLite database (`source_products.db`) | product_id, product_name, category, cost_price_usd |
| Exchange rates | REST API: Frankfurter (`api.frankfurter.app`, free, no key) | Daily rates USD→INR/EUR/GBP, with cached fallback |

The design is source-agnostic, so a public dataset (e.g. the Olist Brazilian e-commerce dataset from Kaggle) can be swapped in later.

---

## 8. Technology Stack

| Layer | Technology | Why |
|---|---|---|
| Language | Python 3.13 | Standard for data engineering and ML |
| Data processing | pandas, NumPy | Per-batch cleaning and repair |
| Big data | Apache Spark / PySpark | Profiles the full batch history in one distributed job to train the anomaly detector |
| Orchestration | Custom lightweight DAG runner | Mirrors Airflow concepts (DAG, tasks, retries, logical date); runs natively on Windows |
| Storage | SQLite (warehouse + metadata); PostgreSQL as needed | Zero-setup, file-based, SQL-compatible |
| Data validation | Custom rule engine | Format, range and consistency checks before and after repair |
| Drift detection | SciPy (KS test, chi-square), PSI | Proven statistical methods |
| ML | scikit-learn (Isolation Forest, Random Forest) | Batch anomaly detection, ML imputation; lightweight, explainable |
| Dashboard & visualization | **Power BI Desktop** | Data-quality dashboard, before/after comparison, repair reports (reads exported CSV tables) |
| Human review | Command-line review tool (`review.py`) | Approve or reject low-confidence repairs |
| Testing | pytest | Unit and integration tests |
| Versioning | Git + GitHub | Collaboration |

Not used: Apache Kafka (streaming is out of scope), FastAPI/React (replaced by Power BI).

---

## 9. System Architecture

```mermaid
flowchart LR
    subgraph SRC[Data Sources]
        A1[Orders CSV]
        A2[Products DB]
        A3[Exchange-rate API]
    end

    subgraph PIPE[ETL Pipeline - DAG Orchestrator]
        B1[Ingest] --> B2[Validate & Transform] --> B3[Load]
    end

    FI[Fault Injector] -.injects faults.-> SRC
    SRC --> B1
    B3 --> WH[(Data Warehouse)]

    PIPE -- logs, metrics, schema, profiles --> MON[Monitoring & Metadata Store]

    subgraph AI[AI Self-Healing Engine]
        D1[Anomaly Detection<br/>rules + stats + Isolation Forest]
        D2[Diagnosis<br/>fault classifier + LLM RCA]
        D3[Policy & Decision Engine]
        D4[Remediation Playbook]
        D5[Verification]
    end

    MON --> D1 --> D2 --> D3
    D3 -- high confidence --> D4 --> D5
    D3 -- low confidence --> HUM[Human Alert]
    D5 -- success --> PIPE
    D5 -- failure --> RB[Rollback + Escalate]
    D5 --> KB[(Incident Knowledge Base)]
    KB --> D2
    MON --> DASH[Dashboard]
    KB --> DASH
```

### Module description
| Module | Responsibility |
|---|---|
| Data sources | Provide raw orders, products and exchange rates |
| Fault injector | Introduces controlled faults with labels for testing |
| ETL pipeline | Ingests, transforms and loads data; tasks run as a DAG with retries |
| Monitoring & metadata store | Stores run status, durations, row counts, schema snapshots and data profiles |
| Anomaly detection | Flags abnormal runs/data using rules, statistical tests and ML |
| Diagnosis | Identifies fault type + root cause + confidence |
| Policy & decision engine | Chooses an action; auto-heal vs escalate based on confidence and risk |
| Remediation playbook | Executes repair actions (retry, column remap, cast, impute, dedupe, quarantine, fallback, rollback) |
| Verification | Re-runs validation after a fix and rolls back if it fails |
| Incident knowledge base | Stores incidents and outcomes, used for learning and retrieval |
| Dashboard & alerts | Visualises health and notifies humans |

---

## 10. Fault Taxonomy & Healing Strategy

| ID | Fault | Detection method | Remediation |
|---|---|---|---|
| F1 | Schema drift: column renamed | Schema diff vs last good snapshot | Auto-map column by name similarity + value profile |
| F2 | Schema drift: type changed | Schema diff / type check | Safe type cast; quarantine uncastable rows |
| F3 | Schema drift: column missing | Schema diff | Fill from default / fallback source, or escalate |
| F4 | Missing-value spike | Null-rate vs baseline | Impute (median/mode) or quarantine rows |
| F5 | Duplicate records | Primary-key uniqueness check | Deduplicate |
| F6 | Invalid values / outliers | Range rules + Isolation Forest | Quarantine invalid rows |
| F7 | Volume anomaly (0 or 10× rows) | Row count vs baseline (z-score) | Wait & re-fetch; escalate if persists |
| F8 | Late / missing data | Freshness check | Retry with backoff; fallback to last good data |
| F9 | Source unavailable (API down) | Exception classification | Retry with exponential backoff; use cached data |
| F10 | Distribution drift | KS test / PSI vs reference | Alert + flag (no destructive auto-fix) |

---

## 11. Data Flow Diagrams

### DFD Level 0 (Context diagram)
```mermaid
flowchart LR
    S[Data Sources] -- raw data --> P((Self-Healing<br/>Data Pipeline))
    P -- clean data --> W[(Data Warehouse)]
    P -- alerts & reports --> E[Data Engineer]
    E -- approvals & feedback --> P
    P -- health metrics --> D[Dashboard User]
```

### DFD Level 1
```mermaid
flowchart LR
    S[Data Sources] --> P1((1.0 Ingest))
    P1 -- raw batch --> P2((2.0 Validate & Transform))
    P2 -- clean batch --> P3((3.0 Load))
    P3 --> W[(Warehouse)]
    P1 & P2 & P3 -- metadata --> M[(Metadata Store)]
    M --> P4((4.0 Detect Anomalies))
    P4 -- anomaly --> P5((5.0 Diagnose))
    P5 -- diagnosis --> P6((6.0 Remediate & Verify))
    P6 -- repaired batch --> P2
    P6 -- incident --> K[(Knowledge Base)]
    K --> P5
    P6 -- escalation --> E[Engineer]
```

### DFD Level 2 (Process 6.0: Remediate & Verify)
```mermaid
flowchart LR
    D[Diagnosis] --> A((6.1 Policy Check))
    A -- confidence >= threshold --> B((6.2 Select Action))
    A -- low confidence --> E[Engineer Alert]
    B --> C((6.3 Snapshot Data))
    C --> F((6.4 Apply Fix))
    F --> G((6.5 Re-validate))
    G -- pass --> H((6.6 Resume Pipeline))
    G -- fail --> R((6.7 Rollback)) --> E
    H & R --> K[(Knowledge Base)]
```

---

## 12. UML Diagrams

### Use-case view
```mermaid
flowchart LR
    DE([Data Engineer])
    AN([Analyst / Viewer])
    SCH([Scheduler])
    subgraph System[Self-Healing Pipeline]
        U1(Run pipeline)
        U2(Inject faults)
        U3(Detect anomalies)
        U4(Diagnose fault)
        U5(Auto-heal)
        U6(Approve / reject fix)
        U7(View dashboard)
        U8(Receive alerts)
        U9(Retrain models)
    end
    SCH --> U1
    DE --> U2
    DE --> U6
    DE --> U8
    DE --> U9
    AN --> U7
    U1 -.includes.-> U3
    U3 -.includes.-> U4
    U4 -.extends.-> U5
```

### Sequence diagram (fault occurs and is healed)
```mermaid
sequenceDiagram
    participant S as Scheduler
    participant P as Pipeline
    participant M as Metadata Store
    participant D as Detector
    participant G as Diagnoser
    participant R as Remediator
    participant K as Knowledge Base
    S->>P: run(batch_date)
    P->>M: log schema, profile, row counts
    M->>D: new run metrics
    D->>D: rules + stats + Isolation Forest
    D->>G: anomaly(symptoms)
    G->>K: similar past incidents?
    K-->>G: past fixes
    G->>R: diagnosis(fault=F1, confidence=0.92)
    R->>R: policy check, apply fix
    R->>P: re-validate & resume
    P-->>R: validation passed
    R->>K: store incident + outcome
```

### Class diagram
```mermaid
classDiagram
    class Pipeline {
        +run(batch_date)
        +tasks: List~Task~
    }
    class Task {
        +name
        +depends_on
        +retries
        +execute(context)
    }
    class MetadataStore {
        +log_run()
        +log_task()
        +save_schema()
        +save_profile()
    }
    class AnomalyDetector {
        +detect(run_metrics) Anomaly[]
    }
    class Diagnoser {
        +diagnose(anomaly) Diagnosis
    }
    class PolicyEngine {
        +decide(diagnosis) Action
    }
    class Remediator {
        +apply(action, data)
        +rollback()
    }
    class Verifier {
        +verify(data) bool
    }
    class KnowledgeBase {
        +store(incident)
        +similar(symptoms)
    }
    Pipeline "1" *-- "many" Task
    Pipeline --> MetadataStore
    MetadataStore --> AnomalyDetector
    AnomalyDetector --> Diagnoser
    Diagnoser --> KnowledgeBase
    Diagnoser --> PolicyEngine
    PolicyEngine --> Remediator
    Remediator --> Verifier
    Remediator --> KnowledgeBase
```

### Flowchart: self-healing loop
```mermaid
flowchart TD
    A[Start batch run] --> B[Ingest]
    B --> C[Collect metadata & profile]
    C --> D{Anomaly detected?}
    D -- No --> E[Transform & Load] --> Z[End: success]
    D -- Yes --> F[Diagnose fault + confidence]
    F --> G{Confidence >= threshold<br/>and action is safe?}
    G -- No --> H[Alert engineer] --> Y[End: escalated]
    G -- Yes --> I[Snapshot & apply fix]
    I --> J{Verification passed?}
    J -- Yes --> K[Log incident] --> E
    J -- No --> L[Rollback] --> H
```

---

## 13. Evaluation Plan

| Metric | Meaning |
|---|---|
| Detection Precision / Recall / F1 | How accurately injected faults are detected |
| Diagnosis accuracy | % of faults assigned the correct fault type |
| Auto-heal success rate | % of faults fixed automatically and passing verification |
| False remediation rate | % of fixes applied when not needed or that were wrong |
| MTTR (Mean Time To Recovery) | Average time from fault to healthy pipeline |
| Data quality score | % of rows passing validation in the warehouse |

**Experiment:** Run batches with injected faults (known ground truth) through:
(a) a conventional rule-based cleaner (drop duplicates, mean/mode fill, IQR clipping), and (b) AutoHeal. Compare the metrics above plus cell-level accuracy against the clean data. First results are in `docs/phases/Phase2_AI_Diagnosis_Self_Healing.md`.

---

## 14. Implementation Phases and Timeline

| Phase (presentation) | Scope | Status |
|---|---|---|
| **1. Foundation and Data Quality** | Planning, requirements, architecture; base ETL for files, DB and API; schema, statistics and run metadata; fault injection; basic detection and repair | Done |
| **2. AI Diagnosis and Self-Healing** | Anomaly detection and quality monitoring; diagnosis of likely causes; recovery engine; confidence scoring, verification, rollback, quarantine; repair history | Done |
| **3. Dashboard, Testing and Evaluation** | Power BI dashboard; integration; fault-scenario, reliability and performance testing; comparison with baseline; report and demo | Next |

```mermaid
gantt
    title AutoHeal: Timeline
    dateFormat  YYYY-MM-DD
    section Phase 1
    Foundation and data quality           :done, 2026-10-20, 2026-11-25
    Review 1                              :milestone, 2026-11-30, 0d
    section Phase 2
    AI diagnosis and self-healing         :done, 2026-11-25, 2026-12-31
    Review 2                              :milestone, 2027-02-05, 0d
    section Phase 3
    Power BI dashboard                    :2027-01-05, 2027-02-05
    Testing and evaluation                :2027-02-05, 2027-03-20
    Report, paper and demo                :2027-03-20, 2027-04-25
    Final review                          :milestone, 2027-04-30, 0d
```
*(Dates are a proposal; adjust to the college review calendar.)*

---

## 15. Expected Outcomes
- A working self-healing pipeline that automatically recovers from common faults.
- A reproducible fault-injection benchmark.
- Quantitative evidence of reduced MTTR and improved data quality compared with a baseline.
- Dashboard, documentation, report and a possible research paper.

## 16. Future Scope
- Streaming pipelines (Kafka / Spark Structured Streaming).
- Reinforcement-learning-based remediation policy.
- Lineage-aware impact analysis across many pipelines.
- Integration with Airflow / dbt in a cloud deployment.

## 17. References
1. J. O. Kephart and D. M. Chess, "The Vision of Autonomic Computing," *IEEE Computer*, vol. 36, no. 1, 2003.
2. D. Sculley et al., "Hidden Technical Debt in Machine Learning Systems," *NeurIPS*, 2015.
3. X. Chu, I. F. Ilyas, S. Krishnan and J. Wang, "Data Cleaning: Overview and Emerging Challenges," *ACM SIGMOD*, 2016.
4. T. Rekatsinas, X. Chu, I. F. Ilyas and C. Ré, "HoloClean: Holistic Data Repairs with Probabilistic Inference," *PVLDB*, vol. 10, no. 11, 2017.
5. D. Baylor et al., "TFX: A TensorFlow-Based Production-Scale Machine Learning Platform," *ACM KDD*, 2017.
6. S. Schelter et al., "Automating Large-Scale Data Quality Verification," *PVLDB*, vol. 11, no. 12, 2018.
7. N. Polyzotis, S. Roy, S. E. Whang and M. Zinkevich, "Data Lifecycle Challenges in Production Machine Learning: A Survey," *ACM SIGMOD Record*, 2018.
8. E. Breck, N. Polyzotis, S. Roy, S. E. Whang and M. Zinkevich, "Data Validation for Machine Learning," *SysML*, 2019.
9. F. T. Liu, K. M. Ting and Z.-H. Zhou, "Isolation Forest," *IEEE ICDM*, 2008.
10. S. Rabanser, S. Günnemann and Z. C. Lipton, "Failing Loudly: An Empirical Study of Methods for Detecting Dataset Shift," *NeurIPS*, 2019.
11. C. Koutras et al., "Valentine: Evaluating Matching Techniques for Dataset Discovery," *IEEE ICDE*, 2021.
12. T. Ahmed et al., "Recommending Root-Cause and Mitigation Steps for Cloud Incidents using Large Language Models," *ICSE*, 2023.
13. Y. Chen et al., "Automatic Root Cause Analysis via Large Language Models for Cloud Incidents," *EuroSys*, 2024.
14. V. K. R. Mittamidi, "Machine Learning-Enabled Self-Healing Data Pipelines: An Autonomous Architecture for Failure Detection, Diagnostic Reasoning, and Automated Remediation," *AIJCST*, vol. 6, no. 6, 2024.
15. S. Eshun et al., "Agentic Self-Healing for Data and AI Pipelines: An Affordable Vendor-Agnostic Architecture using Open-Source Software," arXiv:2608.01955, 2026.
16. J. Tan et al., "Safe and Adaptive Cloud Healing: Verifying LLM-Generated Recovery Plans with a Neural-Symbolic World Model," arXiv:2607.01595, 2026.
17. pavan2131, "self-healing-data-pipeline," GitHub repository: https://github.com/pavan2131/self-healing-data-pipeline
