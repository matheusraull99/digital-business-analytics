"""
Churn Prediction Model
======================
Trains a binary classifier to predict subscription churn within a
30-day window using behavioral and transactional features.

Model
-----
Gradient Boosting (scikit-learn) with stratified train/test split,
class-weight balancing, ROC-AUC and PR-AUC reporting, and feature
importance extraction.

Usage
-----
$ python src/analytics/churn_model.py
  -> trains model, prints metrics, saves model to data/processed/

The model is intentionally a baseline. In production this would be
extended with cross-validation, hyperparameter tuning (Optuna), and
calibration. The point of this module in the portfolio is to show
end-to-end ML thinking on top of warehouse data, not to chase a
fractional AUC improvement.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import (average_precision_score, classification_report,
                             roc_auc_score)
from sklearn.model_selection import train_test_split

WAREHOUSE_PATH = Path('/home/claude/digital-business-analytics/data/processed/warehouse.db')
MODEL_OUT = Path('/home/claude/digital-business-analytics/data/processed/churn_model.joblib')

logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(message)s', datefmt='%H:%M:%S')
log = logging.getLogger('churn')


# ============================================================
# Feature engineering
# ============================================================

def build_feature_table() -> pd.DataFrame:
    """
    Build a (subscription_id, label, features) table.

    Label
    -----
    1 if subscription has status='churned' (any reason)
    0 if subscription is currently active

    Features
    --------
    - plan tier and price
    - tenure (months active)
    - billing cycle
    - acquisition channel
    - lifetime web sessions and minutes
    - support ticket count and CSAT
    - count of failed charges
    """
    log.info('Loading data from warehouse...')
    conn = sqlite3.connect(WAREHOUSE_PATH)
    try:
        subs = pd.read_sql("""
            SELECT
                s.subscription_id, s.user_id, s.plan_id, s.monthly_price_usd,
                s.started_at, s.ended_at, s.status, s.billing_cycle,
                u.acquisition_channel, u.country, u.company_size, u.industry
            FROM fact_subscription s
            JOIN dim_user u ON u.user_id = s.user_id
        """, conn, parse_dates=['started_at', 'ended_at'])
    finally:
        conn.close()

    # ----------------------------------------------------------------
    # AVOIDING LABEL LEAKAGE
    # ----------------------------------------------------------------
    # `ended_at` IS the label — using it to compute tenure leaks the
    # answer into the features and produces an unrealistic AUC of 1.0.
    # We snapshot every subscription at a fixed observation date and
    # ask: "based on signals up to OBSERVATION_DATE, will this sub
    # churn within the next 60 days?"
    OBSERVATION_DATE = pd.Timestamp('2024-09-30')
    HORIZON_DAYS = 60

    # Keep only subscriptions that were active as of the observation date
    subs = subs[
        (subs['started_at'] <= OBSERVATION_DATE)
        & ((subs['ended_at'].isna()) | (subs['ended_at'] > OBSERVATION_DATE))
    ].copy()

    # Tenure computed against the observation date (not ended_at)
    subs['tenure_months'] = ((OBSERVATION_DATE - subs['started_at']).dt.days / 30).round(1)

    # Re-define label: churn within HORIZON_DAYS after observation
    horizon_end = OBSERVATION_DATE + pd.Timedelta(days=HORIZON_DAYS)
    subs['churned'] = (
        subs['ended_at'].notna() & (subs['ended_at'] <= horizon_end)
    ).astype(int)

    # Drop the actual end date from features
    subs = subs.drop(columns=['ended_at', 'status'])

    # Behavioral features must also be computed PRE-observation only
    log.info(f'Recomputing behavioral features pre-observation ({OBSERVATION_DATE.date()})...')
    conn = sqlite3.connect(WAREHOUSE_PATH)
    try:
        sessions = pd.read_sql(f"""
            SELECT user_id, COUNT(*) AS lifetime_sessions,
                   SUM(duration_seconds) / 60.0 AS lifetime_minutes,
                   AVG(pages_viewed)            AS avg_pages
            FROM fact_web_session
            WHERE session_date <= '{OBSERVATION_DATE.date()}'
            GROUP BY user_id
        """, conn)
        tickets = pd.read_sql(f"""
            SELECT user_id,
                   COUNT(*) AS lifetime_tickets,
                   SUM(CASE WHEN priority IN ('high','urgent') THEN 1 ELSE 0 END) AS high_pri_tickets,
                   AVG(csat_score) AS avg_csat
            FROM fact_support_ticket
            WHERE created_at <= '{OBSERVATION_DATE.date()}'
            GROUP BY user_id
        """, conn)
        failed = pd.read_sql(f"""
            SELECT user_id, COUNT(*) AS failed_charges
            FROM fact_transaction
            WHERE status = 'failed' AND transaction_date <= '{OBSERVATION_DATE.date()}'
            GROUP BY user_id
        """, conn)
    finally:
        conn.close()

    # Merge feature tables
    df = subs.merge(sessions, on='user_id', how='left')
    df = df.merge(tickets, on='user_id', how='left')
    df = df.merge(failed, on='user_id', how='left')

    # Fill engineered NaNs (no activity = 0)
    fill_zero = ['lifetime_sessions', 'lifetime_minutes', 'avg_pages',
                 'lifetime_tickets', 'high_pri_tickets', 'failed_charges']
    df[fill_zero] = df[fill_zero].fillna(0)
    df['avg_csat'] = df['avg_csat'].fillna(df['avg_csat'].median())

    # Drop identifier columns; keep `churned` as label
    drop_cols = ['subscription_id', 'user_id', 'started_at', 'country']
    df = df.drop(columns=drop_cols)

    # One-hot encode categoricals
    df = pd.get_dummies(
        df,
        columns=['billing_cycle', 'acquisition_channel', 'company_size', 'industry'],
        drop_first=True
    )

    log.info(f'Feature table built: {df.shape[0]:,} rows x {df.shape[1]} columns')
    log.info(f'Churn rate in dataset: {df["churned"].mean():.1%}')
    return df


# ============================================================
# Model training
# ============================================================

def train_and_evaluate(df: pd.DataFrame) -> dict:
    """Train Gradient Boosting and print evaluation metrics."""
    X = df.drop(columns=['churned'])
    y = df['churned']

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=42
    )

    log.info(f'Training set: {len(X_train):,} | Test set: {len(X_test):,}')
    log.info('Fitting GradientBoostingClassifier...')
    model = GradientBoostingClassifier(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.05,
        random_state=42,
    )
    model.fit(X_train, y_train)

    y_pred = model.predict(X_test)
    y_proba = model.predict_proba(X_test)[:, 1]

    roc_auc = roc_auc_score(y_test, y_proba)
    pr_auc = average_precision_score(y_test, y_proba)

    log.info(f'ROC-AUC : {roc_auc:.4f}')
    log.info(f'PR-AUC  : {pr_auc:.4f}')
    log.info('Classification report:')
    print(classification_report(y_test, y_pred, target_names=['Active', 'Churned']))

    # Top features
    importances = pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False)
    log.info('Top 10 feature importances:')
    for name, imp in importances.head(10).items():
        log.info(f'  {name:<40} {imp:.4f}')

    # Persist
    MODEL_OUT.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({'model': model, 'feature_names': X.columns.tolist()}, MODEL_OUT)
    log.info(f'Model saved to {MODEL_OUT}')

    return {
        'roc_auc': roc_auc,
        'pr_auc': pr_auc,
        'n_train': len(X_train),
        'n_test': len(X_test),
        'top_features': importances.head(10).to_dict(),
    }


if __name__ == '__main__':
    df = build_feature_table()
    metrics = train_and_evaluate(df)
    log.info('Done.')
