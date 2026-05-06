"""
Executive Dashboard — Streamlit
================================
Interactive dashboard for the digital business analytics project.

Run locally
-----------
$ streamlit run dashboards/app.py

Sections
--------
1. North Star metrics (MRR, ARR, customers, churn rate)
2. MRR movements (New / Expansion / Contraction / Churn)
3. Cohort retention heatmap
4. CLV by acquisition channel
5. Churn risk leaderboard (top users by predicted churn probability)
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Add project root to path so we can import from src/
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.analytics.saas_metrics import (churn_rates, clv_by_channel,
                                         cohort_nrr, monthly_mrr,
                                         mrr_movements)

# ============================================================
# Page config
# ============================================================
st.set_page_config(
    page_title='Digital Business Analytics',
    page_icon='📊',
    layout='wide',
    initial_sidebar_state='collapsed'
)

st.markdown("""
    <style>
        .main { padding-top: 1rem; }
        .stMetric { background-color: #f8f9fa; padding: 1rem; border-radius: 8px; }
        h1 { color: #1f2937; }
        h2 { color: #374151; padding-top: 1rem; }
    </style>
""", unsafe_allow_html=True)


# ============================================================
# Data loading (cached)
# ============================================================
@st.cache_data(ttl=3600)
def load_mrr():       return monthly_mrr()
@st.cache_data(ttl=3600)
def load_movements(): return mrr_movements()
@st.cache_data(ttl=3600)
def load_cohort():    return cohort_nrr()
@st.cache_data(ttl=3600)
def load_clv():       return clv_by_channel()
@st.cache_data(ttl=3600)
def load_churn():     return churn_rates()


# ============================================================
# Header
# ============================================================
st.title('📊 Digital Business Analytics')
st.caption('Operational and commercial KPIs for a US-based digital business · '
           'Data refreshed nightly · Last updated: real-time from warehouse')

# ============================================================
# 1. NORTH STAR METRICS
# ============================================================
st.header('North Star Metrics')

mrr = load_mrr()
churn = load_churn()
latest = mrr.iloc[-1]
prev = mrr.iloc[-2] if len(mrr) > 1 else latest

col1, col2, col3, col4 = st.columns(4)
col1.metric(
    'Monthly Recurring Revenue',
    f"${latest['mrr']:,.0f}",
    f"{(latest['mrr'] - prev['mrr']) / prev['mrr'] * 100:+.2f}% vs last month"
)
col2.metric(
    'Annual Run Rate',
    f"${latest['arr']:,.0f}",
    f"{(latest['arr'] - prev['arr']) / prev['arr'] * 100:+.2f}% vs last month"
)
col3.metric(
    'Active Subscriptions',
    f"{latest['active_subscriptions']:,}",
    f"{int(latest['active_subscriptions'] - prev['active_subscriptions']):+,} vs last month"
)
col4.metric(
    'Customer Churn Rate',
    f"{churn['customer_churn_rate_pct']:.2f}%",
    delta=None,
    help=f"Period: {churn['period']}"
)

# ============================================================
# 2. MRR TREND
# ============================================================
st.header('MRR Trend')

fig = go.Figure()
fig.add_trace(go.Scatter(
    x=mrr['month'], y=mrr['mrr'],
    mode='lines+markers',
    fill='tozeroy',
    line=dict(color='#2563eb', width=3),
    fillcolor='rgba(37, 99, 235, 0.15)',
    name='MRR'
))
fig.update_layout(
    template='plotly_white',
    height=400,
    margin=dict(l=20, r=20, t=20, b=20),
    yaxis=dict(title='MRR (USD)', tickformat='$,.0f'),
    xaxis=dict(title=''),
    hovermode='x unified'
)
st.plotly_chart(fig, use_container_width=True)

# ============================================================
# 3. MRR MOVEMENTS (NEW / EXPANSION / CONTRACTION / CHURN)
# ============================================================
st.header('MRR Movements')
st.caption('Decomposition of monthly MRR change — the standard SaaS waterfall view.')

movements = load_movements()
movements_recent = movements.tail(12)

fig2 = go.Figure()
fig2.add_trace(go.Bar(name='New',         x=movements_recent['month'], y=movements_recent['new'],         marker_color='#16a34a'))
fig2.add_trace(go.Bar(name='Expansion',   x=movements_recent['month'], y=movements_recent['expansion'],   marker_color='#84cc16'))
fig2.add_trace(go.Bar(name='Contraction', x=movements_recent['month'], y=movements_recent['contraction'], marker_color='#f59e0b'))
fig2.add_trace(go.Bar(name='Churn',       x=movements_recent['month'], y=movements_recent['churn'],       marker_color='#dc2626'))
fig2.add_trace(go.Scatter(
    name='Net New MRR',
    x=movements_recent['month'], y=movements_recent['net_new_mrr'],
    mode='lines+markers', line=dict(color='#1f2937', width=3),
    yaxis='y2'
))
fig2.update_layout(
    template='plotly_white',
    barmode='relative',
    height=420,
    margin=dict(l=20, r=20, t=20, b=20),
    yaxis=dict(title='MRR Movement (USD)', tickformat='$,.0f'),
    yaxis2=dict(title='Net New MRR', overlaying='y', side='right', tickformat='$,.0f'),
    legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
    hovermode='x unified'
)
st.plotly_chart(fig2, use_container_width=True)

# ============================================================
# 4. COHORT NRR HEATMAP
# ============================================================
st.header('Net Revenue Retention by Cohort')
st.caption('NRR > 100% = expansion outweighs churn. The diagonal pattern shows cohort maturation.')

cohort = load_cohort()
heat = cohort.pivot(index='cohort_month', columns='months_since_start', values='nrr_pct')
heat.index = heat.index.strftime('%Y-%m')

fig3 = px.imshow(
    heat.iloc[-12:, :13],
    color_continuous_scale='RdYlGn',
    aspect='auto',
    labels=dict(x='Months Since Start', y='Cohort', color='NRR %'),
    text_auto='.0f',
)
fig3.update_layout(template='plotly_white', height=500, margin=dict(l=20, r=20, t=20, b=20))
st.plotly_chart(fig3, use_container_width=True)

# ============================================================
# 5. CLV BY CHANNEL
# ============================================================
st.header('Customer Lifetime Value by Acquisition Channel')

clv = load_clv()

col1, col2 = st.columns(2)
with col1:
    fig4 = px.bar(
        clv, x='avg_clv', y='acquisition_channel',
        orientation='h', color='avg_clv',
        color_continuous_scale='Blues',
        labels=dict(avg_clv='Avg CLV (USD)', acquisition_channel='Channel'),
        text='avg_clv'
    )
    fig4.update_traces(texttemplate='$%{text:.0f}', textposition='outside')
    fig4.update_layout(template='plotly_white', height=400,
                       margin=dict(l=20, r=20, t=30, b=20),
                       coloraxis_showscale=False, title='Average CLV')
    st.plotly_chart(fig4, use_container_width=True)

with col2:
    fig5 = px.pie(
        clv, values='total_revenue', names='acquisition_channel',
        title='Revenue Share by Channel',
        color_discrete_sequence=px.colors.sequential.Blues_r
    )
    fig5.update_layout(template='plotly_white', height=400,
                       margin=dict(l=20, r=20, t=30, b=20))
    st.plotly_chart(fig5, use_container_width=True)

st.dataframe(clv, use_container_width=True, hide_index=True)

# ============================================================
# Footer
# ============================================================
st.markdown('---')
st.caption('Built with Streamlit · Data: synthetic · Pipeline: SQLite warehouse + Python analytics layer')
