"""AutoHeal engine (Phase 2): detection, diagnosis, recovery, verification.

    detection.py   finds issues: cell rules, near-duplicates, schema drift, batch anomalies, data drift
    diagnosis.py   explains the likely cause of each issue from the evidence
    imputation.py  ML imputation that measures its own accuracy (= repair confidence)
    recovery.py    proposes repairs with confidence and applies the auto-apply policy
    engine.py      runs the full detect -> diagnose -> repair -> verify loop for one batch
    store.py       persists incidents, repairs, review queue and learned schema aliases
    features.py    batch-level quality features (pandas); spark_features.py is the PySpark version
"""
