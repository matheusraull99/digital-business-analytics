-- =============================================================
-- Analytics Queries — Digital Business
-- =============================================================
-- Production-grade SQL for the recurring KPI questions:
--   1. Monthly Recurring Revenue (MRR) decomposition
--   2. Net Revenue Retention (NRR) by cohort
--   3. Customer Lifetime Value (CLV) by acquisition channel
--   4. Churn analysis with leading indicators
--   5. Product-Qualified Leads (PQL) scoring
--
-- Conventions
-- -----------
-- * Window functions are used over self-joins where possible.
-- * Date math is ANSI SQL compatible; adjust DATE_TRUNC syntax for
--   your warehouse if needed (Snowflake/BigQuery/Postgres all differ
--   slightly here).
-- =============================================================


-- -------------------------------------------------------------
-- 1. MRR DECOMPOSITION (New / Expansion / Contraction / Churn)
-- -------------------------------------------------------------
-- Decomposes month-over-month MRR change into the four standard SaaS
-- movement buckets. Output drives the "MRR Movements" chart in the
-- exec dashboard.

WITH monthly_user_mrr AS (
    SELECT
        DATE_TRUNC('month', d.date_actual)        AS month,
        s.user_id,
        SUM(s.monthly_price_usd)                  AS user_mrr
    FROM fact_subscription s
    JOIN dim_date d
      ON d.date_actual BETWEEN s.started_at
                          AND COALESCE(s.ended_at, CURRENT_DATE)
    WHERE s.billing_cycle = 'monthly'
    GROUP BY 1, 2
),
mrr_with_lag AS (
    SELECT
        month,
        user_id,
        user_mrr,
        LAG(user_mrr) OVER (PARTITION BY user_id ORDER BY month) AS prev_user_mrr
    FROM monthly_user_mrr
),
movements AS (
    SELECT
        month,
        SUM(CASE WHEN prev_user_mrr IS NULL                THEN user_mrr ELSE 0 END) AS new_mrr,
        SUM(CASE WHEN user_mrr > prev_user_mrr             THEN user_mrr - prev_user_mrr ELSE 0 END) AS expansion_mrr,
        SUM(CASE WHEN user_mrr < prev_user_mrr             THEN user_mrr - prev_user_mrr ELSE 0 END) AS contraction_mrr,
        SUM(CASE WHEN prev_user_mrr IS NOT NULL AND user_mrr IS NULL
                                                           THEN -prev_user_mrr ELSE 0 END) AS churned_mrr,
        SUM(user_mrr)                                                                       AS total_mrr
    FROM mrr_with_lag
    GROUP BY 1
)
SELECT
    month,
    ROUND(new_mrr, 2)         AS new_mrr,
    ROUND(expansion_mrr, 2)   AS expansion_mrr,
    ROUND(contraction_mrr, 2) AS contraction_mrr,
    ROUND(churned_mrr, 2)     AS churned_mrr,
    ROUND(new_mrr + expansion_mrr + contraction_mrr + churned_mrr, 2) AS net_new_mrr,
    ROUND(total_mrr, 2)       AS total_mrr
FROM movements
ORDER BY month;


-- -------------------------------------------------------------
-- 2. NET REVENUE RETENTION (NRR) BY COHORT
-- -------------------------------------------------------------
-- For each acquisition cohort, compares revenue from the cohort in a
-- given month to its starting MRR. NRR > 100% means expansion outweighs
-- churn — the gold standard for SaaS health.

