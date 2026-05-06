"""
Test suite for SaaS metrics engine.
Runs against a small fixture warehouse to keep CI fast.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.analytics import saas_metrics


@pytest.fixture(scope='module')
def warehouse_conn():
    """Connect to the real warehouse if available, else skip."""
    db_path = Path('/home/claude/digital-business-analytics/data/processed/warehouse.db')
    if not db_path.exists():
        pytest.skip(f'Warehouse not found at {db_path} — run ETL first.')
    conn = sqlite3.connect(db_path)
    yield conn
    conn.close()


# ============================================================
# Schema tests — validate the warehouse contract
# ============================================================

def test_warehouse_has_all_tables(warehouse_conn):
    expected = {'dim_user', 'dim_plan', 'dim_date',
                'fact_subscription', 'fact_transaction',
                'fact_web_session', 'fact_support_ticket'}
    tables = pd.read_sql(
        "SELECT name FROM sqlite_master WHERE type='table'", warehouse_conn
    )['name'].tolist()
    missing = expected - set(tables)
    assert not missing, f'Missing tables: {missing}'


def test_no_orphan_subscriptions(warehouse_conn):
    """Every subscription must reference an existing user."""
    n = pd.read_sql("""
        SELECT COUNT(*) AS n FROM fact_subscription s
        LEFT JOIN dim_user u ON u.user_id = s.user_id
        WHERE u.user_id IS NULL
    """, warehouse_conn)['n'].iloc[0]
    assert n == 0


def test_no_negative_prices(warehouse_conn):
    n = pd.read_sql(
        "SELECT COUNT(*) AS n FROM fact_subscription WHERE monthly_price_usd < 0",
        warehouse_conn
    )['n'].iloc[0]
    assert n == 0


def test_subscription_status_values(warehouse_conn):
    """Status field must only contain known values."""
    statuses = pd.read_sql(
        "SELECT DISTINCT status FROM fact_subscription", warehouse_conn
    )['status'].tolist()
    assert set(statuses).issubset({'active', 'churned'})


# ============================================================
# Metrics engine tests
# ============================================================

def test_monthly_mrr_returns_dataframe(warehouse_conn):
    df = saas_metrics.monthly_mrr(warehouse_conn)
    assert isinstance(df, pd.DataFrame)
    assert {'month', 'mrr', 'arr', 'active_subscriptions'}.issubset(df.columns)
    assert len(df) > 0


def test_monthly_mrr_is_monotonic_in_month(warehouse_conn):
    df = saas_metrics.monthly_mrr(warehouse_conn).sort_values('month')
    assert df['month'].is_monotonic_increasing


def test_arr_equals_mrr_times_12(warehouse_conn):
    df = saas_metrics.monthly_mrr(warehouse_conn)
    diff = (df['arr'] - df['mrr'] * 12).abs().max()
    assert diff < 0.01, 'ARR must equal MRR * 12'


def test_clv_by_channel_all_channels_have_users(warehouse_conn):
    df = saas_metrics.clv_by_channel(warehouse_conn)
    assert (df['users'] > 0).all()
    assert df['revenue_share_pct'].sum() == pytest.approx(100.0, abs=0.5)


def test_churn_rate_in_valid_range(warehouse_conn):
    result = saas_metrics.churn_rates(warehouse_conn)
    assert 0 <= result['customer_churn_rate_pct'] <= 100
    assert 0 <= result['revenue_churn_rate_pct'] <= 100


def test_cohort_nrr_starts_at_100(warehouse_conn):
    df = saas_metrics.cohort_nrr(warehouse_conn)
    starting = df[df['months_since_start'] == 0]
    assert (starting['nrr_pct'] == 100.0).all(), \
        'Cohorts must always start at 100% NRR by definition'
