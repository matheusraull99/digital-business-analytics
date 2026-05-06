-- =============================================================
-- stg_subscriptions
-- =============================================================
-- Source: warehouse.fact_subscription
-- Purpose: light cleaning + alias to canonical column names that
-- downstream marts expect.
-- =============================================================

WITH source AS (
    SELECT * FROM {{ source('raw', 'fact_subscription') }}
),

renamed AS (
    SELECT
        subscription_id,
        user_id,
        plan_id,
        billing_cycle,
        monthly_price_usd                                AS mrr_contribution_usd,
        CAST(started_at AS DATE)                         AS started_at,
        CAST(ended_at   AS DATE)                         AS ended_at,
        status,
        churn_reason,
        DATE_DIFF('day', started_at, COALESCE(ended_at, CURRENT_DATE)) AS lifetime_days,
        CASE WHEN status = 'churned' THEN TRUE ELSE FALSE END          AS is_churned,
        CASE
            WHEN ended_at IS NULL THEN 'active'
            WHEN DATE_DIFF('day', ended_at, CURRENT_DATE) <= 30 THEN 'recently_churned'
            ELSE 'churned'
        END                                              AS subscription_state
    FROM source
)

SELECT * FROM renamed
