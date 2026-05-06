"""Generate static dashboard previews for the README."""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.analytics.saas_metrics import (clv_by_channel, cohort_nrr,
                                         monthly_mrr, mrr_movements)

IMG_DIR = Path('/home/claude/digital-business-analytics/images')
IMG_DIR.mkdir(exist_ok=True)

sns.set_style('whitegrid')
plt.rcParams.update({
    'figure.dpi': 100, 'savefig.dpi': 150, 'savefig.bbox': 'tight',
    'font.size': 10, 'axes.titleweight': 'bold', 'axes.titlesize': 13,
})


# ============================================================
# 1. MRR trend
# ============================================================
def plot_mrr_trend():
    df = monthly_mrr()
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.plot(df['month'], df['mrr'] / 1000, color='#2563eb', linewidth=2.5, marker='o')
    ax.fill_between(df['month'], df['mrr'] / 1000, alpha=0.2, color='#2563eb')
    ax.set_title('Monthly Recurring Revenue (MRR)')
    ax.set_ylabel('MRR (USD, thousands)')
    ax.set_xlabel('')
    ax.yaxis.set_major_formatter(plt.matplotlib.ticker.StrMethodFormatter('${x:,.0f}K'))
    plt.tight_layout()
    plt.savefig(IMG_DIR / 'mrr_trend.png')
    plt.close()
    print('saved mrr_trend.png')


# ============================================================
# 2. MRR Movements waterfall
# ============================================================
def plot_mrr_movements():
    df = mrr_movements().tail(12)
    fig, ax = plt.subplots(figsize=(12, 6))
    width = 22

    ax.bar(df['month'], df['new'],         width, label='New',         color='#16a34a')
    ax.bar(df['month'], df['expansion'],   width, bottom=df['new'],
           label='Expansion', color='#84cc16')
    ax.bar(df['month'], df['contraction'], width, label='Contraction', color='#f59e0b')
    ax.bar(df['month'], df['churn'],       width, bottom=df['contraction'],
           label='Churn',     color='#dc2626')

    ax2 = ax.twinx()
    ax2.plot(df['month'], df['net_new_mrr'], color='#1f2937',
             linewidth=2.5, marker='o', label='Net New MRR')
    ax2.set_ylabel('Net New MRR (USD)', color='#1f2937')

    ax.set_title('MRR Movements (last 12 months)')
    ax.set_ylabel('Movement (USD)')
    ax.legend(loc='upper left')
    ax2.legend(loc='upper right')
    plt.tight_layout()
    plt.savefig(IMG_DIR / 'mrr_movements.png')
    plt.close()
    print('saved mrr_movements.png')


# ============================================================
# 3. Cohort NRR heatmap
# ============================================================
def plot_cohort_nrr():
    df = cohort_nrr()
    pivot = df.pivot(index='cohort_month', columns='months_since_start', values='nrr_pct')
    pivot = pivot.iloc[-12:, :13]
    pivot.index = pivot.index.strftime('%Y-%m')

    fig, ax = plt.subplots(figsize=(12, 7))
    sns.heatmap(pivot, annot=True, fmt='.0f', cmap='RdYlGn',
                center=100, vmin=60, vmax=140,
                cbar_kws={'label': 'NRR %'}, ax=ax,
                linewidths=0.5, linecolor='white')
    ax.set_title('Net Revenue Retention by Cohort (%)')
    ax.set_xlabel('Months Since Start')
    ax.set_ylabel('Cohort')
    plt.tight_layout()
    plt.savefig(IMG_DIR / 'cohort_nrr.png')
    plt.close()
    print('saved cohort_nrr.png')


# ============================================================
# 4. CLV by channel
# ============================================================
def plot_clv_channel():
    df = clv_by_channel()
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))

    colors = sns.color_palette('Blues_r', len(df))
    axes[0].barh(df['acquisition_channel'], df['avg_clv'], color=colors)
    axes[0].set_title('Average CLV by Acquisition Channel')
    axes[0].set_xlabel('Average CLV (USD)')
    axes[0].invert_yaxis()
    for i, v in enumerate(df['avg_clv']):
        axes[0].text(v + 5, i, f'${v:.0f}', va='center', fontsize=9)

    axes[1].pie(df['total_revenue'], labels=df['acquisition_channel'],
                autopct='%1.1f%%', colors=colors, startangle=90,
                wedgeprops={'edgecolor': 'white', 'linewidth': 2})
    axes[1].set_title('Revenue Share by Channel')

    plt.tight_layout()
    plt.savefig(IMG_DIR / 'clv_by_channel.png')
    plt.close()
    print('saved clv_by_channel.png')


if __name__ == '__main__':
    plot_mrr_trend()
    plot_mrr_movements()
    plot_cohort_nrr()
    plot_clv_channel()
