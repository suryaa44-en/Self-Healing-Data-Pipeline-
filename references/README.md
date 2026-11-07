# Reference Papers: AI-Based Self-Healing Data Pipeline

## Base paper

**00_BASE: V. K. R. Mittamidi, "Machine Learning-Enabled Self-Healing Data Pipelines: An Autonomous Architecture for Failure Detection, Diagnostic Reasoning, and Automated Remediation," *American International Journal of Computer Science and Technology (AIJCST)*, vol. 6, no. 6, pp. 98–108, 2024.**
https://aijcst.org/index.php/aijcst/article/view/271

Why it is the base paper:
- It addresses the same problem: data pipelines that detect, diagnose and repair their own failures.
- It proposes a five-layer architecture (telemetry, knowledge, detection, diagnosis, governed remediation), which our system design follows.
- It defines a fault taxonomy and a fault-injection evaluation method, which our fault types and evaluation plan build on.
- It argues for "constrained autonomy" (auto-repair only with high confidence and a safe rollback), which matches our policy and verification layer.
- **Gap we address:** the paper is mostly conceptual. We provide a working, open-source implementation with measured results (quality score, MTTR, auto-fix rate).

## Supporting papers (PDFs in this folder)

| File | Paper | Used for |
|---|---|---|
| 01 | Eshun et al., "Agentic Self-Healing for Data and AI Pipelines: An Affordable Vendor-Agnostic Architecture using Open-Source Software," arXiv:2608.01955, 2026 | Open-source reference architecture, policy checks, human approval |
| 02 | Tan et al., "Safe and Adaptive Cloud Healing: Verifying LLM-Generated Recovery Plans with a Neural-Symbolic World Model," arXiv:2607.01595, 2026 | Verifying a fix before and after applying it |
| 03 | Schelter et al., "Automating Large-Scale Data Quality Verification," PVLDB 11(12), 2018 (Amazon Deequ) | Data-quality rules and metric history |
| 04 | Breck et al., "Data Validation for Machine Learning," SysML, 2019 | Schema and data validation design |
| 05 | Polyzotis et al., "Data Lifecycle Challenges in Production Machine Learning: A Survey," SIGMOD Record, 2018 | Problem motivation (schema drift, data errors) |
| 06 | Liu, Ting & Zhou, "Isolation Forest," IEEE ICDM, 2008 | ML anomaly detection |
| 07 | Rabanser, Günnemann & Lipton, "Failing Loudly: An Empirical Study of Methods for Detecting Dataset Shift," NeurIPS, 2019 | Distribution-drift detection (KS test) |
| 08 | Rekatsinas et al., "HoloClean: Holistic Data Repairs with Probabilistic Inference," PVLDB 10(11), 2017 | Automatic data repair |
| 09 | Koutras et al., "Valentine: Evaluating Matching Techniques for Dataset Discovery," ICDE, 2021 | Auto-mapping renamed columns |
| 10 | Ahmed et al., "Recommending Root-Cause and Mitigation Steps for Cloud Incidents using Large Language Models," ICSE, 2023 | LLM-based diagnosis |
| 11 | Chen et al., "Automatic Root Cause Analysis via Large Language Models for Cloud Incidents" (RCACopilot), EuroSys, 2024 | Incident knowledge base and retrieval |
| 12 | Sculley et al., "Hidden Technical Debt in Machine Learning Systems," NeurIPS, 2015 | Motivation: pipeline fragility |

## Papers from the review presentation (literature review slide)

| File | Paper | Used for |
|---|---|---|
| 13 | H. Foidl, V. Golendukhina, R. Ramler & M. Felderer, "Data Pipeline Quality: Influencing Factors, Root Causes of Data-related Issues, and Processing Problem Areas for Developers," *Journal of Systems and Software* 207, 2024 (arXiv:2309.07067) | Data-type validation, ingestion reliability, metadata |
| 14 | P.-O. Côté, A. Nikanjam, N. Ahmed, D. Humeniuk & F. Khomh, "Data Cleaning and Machine Learning: A Systematic Literature Review," *Automated Software Engineering* 31, 2024 (arXiv:2310.01765) | Choice of imputation, outlier and duplicate techniques |
| 15 | G. Mecca, P. Papotti, D. Santoro & E. Veltri, "BUNNI: Discover Repair Actions for Data Cleaning" (discussion paper, CEUR Vol-4182). Full paper: "BUNNI: Learning Repair Actions in Rule-driven Data Cleaning," *ACM JDIQ* 16(2), 2024, https://doi.org/10.1145/3665930 (paywalled) | Confidence-based repair with human review |
| – | M. Abdelaal, A. B. Yayak, K. Klede & H. Schöning, "ReClean: Reinforcement Learning for Automated Data Cleaning in ML Pipelines," ICDE Workshops (DBML) 2024, pp. 324–330. IEEE: https://ieeexplore.ieee.org/document/10555058/ (paywalled); code: https://github.com/mohamedyd/ReClean | Intelligent selection of repair actions |
| – | "Self-Healing Data Pipelines: AI-Enabled Error Detection and Recovery in Cloud" (2025) | **Not located.** No paper with this exact title was found online; it appears only as a section heading on a ResearchGate page. Ask whoever added it to the slides for the PDF or link, or replace it with paper 00 or 01 above. |

## Not freely available (access via college library / IEEE Xplore / ACM DL)

- J. O. Kephart & D. M. Chess, "The Vision of Autonomic Computing," IEEE Computer 36(1), 2003. https://doi.org/10.1109/MC.2003.1160055 (MAPE-K self-healing loop)
- X. Chu, I. F. Ilyas, S. Krishnan & J. Wang, "Data Cleaning: Overview and Emerging Challenges," SIGMOD, 2016. https://doi.org/10.1145/2882903.2912574
- D. Baylor et al., "TFX: A TensorFlow-Based Production-Scale Machine Learning Platform," KDD, 2017. https://doi.org/10.1145/3097983.3098021
- Reference implementation: https://github.com/pavan2131/self-healing-data-pipeline
