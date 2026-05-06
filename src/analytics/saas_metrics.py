"""
SaaS Metrics Engine
===================
Computes the canonical SaaS KPIs from the warehouse:

  * MRR (Monthly Recurring Revenue) and MRR movements
  * ARR (Annual Recurring Revenue)
  * Net Revenue Retention (NRR)
  * Gross Revenue Retention (GRR)
  * Customer churn and revenue churn
  * Customer Lifetime Value (CLV) by segment
  * CAC payback proxy

All functions accept either a `sqlite3.Connection` or a SQLAlchemy
engine and return tidy pandas DataFrames suitable for plotting,
exporting, or downstream modeling.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Union

import numpy as np
import pandas as pd

WAREHOUSE_PATH = Path('/home/claude/digital-business-analytics/data/processed/warehouse.db')


# ============================================================
# Connection helper
# ============================================================

def _conn() -> sqlite3.Connection:
    """Return a read-only-style connection to the warehouse."""
    return sqlite3.connect(WAREHOUSE_PATH)


# ============================================================
# 1. MRR & MRR Movements
# ============================================================

def monthly_mrr(conn: sqlite3.Connection = None) -> pd.DataFrame:
    """
    Compute total MRR for each month in the analysis period.

    A subscription contributes to a month's MRR if it was active for
    any day of that month. Annual subs are normalized to monthly MRR.

    Returns
    -------
    pd.DataFrame with columns: month, mrr, active_subscriptions
    """
    close_after = conn is None
    conn = conn or _conn()
    try:
        # Pull subscriptions and expand month-by-month in pandas
        subs = pd.read_sql("""
            SELECT subscription_id, user_id, monthly_price_usd,
                   started_at, ended_at, billing_cycle
            FROM fact_subscription
        """, conn, parse_dates=['started_at', 'ended_at'])
    finally:
        if close_after:
            conn.close()

    subs['ended_at'] = subs['ended_at'].fillna(pd.Timestamp.today().normalize())

    # Generate (subscription, month) rows
    rows = []
    for _, s in subs.iterrows():
        months = pd.date_range(
            s['started_at'].to_period('M').to_timestamp(),
            s['ended_at'].to_period('M').to_timestamp(),
            freq='MS'
        )
        for m in months:
            rows.append({
                'month': m,
                'subscription_id': s['subscription_id'],
                'mrr_contribution': s['monthly_price_usd'],
            })

    df = pd.DataFrame(rows)
    return (df.groupby('month')
              .agg(mrr=('mrr_contribution', 'sum'),
                   active_subscriptions=('subscription_id', 'nunique'))
              .reset_index()
              .assign(mrr=lambda x: x['mrr'].round(2),
                      arr=lambda x: (x['mrr'] * 12).round(2)))


def mrr_movements(conn: sqlite3.Connection = None) -> pd.DataFrame:
    """
    Decompose MRR change into New / Expansion / Contraction / Churn.

    The four buckets are the canonical SaaS movement categories used
    in board-level reporting. Their sum equals net new MRR for the month.
    """
    close_after = conn is None
    conn = conn or _conn()
    try:
        subs = pd.read_sql("""
            SELECT subscription_id, user_id, monthly_price_usd,
                   started_at, ended_at
            FROM fact_subscription
        """, conn, parse_dates=['started_at', 'ended_at'])
    finally:
        if close_after:
            conn.close()

    subs['ended_at'] = subs['ended_at'].fillna(pd.Timestamp.today().normalize())

    # Build per-user, per-month MRR table
    rows = []
    for _, s in subs.iterrows():
        months = pd.date_range(
            s['started_at'].to_period('M').to_timestamp(),
            s['ended_at'].to_period('M').to_timestamp(),
            freq='MS'
        )
        for m in months:
            rows.append({'month': m, 'user_id': s['user_id'],
                         'mrr': s['monthly_price_usd']})

    df = (pd.DataFrame(rows)
          .groupby(['month', 'user_id'])['mrr'].sum()
          .reset_index())

    # Pivot so we can lag user-level MRR
    df = df.sort_values(['user_id', 'month'])
    df['prev_mrr'] = df.groupby('user_id')['mrr'].shift(1)

    # Detect churn months: presence in t-1, absence in t
    pivot = df.pivot(index='user_id', columns='month', values='mrr')
    churn_rows = []
    months_sorted = sorted(pivot.columns)
    for i, m in enumerate(months_sorted):
        if i == 0:
            continue
        prev = months_sorted[i - 1]
        churned_users = pivot[(pivot[prev].notna()) & (pivot[m].isna())].index
        for uid in churned_users:
            churn_rows.append({'month': m, 'user_id': uid,
                               'mrr': 0, 'prev_mrr': pivot.loc[uid, prev]})
    churn_df = pd.DataFrame(churn_rows)
    df = pd.concat([df, churn_df], ignore_index=True)

    df['movement_type'] = np.where(df['prev_mrr'].isna(), 'new',
                          np.where(df['mrr'] > df['prev_mrr'], 'expansion',
                          np.where((df['mrr'] < df['prev_mrr']) & (df['mrr'] > 0), 'contraction',
                          np.where((df['mrr'] == 0) & (df['prev_mrr'] > 0), 'churn', 'flat'))))

    df['delta'] = df['mrr'].fillna(0) - df['prev_mrr'].fillna(0)

    movements = (df.groupby(['month', 'movement_type'])['delta'].sum()
                   .unstack(fill_value=0)
                   .reset_index())

    for col in ['new', 'expansion', 'contraction', 'churn']:
        if col not in movements.columns:
            movements[col] = 0

    movements['net_new_mrr'] = (movements['new'] + movements['expansion']
                                 + movements['contraction'] + movements['churn'])
    return movements[['month', 'new', 'expansion', 'contraction', 'churn',
                       'net_new_mrr']].round(2)


# ============================================================
# 2. Churn rates
# ============================================================

def churn_rates(conn: sqlite3.Connection = None) -> dict:
    """
    Compute customer churn rate and revenue churn rate (last full month).
    """
    close_after = conn is None
    conn = conn or _conn()
    try:
        subs = pd.read_sql("""
            SELECT user_id, monthly_price_usd, started_at, ended_at, status
            FROM fact_subscription
        """, conn, parse_dates=['started_at', 'ended_at'])
    finally:
        if close_after:
            conn.close()

    today = pd.Timestamp.today().normalize()
    last_month_start = (today.to_period('M') - 1).to_timestamp()
    last_month_end = today.to_period('M').to_timestamp() - pd.Timedelta(days=1)

    # Customers active at start of last month
    active_at_start = subs[
        (subs['started_at'] <= last_month_start)
        & ((subs['ended_at'].isna()) | (subs['ended_at'] >= last_month_start))
    ]
    n_active_start = active_at_start['user_id'].nunique()
    mrr_at_start = active_at_start['monthly_price_usd'].sum()

    # Of those, how many churned during the month
    churned = active_at_start[
        (active_at_start['ended_at'].notna())
        & (active_at_start['ended_at'] <= last_month_end)
        & (active_at_start['ended_at'] >= last_month_start)
    ]
    n_churned = churned['user_id'].nunique()
    mrr_churned = churned['monthly_price_usd'].sum()

    return {
        'period': f'{last_month_start.date()} to {last_month_end.date()}',
        'customers_at_start':      int(n_active_start),
        'customers_churned':       int(n_churned),
        'customer_churn_rate_pct': round(100 * n_churned / max(n_active_start, 1), 2),
        'mrr_at_start':            round(float(mrr_at_start), 2),
        'mrr_churned':             round(float(mrr_churned), 2),
        'revenue_churn_rate_pct':  round(100 * mrr_churned / max(mrr_at_start, 1), 2),
    }


# ============================================================
# 3. Net Revenue Retention by cohort
# ============================================================

def cohort_nrr(conn: sqlite3.Connection = None, max_months: int = 12) -> pd.DataFrame:
    """
    Net Revenue Retention by acquisition cohort.

    NRR > 100% means a cohort's revenue has grown despite churn —
    expansion is outweighing losses.
    """
    close_after = conn is None
    conn = conn or _conn()
    try:
        subs = pd.read_sql("""
            SELECT user_id, monthly_price_usd, started_at, ended_at
            FROM fact_subscription
        """, conn, parse_dates=['started_at', 'ended_at'])
    finally:
        if close_after:
            conn.close()

    subs['ended_at'] = subs['ended_at'].fillna(pd.Timestamp.today().normalize())

    # First subscription month per user = cohort
    user_first_sub = subs.groupby('user_id')['started_at'].min().reset_index()
    user_first_sub['cohort_month'] = user_first_sub['started_at'].dt.to_period('M').dt.to_timestamp()
    subs = subs.merge(user_first_sub[['user_id', 'cohort_month']], on='user_id')

    rows = []
    for _, s in subs.iterrows():
        months = pd.date_range(
            s['started_at'].to_period('M').to_timestamp(),
            s['ended_at'].to_period('M').to_timestamp(),
            freq='MS'
        )
        for m in months:
            rows.append({'cohort_month': s['cohort_month'], 'revenue_month': m,
                         'mrr': s['monthly_price_usd']})

    df = (pd.DataFrame(rows)
          .groupby(['cohort_month', 'revenue_month'])['mrr'].sum()
          .reset_index())

    df['months_since_start'] = ((df['revenue_month'].dt.year - df['cohort_month'].dt.year) * 12
                                + (df['revenue_month'].dt.month - df['cohort_month'].dt.month))

    starting = (df[df['months_since_start'] == 0]
                .rename(columns={'mrr': 'starting_mrr'})[['cohort_month', 'starting_mrr']])
    df = df.merge(starting, on='cohort_month')
    df['nrr_pct'] = (100 * df['mrr'] / df['starting_mrr']).round(2)

    return df[df['months_since_start'] <= max_months]


# ============================================================
# 4. CLV by acquisition channel
# ============================================================

def clv_by_channel(conn: sqlite3.Connection = None) -> pd.DataFrame:
    close_after = conn is None
    conn = conn or _conn()
    try:
        df = pd.read_sql("""
            SELECT
                u.acquisition_channel,
                u.user_id,
                COALESCE(SUM(CASE WHEN t.status = 'succeeded' AND t.type = 'charge'
                                   THEN t.amount_usd ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN t.status = 'succeeded' AND t.type = 'refund'
                                     THEN ABS(t.amount_usd) ELSE 0 END), 0) AS net_revenue
            FROM dim_user u
            LEFT JOIN fact_transaction t ON t.user_id = u.user_id
            GROUP BY u.acquisition_channel, u.user_id
        """, conn)
    finally:
        if close_after:
            conn.close()

    summary = (df.groupby('acquisition_channel')
                 .agg(users=('user_id', 'count'),
                      avg_clv=('net_revenue', 'mean'),
                      median_clv=('net_revenue', 'median'),
                      total_revenue=('net_revenue', 'sum'))
                 .round(2)
                 .sort_values('total_revenue', ascending=False))
    summary['revenue_share_pct'] = (100 * summary['total_revenue']
                                     / summary['total_revenue'].sum()).round(2)
    return summary.reset_index()


if __name__ == '__main__':
    print('\n--- Latest churn rates ---')
    for k, v in churn_rates().items():
        print(f'  {k:>28}: {v}')

    print('\n--- MRR (last 6 months) ---')
    print(monthly_mrr().tail(6).to_string(index=False))

    print('\n--- CLV by channel ---')
    print(clv_by_channel().to_string(index=False))
