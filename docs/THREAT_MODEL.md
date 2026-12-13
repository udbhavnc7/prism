# PRISM Threat Model & Safety Controls

PRISM translates plain-English analytical requests and tabular uploads into executable artifacts. Because both untrusted files and generated plans can cause harm, execution enforces strict trust boundaries at every stage.

| Threat Vector | Mitigation in PRISM | Primary Code |
| --- | --- | --- |
| Arbitrary code execution from NL/LLM | Plans compile strictly to a typed `AnalysisPlan` AST validated independently; no free-form Python or raw SQL is accepted or evaluated. | `prism/schemas.py`, `prism/validator.py`, `prism/compiler.py` |
| SQL injection via crafted column headers or filters | Identifiers pass slugification and double-quote escaping (`"` -> `""`); filter literals pass parameterized DuckDB bindings (`?`); extensions & external FS access are disabled. | `prism/compiler.py`, `prism/executor.py` |
| Spreadsheet formula injection (`=CMD`, `+`, `-`, `@`) | Ingestion quarantines raw bytes as Parquet; profiler detects formula prefixes cleanly, keeping values inert literal strings (never evaluated as formulas). | `prism/profile.py` |
| Unbounded memory / disk / cardinality exhaustion | Hard limits in `Settings`: `max_upload_bytes` (100 MB), `max_rows` (5M), `max_output_rows` (10k), `query_memory_limit` (1GB), `max_output_cardinality` (1M), bounded CV/horizon/cluster caps. | `prism/config.py`, `prism/ingest.py`, `prism/executor.py` |
| Data leakage & holdout contamination in AutoML | Test split held out before fitting imputers/encoders/scalers; identifier/constant/temporal leakage excluded by default; numeric target correlation (`|r| >= 0.98`) flagged; group/time splits supported. | `prism/ml/planner.py`, `prism/ml/trainer.py`, `prism/ml/features.py` |
| PII exfiltration to external model APIs | Automatic regex & column-name PII detection (`email`, `phone`, `ssn`, `credit_card`, `ip_address`, `address`) masks metadata samples and `/plans/context` omits raw rows; default planner runs 100% locally. | `prism/profile.py`, `prism/llm.py` |
| Workspace access | The application assumes one trusted workspace per deployment. Clients can supply owner labels and several list routes aggregate across owners. Bind to loopback and place any remote access behind an authenticated HTTPS proxy. Give mutually untrusted groups separate instances and storage. | `prism/api.py`, `docker-compose.yml` |
| Untrusted artifact / pickle deserialization | Prediction & download endpoints verify registered model paths resolve strictly inside configured `Settings.models_dir`; arbitrary paths return HTTP 409. | `prism/api.py` (`_trusted_model_path`) |
| Stale worker state on crash / restart | SQLite runs WAL + busy timeout; API startup marks lingering `RUNNING` jobs `FAILED` rather than silently retrying uncertain operations. | `prism/store.py` (`recover_stale_jobs`), `prism/api.py` |
