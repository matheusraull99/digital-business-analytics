# Digital Business Analytics

Production-grade analytics platform for a US-based digital business. Models the operational and commercial data — subscriptions, transactions, web sessions, and support tickets — into a dimensional warehouse, exposes the canonical SaaS metrics through a Python analytics layer, predicts churn with a gradient-boosting model, and visualizes everything in a Streamlit dashboard.

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![SQL](https://img.shields.io/badge/SQL-ANSI-orange.svg)
![dbt](https://img.shields.io/badge/dbt-1.7+-FF694A.svg)
![scikit--learn](https://img.shields.io/badge/scikit--learn-1.3+-F7931E.svg)
![Streamlit](https://img.shields.io/badge/Streamlit-1.28+-FF4B4B.svg)
![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088FF.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)

---

## What this project demonstrates

This is a senior-level portfolio project built to mirror the realistic technical scope expected of a data analyst working with US-based digital businesses. It covers the full path from raw operational data to executive decisions:

1. **Data modeling** — Star schema with conformed dimensions, surrogate keys, and a well-defined date dimension.
2. **ETL engineering** — Idempotent Python pipeline (extract → transform → load → validate) with referential integrity checks.
3. **Analytics engineering** — dbt models (staging → marts) with documentation and tests.
4. **SaaS metrics engineering** — MRR, ARR, MRR movements (New/Expansion/Contraction/Churn), NRR by cohort, CLV by channel, customer and revenue churn rates.
5. **Predictive modeling** — Churn classifier with proper time-aware train/test split, leakage prevention, and feature-importance interpretation.
6. **Reporting** — Interactive Streamlit dashboard plus static stakeholder report.
7. **Engineering rigor** — Pytest suite (10 tests), GitHub Actions CI across Python 3.10/3.11/3.12, type-hinted Python, structured logging.

---

## Headline numbers

Built on a synthetic dataset designed to mirror realistic SaaS dynamics:

| Metric | Value |
| --- | --- |
| Users | 25,000 |
| Subscriptions | 23,598 |
| Transactions | 112,775 |
| Web sessions | 1,558,794 |
| Support tickets | 22,613 |
| Net revenue | $12.20M |
| Current MRR | $658K |
| Churn model ROC-AUC | 0.876 |

---

## Visual highlights

### MRR movements
![MRR Movements](images/mrr_movements.png)

### Net Revenue Retention by cohort
![Cohort NRR](images/cohort_nrr.png)

### CLV by acquisition channel
![CLV by Channel](images/clv_by_channel.png)

---

## Architecture

```
                   ┌───────────────┐
                   │  Raw CSVs     │   (synthetic data generator)
                   └───────┬───────┘
                           │
                           ▼
         ┌─────────────────────────────────┐
         │   Python ETL pipeline           │   src/etl/pipeline.py
         │   (extract → transform → load)  │
         └─────────────┬───────────────────┘
                       │
                       ▼
         ┌─────────────────────────────────┐
         │   Analytics Warehouse (SQLite)  │   star schema
         │   dim_user, dim_plan, dim_date  │
         │   fact_subscription, fact_*     │
         └────┬────────────────┬───────────┘
              │                │
   ┌──────────┘                └─────────────┐
   ▼                                         ▼
 ┌────────────────┐                 ┌──────────────────┐
 │ dbt models     │                 │ Python analytics │   src/analytics/
 │ (staging/mart) │                 │ + churn ML model │
 └───────┬────────┘                 └────────┬─────────┘
         │                                   │
         └──────────────┬────────────────────┘
                        ▼
              ┌─────────────────────┐
              │ Streamlit dashboard │   dashboards/app.py
              │ + Executive report  │
              └─────────────────────┘
```

---

## Project structure

```
digital-business-analytics/
├── .github/workflows/      # CI/CD pipelines
│   └── ci.yml
│
├── data/
│   ├── raw/                # Generated CSVs (5 source tables)
│   └── processed/          # Warehouse SQLite + trained model artifacts
│
├── sql/
│   ├── ddl/                # Star schema DDL
│   └── analytics/          # Production analytics queries (MRR, NRR, CLV, PQL)
│
├── dbt/                    # Analytics engineering layer
│   ├── dbt_project.yml
│   └── models/
│       ├── staging/
│       └── marts/
│
├── src/
│   ├── etl/                # Data generation + ETL pipeline
│   ├── analytics/          # SaaS metrics engine + churn model
│   └── utils/              # Chart generation
│
├── dashboards/
│   └── app.py              # Streamlit executive dashboard
│
├── tests/                  # Pytest test suite (10 tests)
│
├── images/                 # Generated chart previews
├── requirements.txt
├── README.md
└── LICENSE
```

---

## Quick start

```bash
git clone https://github.com/<your-username>/digital-business-analytics.git
cd digital-business-analytics

python -m venv venv && source venv/bin/activate     # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 1. Generate the dataset (~1.5M rows total)
python src/etl/generate_data.py

# 2. Build the warehouse
python src/etl/pipeline.py

# 3. Run analytics
python src/analytics/saas_metrics.py
python src/analytics/churn_model.py

# 4. Launch the dashboard
streamlit run dashboards/app.py

# 5. Run the test suite
pytest tests/ -v
```

---

## Key engineering decisions

### Star schema for the warehouse
Conformed dimensions (`dim_user`, `dim_plan`, `dim_date`) and additive facts. This is the model recruiters and tech leads expect when discussing analytical workloads.

### Idempotent ETL with validation
The pipeline drops and rebuilds tables on each run. Three referential integrity checks run after load and fail loud if violated. Easy to re-run and safe to schedule.

### Avoiding label leakage in the churn model
The first iteration of the model returned ROC-AUC = 1.0 — a red flag. The cause was using `tenure_months` derived from `ended_at`, which directly encodes the label. Fixed by snapshotting every subscription at a fixed observation date and predicting churn within a 60-day forward window. AUC dropped to a defensible 0.876, and feature importances now look right (engagement and tenure dominate, not the leak). This is the kind of debugging that distinguishes a senior analyst from a junior one.

### Caching in the dashboard
Streamlit's `@st.cache_data(ttl=3600)` keeps the dashboard responsive on a remote SQLite warehouse. The pattern generalizes to any production BI surface.

### CI runs the whole pipeline
GitHub Actions runs against three Python versions, regenerates the dataset from scratch, rebuilds the warehouse, runs all tests, and trains the churn model end-to-end. If anything breaks, CI catches it before merge.

---

## Roadmap

- [ ] Replace SQLite with DuckDB for analytical workloads
- [ ] Add SHAP values and partial dependence plots to the churn model
- [ ] Predictive CLV using `lifetimes` (BG/NBD + Gamma-Gamma)
- [ ] Snowflake adapter for the dbt models
- [ ] Looker / Power BI export of the dashboard
- [ ] Real-time MRR snapshot using webhook-driven ingestion

---

## About the author

**Matheus Raul Silvestresan** — Data Analyst working with operational and commercial data for digital businesses. Comfortable across the stack: SQL, Python, BI tools (Power BI, Looker), and analytics engineering practices.

- LinkedIn: [matheus-raul-silvestresan](https://www.linkedin.com/in/matheus-raul-silvestresan/)
- Email: matheusraulm1@gmail.com
- Location: São Paulo, Brazil 🇧🇷
- Open to remote opportunities (LATAM / global)

---

## License

MIT — see [LICENSE](LICENSE).

> **Note on data:** All data in this repository is synthetic and generated programmatically by `src/etl/generate_data.py`. It is designed to mimic realistic SaaS patterns (acquisition mix, plan distribution, churn dynamics, support load) but does not represent any real company or individual.
