#!/usr/bin/env python3
"""
Export Sample ETF Data
======================
Exports a slice of real ETF data to a SQLite database for open-source demonstration.

Data Attribution:
- ETF performance and fundamental data provided by QuoteMedia, Inc.
- https://www.quotemedia.com/

Usage:
    # From etf_details directory (requires DB access):
    python opensource/create_sample_db.py

    # Then distribute sample_etf_data.db with the open source package
"""

import os
import sys
import sqlite3

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from etf.db import get_engine
from sqlalchemy import text

# ETFs to export - diverse mix across asset classes
EXPORT_SYMBOLS = [
    'SPY',   # Large Cap Equity - S&P 500
    'QQQ',   # Large Cap Growth - Nasdaq 100
    'VTI',   # Total Stock Market
    'SCHD',  # Dividend Equity
    'AGG',   # US Aggregate Bond
    'TLT',   # Long-Term Treasury
    'GLD',   # Gold
    'VNQ',   # Real Estate
    'VWO',   # Emerging Markets
    'XLE',   # Energy Sector
]

ATTRIBUTION = """
================================================================================
DATA ATTRIBUTION
================================================================================
ETF performance data, expense ratios, AUM, and related fundamental metrics
provided by QuoteMedia, Inc. (https://www.quotemedia.com/)

This sample dataset is provided for educational and demonstration purposes only.
For production use, please obtain data directly from QuoteMedia or other
licensed data providers.

Data snapshot date: See individual record timestamps
================================================================================
"""


def export_sample_data(output_path: str = "sample_etf_data.db"):
    """Export real ETF data to SQLite for open-source distribution."""

    print("=" * 70)
    print("EXPORTING SAMPLE ETF DATA")
    print("=" * 70)
    print(ATTRIBUTION)

    # Connect to source database
    print("[SOURCE] Connecting to production database...")
    engine = get_engine()

    # Fetch data
    symbols_str = ','.join([f"'{s}'" for s in EXPORT_SYMBOLS])

    with engine.connect() as conn:
        result = conn.execute(text(f"""
            SELECT
                symbol,
                etf_name,
                ytd_return,
                one_month_return,
                three_month_return,
                six_month_return,
                one_year_return,
                three_year_return,
                five_year_return,
                expense_ratio,
                net_assets,
                dividend_yield,
                asset_class,
                investment_style
            FROM etfdb_etf_master
            WHERE symbol IN ({symbols_str})
            ORDER BY symbol
        """)).fetchall()

    print(f"[SOURCE] Fetched {len(result)} ETFs")

    # Create SQLite database
    print(f"\n[OUTPUT] Creating SQLite database: {output_path}")

    # Remove existing file
    if os.path.exists(output_path):
        os.remove(output_path)

    conn = sqlite3.connect(output_path)
    cursor = conn.cursor()

    # Create attribution table
    cursor.execute("""
        CREATE TABLE _data_attribution (
            id INTEGER PRIMARY KEY,
            provider TEXT,
            provider_url TEXT,
            attribution_text TEXT,
            export_date TEXT
        )
    """)

    from datetime import datetime
    cursor.execute("""
        INSERT INTO _data_attribution (provider, provider_url, attribution_text, export_date)
        VALUES (?, ?, ?, ?)
    """, (
        'QuoteMedia, Inc.',
        'https://www.quotemedia.com/',
        'ETF performance data, expense ratios, AUM, and related fundamental metrics provided by QuoteMedia, Inc.',
        datetime.now().isoformat()
    ))

    # Create main table
    cursor.execute("""
        CREATE TABLE etf_master (
            symbol TEXT PRIMARY KEY,
            etf_name TEXT,
            ytd_return REAL,
            one_month_return REAL,
            three_month_return REAL,
            six_month_return REAL,
            one_year_return REAL,
            three_year_return REAL,
            five_year_return REAL,
            expense_ratio REAL,
            net_assets REAL,
            dividend_yield REAL,
            asset_class TEXT,
            investment_style TEXT
        )
    """)

    # Insert data (convert Decimals to floats for SQLite)
    from decimal import Decimal
    def convert_row(row):
        return tuple(
            float(v) if isinstance(v, Decimal) else v
            for v in row
        )

    for row in result:
        cursor.execute("""
            INSERT INTO etf_master (
                symbol, etf_name, ytd_return, one_month_return, three_month_return,
                six_month_return, one_year_return, three_year_return, five_year_return,
                expense_ratio, net_assets, dividend_yield, asset_class, investment_style
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, convert_row(row))

    conn.commit()

    # Verify and display
    print("\n[OUTPUT] Exported ETFs:")
    print("-" * 80)
    cursor.execute("""
        SELECT symbol, asset_class, investment_style, ytd_return, expense_ratio, etf_name
        FROM etf_master
        ORDER BY symbol
    """)

    for row in cursor.fetchall():
        symbol, asset_class, style, ytd, expense, name = row
        ytd_str = f"{ytd:>6.1f}%" if ytd else "   N/A"
        exp_str = f"{expense:.2f}%" if expense else "N/A"
        print(f"  {symbol:5s} | {asset_class or 'N/A':12s} | {style or 'N/A':20s} | YTD: {ytd_str} | Exp: {exp_str}")

    conn.close()

    print("\n" + "=" * 70)
    print(f"[SUCCESS] Database created: {output_path}")
    print("=" * 70)
    print("\nTo run the scoring algorithm:")
    print(f"  python etf_scoring_algorithm.py --db {output_path}")
    print()


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Export sample ETF data with QuoteMedia attribution')
    parser.add_argument('--output', default='sample_etf_data.db',
                        help='Output database file (default: sample_etf_data.db)')
    args = parser.parse_args()

    export_sample_data(args.output)


if __name__ == "__main__":
    main()