WITH cohort_starting_mrr AS (
    SELECT
        DATE_TRUNC('month', s.started_at) AS cohort_month,
        s.user_id,
        s.monthly_price_usd               AS starting_mrr
    FROM fact_subscription s
    WHERE s.started_at = (
        SELECT MIN(started_at)
        FROM fact_subscription s2
        WHERE s2.user_id = s.user_id
    )
),
cohort_monthly_mrr AS (
    SELECT
        c.cohort_month,
        DATE_TRUNC('month', d.date_actual) AS revenue_month,
        SUM(c.starting_mrr)                AS cohort_starting_mrr,
        SUM(s.monthly_price_usd)           AS cohort_current_mrr
    FROM cohort_starting_mrr c
    JOIN fact_subscription s
      ON s.user_id = c.user_id
    JOIN dim_date d
      ON d.date_actual BETWEEN s.started_at
                          AND COALESCE(s.ended_at, CURRENT_DATE)
    GROUP BY 1, 2
)
SELECT
    cohort_month,
    revenue_month,
    EXTRACT(MONTH FROM AGE(revenue_month, cohort_month))
    + 12 * EXTRACT(YEAR FROM AGE(revenue_month, cohort_month)) AS months_since_start,
    ROUND(cohort_starting_mrr, 2)                              AS starting_mrr,
    ROUND(cohort_current_mrr, 2)                               AS current_mrr,
    ROUND(100.0 * cohort_current_mrr / NULLIF(cohort_starting_mrr, 0), 2) AS nrr_pct
FROM cohort_monthly_mrr
WHERE revenue_month >= cohort_month
ORDER BY cohort_month, revenue_month;


-- -------------------------------------------------------------
-- 3. CLV BY ACQUISITION CHANNEL
-- -------------------------------------------------------------
-- Historical CLV decomposed by the channel that brought the user in.
-- Used to inform CAC budget allocation.

WITH user_revenue AS (
    SELECT
        u.user_id,
        u.acquisition_channel,
        SUM(CASE WHEN t.status = 'succeeded' AND t.type = 'charge'
                 THEN t.amount_usd ELSE 0 END) AS gross_revenue,
        SUM(CASE WHEN t.status = 'succeeded' AND t.type = 'refund'
                 THEN ABS(t.amount_usd) ELSE 0 END) AS refunds,
        COUNT(DISTINCT s.subscription_id)            AS subscriptions_count
    FROM dim_user u
    LEFT JOIN fact_subscription s ON s.user_id = u.user_id
    LEFT JOIN fact_transaction  t ON t.user_id = u.user_id
    GROUP BY 1, 2
)
SELECT
    acquisition_channel,
    COUNT(*)                                                            AS users,
    ROUND(AVG(gross_revenue - refunds), 2)                              AS avg_clv,
    ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY gross_revenue - refunds), 2) AS median_clv,
    ROUND(SUM(gross_revenue - refunds), 2)                              AS total_revenue,
    ROUND(100.0 * SUM(gross_revenue - refunds)
                / SUM(SUM(gross_revenue - refunds)) OVER (), 2)         AS revenue_share_pct
FROM user_revenue
GROUP BY 1
ORDER BY total_revenue DESC;


-- -------------------------------------------------------------
-- 4. CHURN ANALYSIS WITH LEADING INDICATORS
-- -------------------------------------------------------------
-- Joins churned subscriptions with behavioral signals from the 30 days
-- prior to churn. The output is the training set for the churn model.

