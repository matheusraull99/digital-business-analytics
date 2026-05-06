"""
ETL Pipeline — Raw CSV to Analytics Warehouse
=============================================
Loads the raw CSVs into a local SQLite warehouse with the dimensional
schema defined in sql/ddl/01_schema.sql.

Why SQLite?
-----------
Production warehouses (Snowflake, BigQuery, Redshift) are not available
for a portfolio repo. SQLite is portable, zero-config, and supports the
SQL features we need (window functions, CTEs, JSON since 3.38).

Pipeline stages
---------------
1. extract:   read raw CSVs from data/raw/
2. transform: build dim_date, dim_plan, normalize keys, add audit columns
3. load:      truncate-and-replace into the warehouse
4. validate:  row counts and referential integrity checks
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

# ---------- Configuration ----------
PROJECT_ROOT = Path('/home/claude/digital-business-analytics')
RAW_DIR = PROJECT_ROOT / 'data' / 'raw'
PROCESSED_DIR = PROJECT_ROOT / 'data' / 'processed'
WAREHOUSE_PATH = PROCESSED_DIR / 'warehouse.db'
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(message)s',
    datefmt='%H:%M:%S'
)
log = logging.getLogger('etl')


# ============================================================
# Helpers
# ============================================================

def get_connection(db_path: Path = WAREHOUSE_PATH) -> sqlite3.Connection:
    """Return a SQLite connection with foreign keys enabled."""
    conn = sqlite3.connect(db_path)
    conn.execute('PRAGMA foreign_keys = ON;')
    return conn


def build_dim_date(start: str = '2022-01-01', end: str = '2026-12-31') -> pd.DataFrame:
    """Build a date dimension covering the analysis range plus buffer."""
    dates = pd.date_range(start, end, freq='D')
    return pd.DataFrame({
        'date_id': dates.strftime('%Y%m%d').astype(int),
        'date_actual': dates.date,
        'day_of_week': dates.dayofweek + 1,
        'day_name': dates.day_name(),
        'day_of_month': dates.day,
        'day_of_year': dates.dayofyear,
        'week_of_year': dates.isocalendar().week,
        'month_number': dates.month,
        'month_name': dates.month_name(),
        'quarter': dates.quarter,
        'year': dates.year,
        'is_weekend': dates.dayofweek >= 5,
        'fiscal_quarter': 'FY' + (dates.year % 100).astype(str) + '-Q' + dates.quarter.astype(str),
    })


def build_dim_plan() -> pd.DataFrame:
    return pd.DataFrame([
        {'plan_id': 1, 'plan_name': 'Starter',    'monthly_price_usd':  19.00, 'plan_tier': 1},
        {'plan_id': 2, 'plan_name': 'Pro',        'monthly_price_usd':  49.00, 'plan_tier': 2},
        {'plan_id': 3, 'plan_name': 'Business',   'monthly_price_usd': 149.00, 'plan_tier': 3},
        {'plan_id': 4, 'plan_name': 'Enterprise', 'monthly_price_usd': 499.00, 'plan_tier': 4},
    ])


# ============================================================
# Stages
# ============================================================

def extract() -> dict[str, pd.DataFrame]:
    """Read raw CSVs."""
    log.info('Extract: reading raw CSVs')
    raw = {
        'users':           pd.read_csv(RAW_DIR / 'users.csv', parse_dates=['signup_date']),
        'subscriptions':   pd.read_csv(RAW_DIR / 'subscriptions.csv', parse_dates=['started_at', 'ended_at']),
        'transactions':    pd.read_csv(RAW_DIR / 'transactions.csv', parse_dates=['transaction_date']),
        'web_sessions':    pd.read_csv(RAW_DIR / 'web_sessions.csv', parse_dates=['session_date']),
        'support_tickets': pd.read_csv(RAW_DIR / 'support_tickets.csv', parse_dates=['created_at']),
    }
    for name, df in raw.items():
        log.info(f'  {name:>16}: {len(df):>9,} rows')
    return raw


def transform(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Apply transformations and produce final tables."""
    log.info('Transform: building dimensions and normalizing facts')

    plan_map = {p['plan_name']: p['plan_id'] for _, p in build_dim_plan().iterrows()}

    # dim_user — flag is_active_today using the latest subscription
    users = raw['users'].copy()
    active_user_ids = set(
        raw['subscriptions']
        .loc[raw['subscriptions']['status'] == 'active', 'user_id']
        .unique()
    )
    users['is_active_today'] = users['user_id'].isin(active_user_ids)

    # fact_subscription — add plan_id FK
    subs = raw['subscriptions'].copy()
    subs['plan_id'] = subs['plan'].map(plan_map)
    subs = subs.drop(columns=['plan'])

    # fact_transaction — add date_id
    txn = raw['transactions'].copy()
    txn['date_id'] = txn['transaction_date'].dt.strftime('%Y%m%d').astype(int)

    # fact_web_session — add date_id
    sess = raw['web_sessions'].copy()
    sess['date_id'] = sess['session_date'].dt.strftime('%Y%m%d').astype(int)

    # fact_support_ticket — add date_id
    tick = raw['support_tickets'].copy()
    tick['date_id'] = tick['created_at'].dt.strftime('%Y%m%d').astype(int)

    return {
        'dim_date': build_dim_date(),
        'dim_user': users,
        'dim_plan': build_dim_plan(),
        'fact_subscription': subs,
        'fact_transaction': txn,
        'fact_web_session': sess,
        'fact_support_ticket': tick,
    }


