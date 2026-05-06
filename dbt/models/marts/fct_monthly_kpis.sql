-- =============================================================
-- fct_monthly_kpis
-- =============================================================
-- One row per month containing the KPI snapshot used by the
-- executive dashboard. Refreshed nightly.
--
-- Granularity: month
-- Primary key: month_start_date
-- =============================================================

{{ config(
    materialized = 'table',
    indexes      = [{'columns': ['month_start_date'], 'unique': True}]
) }}

WITH months AS (
    SELECT DISTINCT
        DATE_TRUNC('month', date_actual) AS month_start_date
    FROM {{ ref('stg_dates') }}
    WHERE date_actual BETWEEN '2023-01-01' AND CURRENT_DATE
),

active_subs_per_month AS (
    SELECT
        m.month_start_date,
        COUNT(DISTINCT s.subscription_id)            AS active_subscriptions,
        COUNT(DISTINCT s.user_id)                    AS active_customers,
        SUM(s.mrr_contribution_usd)                  AS mrr_usd
    FROM months m
    LEFT JOIN {{ ref('stg_subscriptions') }} s
      ON m.month_start_date BETWEEN DATE_TRUNC('month', s.started_at)
                               AND DATE_TRUNC('month', COALESCE(s.ended_at, CURRENT_DATE))
    GROUP BY 1
),

revenue_per_month AS (
    SELECT
        DATE_TRUNC('month', transaction_date) AS month_start_date,
        SUM(CASE WHEN status = 'succeeded' AND type = 'charge'
                 THEN amount_usd ELSE 0 END) AS gross_revenue_usd,
        SUM(CASE WHEN status = 'succeeded' AND type = 'refund'
                 THEN ABS(amount_usd) ELSE 0 END) AS refunds_usd,
        COUNT(CASE WHEN status = 'failed' THEN 1 END) AS failed_charges
    FROM {{ ref('stg_transactions') }}
    GROUP BY 1
)

SELECT
    a.month_start_date,
    a.active_subscriptions,
    a.active_customers,
    ROUND(a.mrr_usd, 2)                          AS mrr_usd,
    ROUND(a.mrr_usd * 12, 2)                     AS arr_usd,
    ROUND(COALESCE(r.gross_revenue_usd, 0), 2)   AS gross_revenue_usd,
    ROUND(COALESCE(r.refunds_usd, 0), 2)         AS refunds_usd,
    ROUND(COALESCE(r.gross_revenue_usd, 0) - COALESCE(r.refunds_usd, 0), 2) AS net_revenue_usd,
    COALESCE(r.failed_charges, 0)                AS failed_charges,
    ROUND(100.0 * COALESCE(r.failed_charges, 0)
          / NULLIF(a.active_subscriptions, 0), 2) AS failed_charge_rate_pct
FROM active_subs_per_month a
LEFT JOIN revenue_per_month r ON r.month_start_date = a.month_start_date
ORDER BY a.month_start_date
