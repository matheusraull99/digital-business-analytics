# Data directory

Files in this directory are **not committed to git** — they are generated locally by running the pipeline.

## Regenerate

```bash
# 1. Generate raw CSVs
python src/etl/generate_data.py

# 2. Build warehouse (writes data/processed/warehouse.db)
python src/etl/pipeline.py

# 3. (Optional) train churn model (writes data/processed/churn_model.joblib)
python src/analytics/churn_model.py
```

## Why aren't these in git?

- `data/raw/*.csv` — large (~80 MB) and reproducible from a single seed.
- `data/processed/warehouse.db` — derived from raw; would balloon git history.
- `data/processed/*.joblib` — trained model artifacts; rebuilt by CI on every run.

The `.gitignore` excludes them. CI rebuilds everything from scratch on each push, which means the README's instructions are continuously verified to work.
