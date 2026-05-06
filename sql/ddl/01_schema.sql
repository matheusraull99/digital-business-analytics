-- =============================================================
-- Digital Business Analytics — Star Schema DDL
-- =============================================================
-- Target warehouse: Snowflake / BigQuery / Postgres-compatible.
-- This file creates the dimensional model used by all marts and
-- analytics queries downstream.
--
-- Design notes
-- ------------
-- * dim_date is built once and reused; surrogate key = date_id (YYYYMMDD).
-- * Type-2 SCDs are out of scope here: we accept overwrite on dimensions
--   for simplicity, which matches the operational reporting use case
--   described in the originating brief.
-- * fact_subscription_events captures lifecycle transitions (start,
--   churn, upgrade, downgrade) and is the source of truth for cohort
--   and retention analysis.
-- =============================================================

-- ----------------- DIMENSIONS -----------------

CREATE TABLE IF NOT EXISTS dim_date (
    date_id          INTEGER PRIMARY KEY,         -- YYYYMMDD
    date_actual      DATE        NOT NULL,
    day_of_week      SMALLINT    NOT NULL,         -- 1=Mon .. 7=Sun
    day_name         VARCHAR(10) NOT NULL,
    day_of_month     SMALLINT    NOT NULL,
    day_of_year      SMALLINT    NOT NULL,
    week_of_year     SMALLINT    NOT NULL,
    month_number     SMALLINT    NOT NULL,
    month_name       VARCHAR(10) NOT NULL,
    quarter          SMALLINT    NOT NULL,
    year             SMALLINT    NOT NULL,
    is_weekend       BOOLEAN     NOT NULL,
    fiscal_quarter   VARCHAR(8)  NOT NULL          -- e.g. 'FY24-Q3'
);

CREATE TABLE IF NOT EXISTS dim_user (
    user_id              VARCHAR(10) PRIMARY KEY,
    signup_date          DATE        NOT NULL,
    country              VARCHAR(20) NOT NULL,
    acquisition_channel  VARCHAR(30) NOT NULL,
    age                  SMALLINT,
    company_size         VARCHAR(30),
    industry             VARCHAR(30),
    is_active_today      BOOLEAN     NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS dim_plan (
    plan_id              SMALLINT    PRIMARY KEY,
    plan_name            VARCHAR(20) NOT NULL UNIQUE,
    monthly_price_usd    DECIMAL(10, 2) NOT NULL,
    plan_tier            SMALLINT    NOT NULL          -- 1=Starter .. 4=Enterprise
);

-- ----------------- FACTS -----------------

CREATE TABLE IF NOT EXISTS fact_subscription (
    subscription_id      VARCHAR(10) PRIMARY KEY,
    user_id              VARCHAR(10) NOT NULL,
    plan_id              SMALLINT    NOT NULL,
    started_at           DATE        NOT NULL,
    ended_at             DATE,
    status               VARCHAR(15) NOT NULL,         -- active, churned
    churn_reason         VARCHAR(20),
    billing_cycle        VARCHAR(10) NOT NULL,         -- monthly, annual
    monthly_price_usd    DECIMAL(10, 2) NOT NULL,

    FOREIGN KEY (user_id) REFERENCES dim_user(user_id),
    FOREIGN KEY (plan_id) REFERENCES dim_plan(plan_id)
);

CREATE INDEX IF NOT EXISTS idx_fact_sub_user        ON fact_subscription(user_id);
CREATE INDEX IF NOT EXISTS idx_fact_sub_started     ON fact_subscription(started_at);
CREATE INDEX IF NOT EXISTS idx_fact_sub_status      ON fact_subscription(status);

CREATE TABLE IF NOT EXISTS fact_transaction (
    transaction_id       VARCHAR(11) PRIMARY KEY,
    subscription_id      VARCHAR(10) NOT NULL,
    user_id              VARCHAR(10) NOT NULL,
    transaction_date     DATE        NOT NULL,
    date_id              INTEGER     NOT NULL,
    amount_usd           DECIMAL(12, 2) NOT NULL,
    type                 VARCHAR(20) NOT NULL,         -- charge, refund, failed_charge
    payment_method       VARCHAR(20) NOT NULL,
    status               VARCHAR(15) NOT NULL,

    FOREIGN KEY (subscription_id) REFERENCES fact_subscription(subscription_id),
    FOREIGN KEY (user_id)         REFERENCES dim_user(user_id),
    FOREIGN KEY (date_id)         REFERENCES dim_date(date_id)
);

CREATE INDEX IF NOT EXISTS idx_fact_txn_date    ON fact_transaction(transaction_date);
CREATE INDEX IF NOT EXISTS idx_fact_txn_user    ON fact_transaction(user_id);
CREATE INDEX IF NOT EXISTS idx_fact_txn_status  ON fact_transaction(status);

CREATE TABLE IF NOT EXISTS fact_web_session (
    session_id           VARCHAR(11) PRIMARY KEY,
    user_id              VARCHAR(10) NOT NULL,
    session_date         DATE        NOT NULL,
    date_id              INTEGER     NOT NULL,
    duration_seconds     INTEGER     NOT NULL,
    pages_viewed         SMALLINT    NOT NULL,
    device_type          VARCHAR(10) NOT NULL,

    FOREIGN KEY (user_id) REFERENCES dim_user(user_id),
    FOREIGN KEY (date_id) REFERENCES dim_date(date_id)
);

CREATE INDEX IF NOT EXISTS idx_fact_session_date  ON fact_web_session(session_date);
CREATE INDEX IF NOT EXISTS idx_fact_session_user  ON fact_web_session(user_id);

CREATE TABLE IF NOT EXISTS fact_support_ticket (
    ticket_id            VARCHAR(10) PRIMARY KEY,
    user_id              VARCHAR(10) NOT NULL,
    created_at           DATE        NOT NULL,
    date_id              INTEGER     NOT NULL,
    category             VARCHAR(20) NOT NULL,
    priority             VARCHAR(10) NOT NULL,
    resolved_in_hours    INTEGER     NOT NULL,
    csat_score           SMALLINT,                     -- 1..5

    FOREIGN KEY (user_id) REFERENCES dim_user(user_id),
    FOREIGN KEY (date_id) REFERENCES dim_date(date_id)
);

CREATE INDEX IF NOT EXISTS idx_fact_ticket_date     ON fact_support_ticket(created_at);
CREATE INDEX IF NOT EXISTS idx_fact_ticket_user     ON fact_support_ticket(user_id);
CREATE INDEX IF NOT EXISTS idx_fact_ticket_priority ON fact_support_ticket(priority);