WITH churned_subs AS (
    SELECT
        s.subscription_id,
        s.user_id,
        s.plan_id,
        s.churn_reason,
        s.ended_at AS churn_date,
        s.ended_at - INTERVAL '30 days' AS lookback_start
    FROM fact_subscription s
    WHERE s.status = 'churned'
),
behavior_signals AS (
    SELECT
        c.subscription_id,
        c.user_id,
        c.churn_reason,
        c.churn_date,
        COUNT(DISTINCT ws.session_date) AS active_days_l30,
        SUM(ws.duration_seconds) / 60.0 AS minutes_l30,
        AVG(ws.pages_viewed)            AS avg_pages_per_session,
        COUNT(DISTINCT t.ticket_id)     AS support_tickets_l30,
        COUNT(DISTINCT CASE WHEN t.priority IN ('high', 'urgent')
                            THEN t.ticket_id END) AS high_priority_tickets_l30,
        AVG(t.csat_score)               AS avg_csat_l30,
        COUNT(DISTINCT CASE WHEN tx.status = 'failed'
                            THEN tx.transaction_id END) AS failed_charges_l30
    FROM churned_subs c
    LEFT JOIN fact_web_session ws
           ON ws.user_id = c.user_id
          AND ws.session_date BETWEEN c.lookback_start AND c.churn_date
    LEFT JOIN fact_support_ticket t
           ON t.user_id = c.user_id
          AND t.created_at BETWEEN c.lookback_start AND c.churn_date
    LEFT JOIN fact_transaction tx
           ON tx.user_id = c.user_id
          AND tx.transaction_date BETWEEN c.lookback_start AND c.churn_date
    GROUP BY 1, 2, 3, 4
)
SELECT
    churn_reason,
    COUNT(*)                                          AS churned_subscriptions,
    ROUND(AVG(active_days_l30), 2)                    AS avg_active_days_l30,
    ROUND(AVG(minutes_l30), 2)                        AS avg_minutes_l30,
    ROUND(AVG(support_tickets_l30), 2)                AS avg_tickets_l30,
    ROUND(AVG(high_priority_tickets_l30), 2)          AS avg_high_priority_tickets,
    ROUND(AVG(avg_csat_l30), 2)                       AS avg_csat,
    ROUND(AVG(failed_charges_l30), 2)                 AS avg_failed_charges
FROM behavior_signals
GROUP BY 1
ORDER BY churned_subscriptions DESC;


-- -------------------------------------------------------------
-- 5. PRODUCT-QUALIFIED LEAD (PQL) SCORING
-- -------------------------------------------------------------
-- Identifies free / starter users with engagement patterns that match
-- those of paying customers — the input list for the SDR team.

WITH user_engagement AS (
    SELECT
        u.user_id,
        u.signup_date,
        u.industry,
        u.company_size,
        COUNT(DISTINCT ws.session_date)               AS active_days_30d,
        SUM(ws.duration_seconds) / 60.0               AS minutes_30d,
        COUNT(DISTINCT CASE WHEN ws.pages_viewed >= 10
                            THEN ws.session_date END) AS deep_session_days,
        MAX(ws.session_date)                          AS last_active_date
    FROM dim_user u
    LEFT JOIN fact_web_session ws
           ON ws.user_id = u.user_id
          AND ws.session_date >= CURRENT_DATE - INTERVAL '30 days'
    LEFT JOIN fact_subscription s
           ON s.user_id = u.user_id
          AND s.status = 'active'
    WHERE s.subscription_id IS NULL OR s.plan_id = 1   -- free or Starter
    GROUP BY 1, 2, 3, 4
),
scored AS (
    SELECT
        user_id,
        industry,
        company_size,
        active_days_30d,
        minutes_30d,
        deep_session_days,
        last_active_date,
        -- Composite PQL score: 0..100
        LEAST(100,
              (active_days_30d * 3)
            + (LEAST(minutes_30d, 600) / 6.0)
            + (deep_session_days * 5)
            + CASE WHEN company_size IN ('Medium (11-50)', 'Large (51-200)',
                                          'Enterprise (200+)') THEN 15 ELSE 0 END
        )::INT AS pql_score
    FROM user_engagement
)
SELECT
    user_id,
    industry,
    company_size,
    pql_score,
    active_days_30d,
    ROUND(minutes_30d, 1) AS minutes_30d,
    deep_session_days,
    last_active_date,
    CASE
        WHEN pql_score >= 70 THEN 'Hot'
        WHEN pql_score >= 50 THEN 'Warm'
        WHEN pql_score >= 30 THEN 'Cool'
        ELSE 'Cold'
    END AS lead_tier
FROM scored
WHERE pql_score >= 30
ORDER BY pql_score DESC
LIMIT 500;