def load(tables: dict[str, pd.DataFrame]) -> None:
    """Truncate and replace warehouse tables."""
    log.info(f'Load: writing to {WAREHOUSE_PATH}')

    # Recreate schema
    schema_sql = (PROJECT_ROOT / 'sql' / 'ddl' / '01_schema.sql').read_text()
    conn = get_connection()
    try:
        # Drop existing tables to avoid FK conflicts
        for tbl in ['fact_support_ticket', 'fact_web_session', 'fact_transaction',
                    'fact_subscription', 'dim_user', 'dim_plan', 'dim_date']:
            conn.execute(f'DROP TABLE IF EXISTS {tbl};')
        # Create from DDL
        conn.executescript(schema_sql)

        # Load — order matters because of FKs
        load_order = ['dim_date', 'dim_plan', 'dim_user',
                      'fact_subscription', 'fact_transaction',
                      'fact_web_session', 'fact_support_ticket']

        for name in load_order:
            df = tables[name]
            df.to_sql(name, conn, if_exists='append', index=False, chunksize=10_000)
            log.info(f'  loaded {name:>22}: {len(df):>9,} rows')

        conn.commit()
    finally:
        conn.close()


def validate() -> None:
    """Run smoke tests on the loaded warehouse."""
    log.info('Validate: running referential integrity checks')

    conn = get_connection()
    try:
        checks = [
            ('subscriptions with missing user', """
                SELECT COUNT(*) FROM fact_subscription s
                LEFT JOIN dim_user u ON u.user_id = s.user_id
                WHERE u.user_id IS NULL
            """),
            ('transactions with missing subscription', """
                SELECT COUNT(*) FROM fact_transaction t
                LEFT JOIN fact_subscription s ON s.subscription_id = t.subscription_id
                WHERE s.subscription_id IS NULL
            """),
            ('subscriptions with invalid plan', """
                SELECT COUNT(*) FROM fact_subscription s
                LEFT JOIN dim_plan p ON p.plan_id = s.plan_id
                WHERE p.plan_id IS NULL
            """),
        ]
        all_pass = True
        for desc, sql in checks:
            n = conn.execute(sql).fetchone()[0]
            status = 'PASS' if n == 0 else f'FAIL ({n} bad rows)'
            log.info(f'  {desc:>40}: {status}')
            if n > 0:
                all_pass = False

        if not all_pass:
            raise ValueError('Validation failed — see log for details')

        # Row counts
        log.info('  Row counts:')
        for tbl in ['dim_user', 'dim_plan', 'dim_date',
                    'fact_subscription', 'fact_transaction',
                    'fact_web_session', 'fact_support_ticket']:
            n = conn.execute(f'SELECT COUNT(*) FROM {tbl}').fetchone()[0]
            log.info(f'    {tbl:>22}: {n:>9,}')
    finally:
        conn.close()


def run_pipeline() -> None:
    """Full ETL run: extract -> transform -> load -> validate."""
    started = datetime.now()
    log.info('=' * 60)
    log.info('ETL pipeline started')
    log.info('=' * 60)

    raw = extract()
    tables = transform(raw)
    load(tables)
    validate()

    elapsed = (datetime.now() - started).total_seconds()
    log.info('=' * 60)
    log.info(f'Pipeline completed in {elapsed:.1f}s')
    log.info('=' * 60)


if __name__ == '__main__':
    run_pipeline()
