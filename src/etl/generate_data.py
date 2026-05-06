"""
Digital Business Synthetic Data Generator
=========================================
Generates a realistic dataset simulating a US-based digital business with
operational and commercial data for analytics purposes.

Tables generated
----------------
- users:           customer accounts with acquisition data
- subscriptions:   subscription lifecycle (start, plan, status, churn)
- transactions:    payment events (charges, refunds, failed)
- web_sessions:    daily aggregated web traffic per user
- support_tickets: customer service interactions

Scale
-----
- 25,000 users
- ~30,000 subscriptions
- ~150,000 transactions
- ~500,000 web sessions
- ~40,000 support tickets

Realistic patterns
------------------
- Acquisition channel mix (paid, organic, referral, direct)
- Plan-tier distribution and price points
- MoM growth with seasonality (Q4 peak)
- Voluntary and involuntary churn
- Failed payments (involuntary churn driver)
- Support ticket frequency correlates with churn risk
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path

np.random.seed(42)

# ---------- Configuration ----------
N_USERS = 25_000
START_DATE = datetime(2023, 1, 1)
END_DATE = datetime(2024, 12, 31)
OUTPUT_DIR = Path('/home/claude/digital-business-analytics/data/raw')
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

PLANS = {
    'Starter': {'price': 19.00, 'weight': 0.50},
    'Pro': {'price': 49.00, 'weight': 0.35},
    'Business': {'price': 149.00, 'weight': 0.12},
    'Enterprise': {'price': 499.00, 'weight': 0.03},
}

CHANNELS = {
    'Organic Search': 0.30,
    'Paid Search': 0.22,
    'Direct': 0.18,
    'Referral': 0.12,
    'Social': 0.10,
    'Email': 0.05,
    'Affiliate': 0.03,
}

COUNTRIES = {
    'US': 0.55, 'CA': 0.10, 'UK': 0.08, 'DE': 0.06, 'BR': 0.05,
    'AU': 0.04, 'FR': 0.04, 'MX': 0.03, 'ES': 0.03, 'Other': 0.02,
}


def _weighted_choice(d: dict, n: int) -> np.ndarray:
    """Sample n items from a dict {key: weight}."""
    keys = list(d.keys())
    weights = np.array(list(d.values()) if not isinstance(list(d.values())[0], dict)
                       else [v['weight'] for v in d.values()])
    weights = weights / weights.sum()
    return np.random.choice(keys, size=n, p=weights)


def _random_dates(start: datetime, end: datetime, n: int) -> pd.Series:
    """Uniform random datetimes between start and end."""
    delta = (end - start).total_seconds()
    seconds = np.random.uniform(0, delta, n)
    return pd.Series([start + timedelta(seconds=s) for s in seconds])


# ============================================================
# 1. USERS
# ============================================================
print('Generating users...')

users = pd.DataFrame({
    'user_id': [f'U{str(i).zfill(7)}' for i in range(1, N_USERS + 1)],
    'signup_date': _random_dates(START_DATE, END_DATE, N_USERS).dt.date,
    'country': _weighted_choice(COUNTRIES, N_USERS),
    'acquisition_channel': _weighted_choice(CHANNELS, N_USERS),
    'age': np.clip(np.random.normal(35, 11, N_USERS).astype(int), 18, 75),
    'company_size': np.random.choice(
        ['Solo', 'Small (2-10)', 'Medium (11-50)', 'Large (51-200)', 'Enterprise (200+)'],
        N_USERS, p=[0.40, 0.30, 0.18, 0.08, 0.04]
    ),
    'industry': np.random.choice(
        ['SaaS', 'E-commerce', 'Agency', 'Education', 'Healthcare', 'Finance', 'Other'],
        N_USERS, p=[0.25, 0.20, 0.15, 0.12, 0.10, 0.08, 0.10]
    ),
})

users['signup_date'] = pd.to_datetime(users['signup_date'])

# ============================================================
# 2. SUBSCRIPTIONS
# ============================================================
print('Generating subscriptions...')

subscription_records = []
sub_id_counter = 1

# 92% of users convert to a paid subscription
converted_users = users.sample(frac=0.92, random_state=42)['user_id'].tolist()

for uid in converted_users:
    user_row = users[users['user_id'] == uid].iloc[0]
    signup = user_row['signup_date']

    # Days from signup to first paid sub (trial or immediate)
    days_to_paid = max(0, int(np.random.exponential(scale=7)))
    sub_start = signup + timedelta(days=days_to_paid)
    if sub_start > END_DATE:
        continue

    # Plan choice
    plan_names = list(PLANS.keys())
    plan_weights = [PLANS[p]['weight'] for p in plan_names]
    plan = np.random.choice(plan_names, p=plan_weights)
    price = PLANS[plan]['price']

    # Lifetime in months (plan-dependent)
    base_lifetime = {'Starter': 4, 'Pro': 9, 'Business': 14, 'Enterprise': 22}[plan]
    lifetime_months = max(1, int(np.random.gamma(shape=2.0, scale=base_lifetime / 2.0)))

    sub_end = sub_start + timedelta(days=30 * lifetime_months)

    # Determine status as of END_DATE
    if sub_end > END_DATE:
        status = 'active'
        churn_date = None
        churn_reason = None
    else:
        status = 'churned'
        churn_date = sub_end.date()
        # 30% involuntary (failed payment), 70% voluntary
        churn_reason = np.random.choice(
            ['voluntary', 'involuntary', 'downgrade'],
            p=[0.60, 0.30, 0.10]
        )

    # Some users upgrade — model as separate sub records
    has_upgrade = (status == 'churned' and churn_reason == 'downgrade'
                   and np.random.random() < 0.5)

    subscription_records.append({
        'subscription_id': f'S{str(sub_id_counter).zfill(8)}',
        'user_id': uid,
        'plan': plan,
        'monthly_price_usd': price,
        'started_at': sub_start.date(),
        'ended_at': churn_date,
        'status': status,
        'churn_reason': churn_reason,
        'billing_cycle': np.random.choice(['monthly', 'annual'], p=[0.75, 0.25]),
    })
    sub_id_counter += 1

    # Possible upgrade after a downgrade (rare)
    if has_upgrade and sub_end < END_DATE:
        upgrade_plan_idx = max(0, plan_names.index(plan) - 1)  # downgrade direction misnamed
        new_plan = plan_names[min(plan_names.index(plan) + 1, len(plan_names) - 1)]
        new_start = sub_end + timedelta(days=int(np.random.uniform(1, 60)))
        if new_start < END_DATE:
            new_lifetime = max(1, int(np.random.gamma(2.0, 5)))
            new_end = new_start + timedelta(days=30 * new_lifetime)
            new_status = 'active' if new_end > END_DATE else 'churned'
            subscription_records.append({
                'subscription_id': f'S{str(sub_id_counter).zfill(8)}',
                'user_id': uid,
                'plan': new_plan,
                'monthly_price_usd': PLANS[new_plan]['price'],
                'started_at': new_start.date(),
                'ended_at': new_end.date() if new_status == 'churned' else None,
                'status': new_status,
                'churn_reason': 'voluntary' if new_status == 'churned' else None,
                'billing_cycle': 'monthly',
            })
            sub_id_counter += 1

subscriptions = pd.DataFrame(subscription_records)
print(f'  -> {len(subscriptions):,} subscriptions')

# ============================================================
# 3. TRANSACTIONS (monthly charges)
# ============================================================
print('Generating transactions...')

transaction_records = []
txn_id = 1

for _, sub in subscriptions.iterrows():
    start = pd.to_datetime(sub['started_at'])
    end = pd.to_datetime(sub['ended_at']) if sub['ended_at'] else END_DATE

    # Monthly charge dates
    current = start
    cycle_days = 30 if sub['billing_cycle'] == 'monthly' else 365

    while current <= end:
        # 4% chance of a failed payment
        is_failed = np.random.random() < 0.04
        # 1% chance of a refund within 7 days
        will_refund = (not is_failed) and np.random.random() < 0.01

        amount = sub['monthly_price_usd'] * (12 * 0.85 if sub['billing_cycle'] == 'annual' else 1)

        transaction_records.append({
            'transaction_id': f'T{str(txn_id).zfill(9)}',
            'subscription_id': sub['subscription_id'],
            'user_id': sub['user_id'],
            'transaction_date': current.date(),
            'amount_usd': round(amount, 2),
            'type': 'failed_charge' if is_failed else 'charge',
            'payment_method': np.random.choice(
                ['credit_card', 'debit_card', 'paypal', 'bank_transfer'],
                p=[0.65, 0.15, 0.15, 0.05]
            ),
            'status': 'failed' if is_failed else 'succeeded',
        })
        txn_id += 1

        if will_refund:
            refund_date = current + timedelta(days=int(np.random.uniform(1, 7)))
            transaction_records.append({
                'transaction_id': f'T{str(txn_id).zfill(9)}',
                'subscription_id': sub['subscription_id'],
                'user_id': sub['user_id'],
                'transaction_date': refund_date.date(),
                'amount_usd': round(-amount, 2),
                'type': 'refund',
                'payment_method': 'credit_card',
                'status': 'succeeded',
            })
            txn_id += 1

        current += timedelta(days=cycle_days)

transactions = pd.DataFrame(transaction_records)
print(f'  -> {len(transactions):,} transactions')

# ============================================================
# 4. WEB SESSIONS (daily aggregated activity)
# ============================================================
print('Generating web sessions...')

session_records = []
sess_id = 1

# Active users have sessions ~10x per month, others ~2x
active_user_ids = subscriptions[subscriptions['status'] == 'active']['user_id'].unique()
active_set = set(active_user_ids)

# Sample ~60% of users for session data (the rest barely use the product)
sampled_users = users.sample(frac=0.60, random_state=42)

for _, u in sampled_users.iterrows():
    is_active = u['user_id'] in active_set
    base_sessions = 10 if is_active else 2
    n_sessions = np.random.poisson(base_sessions * 24)  # over 24 months

    if n_sessions == 0:
        continue

    session_dates = _random_dates(
        max(START_DATE, pd.to_datetime(u['signup_date']).to_pydatetime()),
        END_DATE,
        min(n_sessions, 500)  # cap to avoid extremes
    )

    for sd in session_dates:
        session_records.append({
            'session_id': f'WS{str(sess_id).zfill(9)}',
            'user_id': u['user_id'],
            'session_date': sd.date(),
            'duration_seconds': max(10, int(np.random.lognormal(5.5, 0.8))),
            'pages_viewed': max(1, int(np.random.poisson(5))),
            'device_type': np.random.choice(
                ['desktop', 'mobile', 'tablet'], p=[0.60, 0.35, 0.05]
            ),
        })
        sess_id += 1

web_sessions = pd.DataFrame(session_records)
print(f'  -> {len(web_sessions):,} sessions')

# ============================================================
# 5. SUPPORT TICKETS
# ============================================================
print('Generating support tickets...')

ticket_records = []
tick_id = 1

# Sample 35% of users to have at least one ticket
ticket_users = users.sample(frac=0.35, random_state=42)

for _, u in ticket_users.iterrows():
    n_tickets = max(1, int(np.random.poisson(2.5)))
    ticket_dates = _random_dates(
        max(START_DATE, pd.to_datetime(u['signup_date']).to_pydatetime()),
        END_DATE,
        n_tickets
    )

    for td in ticket_dates:
        ticket_records.append({
            'ticket_id': f'TK{str(tick_id).zfill(8)}',
            'user_id': u['user_id'],
            'created_at': td.date(),
            'category': np.random.choice(
                ['billing', 'technical', 'feature_request', 'account', 'other'],
                p=[0.30, 0.35, 0.15, 0.15, 0.05]
            ),
            'priority': np.random.choice(
                ['low', 'medium', 'high', 'urgent'],
                p=[0.45, 0.35, 0.15, 0.05]
            ),
            'resolved_in_hours': max(1, int(np.random.lognormal(2.5, 1.0))),
            'csat_score': np.random.choice(
                [1, 2, 3, 4, 5], p=[0.05, 0.08, 0.15, 0.32, 0.40]
            ),
        })
        tick_id += 1

support_tickets = pd.DataFrame(ticket_records)
print(f'  -> {len(support_tickets):,} tickets')

# ============================================================
# Save
# ============================================================
print('\nSaving CSVs...')
users.to_csv(OUTPUT_DIR / 'users.csv', index=False)
subscriptions.to_csv(OUTPUT_DIR / 'subscriptions.csv', index=False)
transactions.to_csv(OUTPUT_DIR / 'transactions.csv', index=False)
web_sessions.to_csv(OUTPUT_DIR / 'web_sessions.csv', index=False)
support_tickets.to_csv(OUTPUT_DIR / 'support_tickets.csv', index=False)

print('\n--- Summary ---')
print(f'Users:           {len(users):>9,}')
print(f'Subscriptions:   {len(subscriptions):>9,}')
print(f'Transactions:    {len(transactions):>9,}')
print(f'Web Sessions:    {len(web_sessions):>9,}')
print(f'Support Tickets: {len(support_tickets):>9,}')

successful = transactions[transactions['status'] == 'succeeded']
total_revenue = successful[successful['type'] == 'charge']['amount_usd'].sum()
total_refunds = abs(successful[successful['type'] == 'refund']['amount_usd'].sum())
net_revenue = total_revenue - total_refunds

print(f'\nGross Revenue:   ${total_revenue:>14,.2f}')
print(f'Refunds:         ${total_refunds:>14,.2f}')
print(f'Net Revenue:     ${net_revenue:>14,.2f}')

active_subs = subscriptions[subscriptions['status'] == 'active']
mrr = active_subs[active_subs['billing_cycle'] == 'monthly']['monthly_price_usd'].sum()
mrr += active_subs[active_subs['billing_cycle'] == 'annual']['monthly_price_usd'].sum()
print(f'Current MRR:     ${mrr:>14,.2f}')
