#!/usr/bin/env python3
"""
ETF Scoring Algorithm (Open Source)
====================================
Computes Buy Score, Momentum Score, and Value Score for ETFs.

Scores are designed for actionable trading signals:
- Buy Score: "Should I buy this ETF now?" (value + momentum + efficiency)
- Momentum Score: "Is this ETF trending up?" (pure trend following)
- Value Score: "Is this ETF undervalued?" (contrarian mean reversion)

Key Features:
- Asset-class specific benchmarks (SPY for equity, AGG for bonds, etc.)
- Dynamic YTD annualization based on current month
- Asset-class relative track record thresholds
- Asset-class relative AUM thresholds
- Leveraged/inverse ETF detection and penalty

Usage:
    python etf_scoring_algorithm.py --db path/to/etf_data.db

License: MIT
"""

import argparse
import json
import sqlite3
from datetime import datetime
from typing import Optional, Dict, List, Tuple, Any

# =============================================================================
# CONFIGURATION - Asset Class Benchmarks & Thresholds
# =============================================================================

# Asset-class specific benchmarks
ASSET_CLASS_BENCHMARKS = {
    'Equity': 'SPY',           # S&P 500
    'Bond': 'AGG',             # US Aggregate Bond
    'Fixed Income': 'AGG',     # US Aggregate Bond
    'Commodity': 'DJP',        # Bloomberg Commodity Index
    'Commodities': 'DJP',      # Bloomberg Commodity Index
    'Real Estate': 'VNQ',      # Vanguard Real Estate
    'Currency': 'UUP',         # US Dollar Index
    'Alternatives': 'SPY',     # Default to SPY
    'Multi-Asset': 'SPY',      # Default to SPY
}

# Asset-class specific track record thresholds (3Y annualized)
# Format: {asset_class: (excellent, good, fair, poor)}
TRACK_RECORD_THRESHOLDS = {
    'Equity': (15, 10, 5, 0),         # Stocks: higher expectations
    'Bond': (5, 3, 2, 0),             # Bonds: lower but stable
    'Fixed Income': (5, 3, 2, 0),     # Bonds: lower but stable
    'Commodity': (10, 5, 2, -5),      # Commodities: volatile
    'Commodities': (10, 5, 2, -5),    # Commodities: volatile
    'Real Estate': (12, 8, 4, 0),     # REITs: between stocks/bonds
    'Currency': (5, 2, 0, -3),        # FX: low returns expected
    'Alternatives': (10, 6, 3, 0),    # Alts: moderate expectations
    'Multi-Asset': (10, 7, 4, 0),     # Balanced: moderate
}

# Asset-class specific AUM thresholds (in billions USD)
# Format: {asset_class: (huge, large, medium, small)}
AUM_THRESHOLDS = {
    'Equity': (10, 1, 0.5, 0.1),          # Equity: larger typical AUM
    'Bond': (5, 0.5, 0.2, 0.05),          # Bonds: smaller typical AUM
    'Fixed Income': (5, 0.5, 0.2, 0.05),  # Bonds: smaller typical AUM
    'Commodity': (2, 0.5, 0.1, 0.05),     # Commodities: smaller funds
    'Commodities': (2, 0.5, 0.1, 0.05),   # Commodities: smaller funds
    'Real Estate': (5, 1, 0.3, 0.1),      # REITs: moderate
    'Currency': (1, 0.3, 0.1, 0.03),      # FX: typically small
    'Alternatives': (2, 0.5, 0.2, 0.05),  # Alts: typically small
    'Multi-Asset': (5, 1, 0.3, 0.1),      # Balanced: moderate
}

# Default thresholds for unknown asset classes
DEFAULT_TRACK_RECORD = (12, 8, 4, 0)
DEFAULT_AUM = (10, 1, 0.5, 0.1)


# =============================================================================
# ETF SCORER CLASS
# =============================================================================

class ETFScorer:
    """
    Computes Buy, Momentum, and Value scores for ETFs.

    The scorer uses a SQLite database with the following expected schema:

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
    );
    """

    def __init__(self, db_path: str):
        """
        Initialize the scorer with a SQLite database path.

        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = db_path
        self.category_stats: Dict[str, Dict] = {}
        self.percentiles: Dict[str, Dict[str, float]] = {}
        self.benchmarks: Dict[str, Dict[str, float]] = {}
        self.leveraged_inverse: set = set()

    def _get_connection(self) -> sqlite3.Connection:
        """Get a database connection with row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _safe_float(self, val: Any) -> Optional[float]:
        """Convert any value to float safely, handling None and invalid values."""
        if val is None:
            return None
        try:
            f = float(val)
            if f != f or f == float('inf') or f == float('-inf'):  # NaN or Inf
                return None
            return f
        except (ValueError, TypeError):
            return None

    def _get_ytd_annualization_factor(self) -> float:
        """
        Calculate YTD annualization factor based on current month.

        Returns:
            Annualization factor (e.g., 2.0 in July means YTD * 2 ≈ annual)
        """
        current_month = datetime.now().month
        months_elapsed = max(1, current_month - 1)
        return 12 / months_elapsed

    def _get_benchmark_for_etf(self, asset_class: Optional[str]) -> Dict[str, Optional[float]]:
        """Get the appropriate benchmark data for an ETF's asset class."""
        benchmark_symbol = ASSET_CLASS_BENCHMARKS.get(asset_class or '', 'SPY')
        return self.benchmarks.get(benchmark_symbol, self.benchmarks.get('SPY', {}))

    # =========================================================================
    # DATA LOADING
    # =========================================================================

    def load_benchmarks(self) -> None:
        """Load benchmark ETF data for all asset classes."""
        print("\n[BENCHMARKS] Loading asset-class benchmarks...")

        benchmark_symbols = list(set(ASSET_CLASS_BENCHMARKS.values()))
        placeholders = ','.join(['?' for _ in benchmark_symbols])

        with self._get_connection() as conn:
            cursor = conn.execute(f"""
                SELECT symbol, ytd_return, one_year_return, three_year_return
                FROM etf_master
                WHERE symbol IN ({placeholders})
            """, benchmark_symbols)

            for row in cursor:
                self.benchmarks[row['symbol']] = {
                    'ytd': self._safe_float(row['ytd_return']),
                    'one_year': self._safe_float(row['one_year_return']),
                    'three_year': self._safe_float(row['three_year_return'])
                }
                ytd = self.benchmarks[row['symbol']]['ytd']
                if ytd is not None:
                    print(f"  {row['symbol']}: YTD {ytd:.2f}%")

        # Set defaults for missing benchmarks
        default_benchmarks = {'ytd': 10.0, 'one_year': 12.0, 'three_year': 8.0}
        for symbol in benchmark_symbols:
            if symbol not in self.benchmarks:
                print(f"  [WARN] {symbol} not found, using defaults")
                self.benchmarks[symbol] = default_benchmarks.copy()

        print(f"  Loaded {len(self.benchmarks)} benchmarks")

    def load_leveraged_inverse_etfs(self) -> None:
        """Identify leveraged and inverse ETFs for special handling."""
        print("\n[LEVERAGED/INVERSE] Identifying special ETFs...")

        with self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT symbol, etf_name
                FROM etf_master
                WHERE LOWER(etf_name) LIKE '%2x%'
                   OR LOWER(etf_name) LIKE '%3x%'
                   OR LOWER(etf_name) LIKE '%-2x%'
                   OR LOWER(etf_name) LIKE '%-3x%'
                   OR LOWER(etf_name) LIKE '%ultra%'
                   OR LOWER(etf_name) LIKE '%inverse%'
                   OR LOWER(etf_name) LIKE '%short%'
                   OR LOWER(etf_name) LIKE '%bear%'
                   OR LOWER(etf_name) LIKE '%leveraged%'
            """)

            for row in cursor:
                self.leveraged_inverse.add(row['symbol'])

        print(f"  Found {len(self.leveraged_inverse)} leveraged/inverse ETFs")

    def compute_category_stats(self) -> None:
        """Compute average stats per category for peer comparison."""
        print("\n[CATEGORIES] Computing category averages...")

        with self._get_connection() as conn:
            # By asset class
            cursor = conn.execute("""
                SELECT
                    asset_class,
                    AVG(ytd_return) as avg_ytd,
                    AVG(one_year_return) as avg_1y,
                    AVG(expense_ratio) as avg_expense,
                    COUNT(*) as count
                FROM etf_master
                WHERE asset_class IS NOT NULL AND asset_class != ''
                GROUP BY asset_class
            """)

            for row in cursor:
                self.category_stats[f"asset:{row['asset_class']}"] = {
                    'avg_ytd': self._safe_float(row['avg_ytd']),
                    'avg_1y': self._safe_float(row['avg_1y']),
                    'avg_expense': self._safe_float(row['avg_expense']),
                    'count': row['count']
                }

            # By investment style
            cursor = conn.execute("""
                SELECT
                    investment_style,
                    AVG(ytd_return) as avg_ytd,
                    AVG(one_year_return) as avg_1y,
                    AVG(expense_ratio) as avg_expense,
                    COUNT(*) as count
                FROM etf_master
                WHERE investment_style IS NOT NULL AND investment_style != ''
                GROUP BY investment_style
            """)

            for row in cursor:
                self.category_stats[f"style:{row['investment_style']}"] = {
                    'avg_ytd': self._safe_float(row['avg_ytd']),
                    'avg_1y': self._safe_float(row['avg_1y']),
                    'avg_expense': self._safe_float(row['avg_expense']),
                    'count': row['count']
                }

        print(f"  Computed stats for {len(self.category_stats)} categories")

    def compute_percentiles(self) -> None:
        """Compute percentile ranks for all ETFs."""
        print("\n[PERCENTILES] Computing percentile ranks...")

        with self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT
                    symbol,
                    ytd_return,
                    one_year_return,
                    three_year_return,
                    expense_ratio,
                    net_assets,
                    dividend_yield,
                    asset_class,
                    investment_style
                FROM etf_master
                ORDER BY symbol
            """)

            etfs = []
            for row in cursor:
                etfs.append({
                    'symbol': row['symbol'],
                    'ytd': self._safe_float(row['ytd_return']),
                    'one_year': self._safe_float(row['one_year_return']),
                    'three_year': self._safe_float(row['three_year_return']),
                    'expense': self._safe_float(row['expense_ratio']),
                    'aum': self._safe_float(row['net_assets']),
                    'yield': self._safe_float(row['dividend_yield']),
                    'asset_class': row['asset_class'],
                    'style': row['investment_style']
                })

        def compute_percentile_ranks(etf_list: List[Dict], field: str,
                                      higher_is_better: bool = True) -> Dict[str, float]:
            """Compute percentile rank (0-100) for each ETF."""
            valid = [(e['symbol'], e[field]) for e in etf_list if e[field] is not None]
            if not valid:
                return {}

            valid.sort(key=lambda x: x[1], reverse=higher_is_better)

            ranks = {}
            n = len(valid)
            for i, (symbol, val) in enumerate(valid):
                ranks[symbol] = ((n - i - 1) / (n - 1)) * 100 if n > 1 else 50

            return ranks

        self.percentiles['ytd'] = compute_percentile_ranks(etfs, 'ytd', higher_is_better=True)
        self.percentiles['one_year'] = compute_percentile_ranks(etfs, 'one_year', higher_is_better=True)
        self.percentiles['three_year'] = compute_percentile_ranks(etfs, 'three_year', higher_is_better=True)
        self.percentiles['expense'] = compute_percentile_ranks(etfs, 'expense', higher_is_better=False)
        self.percentiles['aum'] = compute_percentile_ranks(etfs, 'aum', higher_is_better=True)

        # Within-category percentiles for style
        style_groups: Dict[str, List[Dict]] = {}
        for e in etfs:
            if e['style']:
                if e['style'] not in style_groups:
                    style_groups[e['style']] = []
                style_groups[e['style']].append(e)

        self.percentiles['ytd_in_style'] = {}
        self.percentiles['expense_in_style'] = {}

        for style, group in style_groups.items():
            ytd_ranks = compute_percentile_ranks(group, 'ytd', higher_is_better=True)
            expense_ranks = compute_percentile_ranks(group, 'expense', higher_is_better=False)
            self.percentiles['ytd_in_style'].update(ytd_ranks)
            self.percentiles['expense_in_style'].update(expense_ranks)

        print(f"  Computed percentiles for {len(etfs)} ETFs")

    # =========================================================================
    # SCORE CALCULATIONS
    # =========================================================================

    def calc_buy_score(self, etf: Dict) -> Optional[float]:
        """
        Calculate Buy Score (0-100): "Should I buy this ETF now?"

        Components:
        - Category Outperformance (35%): YTD vs style average
        - Cost Advantage (25%): Expense vs style average
        - Momentum Strength (25%): Acceleration signals
        - Liquidity (15%): AUM-based

        Minimum Requirements:
        - Must have YTD return
        - Must have expense ratio

        Args:
            etf: Dictionary with ETF data

        Returns:
            Buy score (0-100) or None if insufficient data
        """
        symbol = etf['symbol']

        # Require minimum data
        if etf.get('ytd_return') is None or etf.get('expense_ratio') is None:
            return None

        scores = []
        weights = []

        # 1. Category Outperformance (35%)
        style_key = f"style:{etf.get('investment_style')}"
        if style_key in self.category_stats and etf.get('ytd_return') is not None:
            cat_avg = self.category_stats[style_key]['avg_ytd']
            if cat_avg is not None:
                ytd = self._safe_float(etf['ytd_return'])
                if ytd is not None:
                    diff = ytd - cat_avg
                    # +20% above avg = 100, at avg = 60, -20% below = 20
                    outperform_score = min(100, max(0, 60 + diff * 2))
                    scores.append(outperform_score)
                    weights.append(0.35)

        # 2. Cost Advantage (25%)
        if style_key in self.category_stats and etf.get('expense_ratio') is not None:
            cat_avg_exp = self.category_stats[style_key]['avg_expense']
            if cat_avg_exp is not None and cat_avg_exp > 0:
                expense = self._safe_float(etf['expense_ratio'])
                if expense is not None:
                    ratio = expense / cat_avg_exp
                    # 50% cheaper = 100, same = 60, 50% more expensive = 20
                    cost_score = min(100, max(0, 100 - ratio * 40))
                    scores.append(cost_score)
                    weights.append(0.25)

        # 3. Momentum Strength (25%)
        ytd = self._safe_float(etf.get('ytd_return'))
        one_y = self._safe_float(etf.get('one_year_return'))
        three_y = self._safe_float(etf.get('three_year_return'))
        asset_class = etf.get('asset_class')

        if ytd is not None and one_y is not None:
            ytd_ann_factor = self._get_ytd_annualization_factor()
            ytd_ann = ytd * ytd_ann_factor if ytd else 0

            momentum_signals = 0

            # Signal 1: YTD beating 1Y (recent acceleration)
            if ytd_ann > one_y:
                momentum_signals += 1

            # Signal 2: 1Y beating 3Y (sustained acceleration)
            if three_y is not None and one_y > three_y:
                momentum_signals += 1

            # Signal 3: Beating asset-class benchmark
            benchmark = self._get_benchmark_for_etf(asset_class)
            if benchmark.get('ytd') and ytd > benchmark['ytd']:
                momentum_signals += 1

            momentum_score = {0: 30, 1: 55, 2: 75, 3: 100}.get(momentum_signals, 50)
            scores.append(momentum_score)
            weights.append(0.25)

        # 4. Liquidity (15%)
        aum = self._safe_float(etf.get('net_assets'))
        if aum is not None:
            thresholds = AUM_THRESHOLDS.get(asset_class, DEFAULT_AUM)
            huge, large, medium, small = [t * 1_000_000_000 for t in thresholds]

            if aum >= huge:
                liquidity_score = 100
            elif aum >= large:
                liquidity_score = 85
            elif aum >= medium:
                liquidity_score = 70
            elif aum >= small:
                liquidity_score = 55
            else:
                liquidity_score = 40
            scores.append(liquidity_score)
            weights.append(0.15)

        if not scores:
            return None

        total_weight = sum(weights)
        if total_weight == 0:
            return None

        buy_score = sum(s * w for s, w in zip(scores, weights)) / total_weight

        # Penalty for leveraged/inverse ETFs
        if symbol in self.leveraged_inverse:
            buy_score = buy_score * 0.85

        return round(buy_score, 1)

    def calc_momentum_score(self, etf: Dict) -> Optional[float]:
        """
        Calculate Momentum Score (0-100): "Is this ETF in an uptrend?"

        Components:
        - Recent Momentum (40%): YTD percentile
        - Medium-term Momentum (30%): 1Y percentile
        - Trend Acceleration (20%): Recent vs medium-term spread
        - Relative Strength (10%): vs asset-class benchmark

        Minimum Requirements:
        - Must have at least YTD or 3M return

        Args:
            etf: Dictionary with ETF data

        Returns:
            Momentum score (0-100) or None if insufficient data
        """
        symbol = etf['symbol']
        asset_class = etf.get('asset_class')

        ytd = self._safe_float(etf.get('ytd_return'))
        three_m = self._safe_float(etf.get('three_month_return'))

        if ytd is None and three_m is None:
            return None

        scores = []
        weights = []

        # 1. Short-term Momentum (40%)
        if symbol in self.percentiles.get('ytd', {}):
            scores.append(self.percentiles['ytd'][symbol])
            weights.append(0.40)

        # 2. Medium-term Momentum (30%)
        if symbol in self.percentiles.get('one_year', {}):
            scores.append(self.percentiles['one_year'][symbol])
            weights.append(0.30)

        # 3. Trend Acceleration (20%)
        one_y = self._safe_float(etf.get('one_year_return'))

        if ytd is not None and one_y is not None:
            ytd_ann_factor = self._get_ytd_annualization_factor()
            ytd_ann = ytd * ytd_ann_factor
            spread = ytd_ann - one_y
            # +20 spread = 100, 0 = 50, -20 = 0
            accel_score = min(100, max(0, 50 + spread * 2.5))
            scores.append(accel_score)
            weights.append(0.20)

        # 4. Relative Strength vs benchmark (10%)
        benchmark = self._get_benchmark_for_etf(asset_class)
        if ytd is not None and benchmark.get('ytd'):
            diff = ytd - benchmark['ytd']
            # +20% vs benchmark = 100, 0 = 50, -20% = 0
            rel_score = min(100, max(0, 50 + diff * 2.5))
            scores.append(rel_score)
            weights.append(0.10)

        if not scores:
            return None

        total_weight = sum(weights)
        if total_weight == 0:
            return None

        momentum_score = sum(s * w for s, w in zip(scores, weights)) / total_weight
        return round(momentum_score, 1)

    def calc_value_score(self, etf: Dict) -> Optional[float]:
        """
        Calculate Value Score (0-100): "Is this ETF undervalued (contrarian)?"

        Concept: Find ETFs that are temporarily out of favor but fundamentally solid

        Components:
        - Recent Underperformance (30%): YTD in bottom half (INVERTED - lower = better)
        - Strong Track Record (30%): 3Y/5Y returns solid (asset-class relative)
        - Cost Advantage (25%): Lower expense than peers
        - Size/Stability (15%): Large enough to be stable

        Minimum Requirements:
        - Must have YTD return
        - Must have 3Y or 5Y return (need track record)
        - Must have expense ratio

        Args:
            etf: Dictionary with ETF data

        Returns:
            Value score (0-100) or None if insufficient data
        """
        symbol = etf['symbol']
        asset_class = etf.get('asset_class')

        # Skip leveraged/inverse ETFs
        if symbol in self.leveraged_inverse:
            return None

        ytd = self._safe_float(etf.get('ytd_return'))
        three_y = self._safe_float(etf.get('three_year_return'))
        five_y = self._safe_float(etf.get('five_year_return'))
        expense = self._safe_float(etf.get('expense_ratio'))

        if ytd is None or expense is None:
            return None
        if three_y is None and five_y is None:
            return None

        scores = []
        weights = []

        # 1. Recent Underperformance - INVERTED (30%)
        if symbol in self.percentiles.get('ytd_in_style', {}):
            ytd_pct = self.percentiles['ytd_in_style'][symbol]
            # Bottom performers get HIGH value scores
            underperform_score = 100 - ytd_pct * 0.8
            scores.append(max(20, underperform_score))
            weights.append(0.30)

        # 2. Strong Track Record (30%)
        thresholds = TRACK_RECORD_THRESHOLDS.get(asset_class, DEFAULT_TRACK_RECORD)
        excellent, good, fair, poor = thresholds

        track_record = None
        if three_y is not None:
            if three_y >= excellent:
                track_record = 100
            elif three_y >= good:
                track_record = 75
            elif three_y >= fair:
                track_record = 55
            elif three_y >= poor:
                track_record = 35
            else:
                track_record = 15
        elif five_y is not None:
            if five_y >= excellent * 0.8:
                track_record = 100
            elif five_y >= good * 0.8:
                track_record = 75
            elif five_y >= fair * 0.8:
                track_record = 55
            else:
                track_record = 30

        if track_record:
            scores.append(track_record)
            weights.append(0.30)

        # 3. Cost Advantage (25%)
        if symbol in self.percentiles.get('expense_in_style', {}):
            exp_pct = self.percentiles['expense_in_style'][symbol]
            scores.append(exp_pct)
            weights.append(0.25)

        # 4. Size/Stability (15%)
        aum = self._safe_float(etf.get('net_assets'))
        if aum is not None:
            aum_thresholds = AUM_THRESHOLDS.get(asset_class, DEFAULT_AUM)
            huge, large, medium, small = [t * 1_000_000_000 for t in aum_thresholds]

            if aum >= huge:
                size_score = 100
            elif aum >= large:
                size_score = 85
            elif aum >= medium:
                size_score = 70
            elif aum >= small:
                size_score = 50
            else:
                size_score = 30
            scores.append(size_score)
            weights.append(0.15)

        if not scores:
            return None

        total_weight = sum(weights)
        if total_weight == 0:
            return None

        value_score = sum(s * w for s, w in zip(scores, weights)) / total_weight
        return round(value_score, 1)

    # =========================================================================
    # MAIN EXECUTION
    # =========================================================================

    def compute_all_scores(self) -> Dict[str, Dict[str, Optional[float]]]:
        """
        Compute scores for all ETFs in the database.

        Returns:
            Dictionary mapping symbol -> {buy_score, momentum_score, value_score}
        """
        print("\n[SCORING] Computing scores for all ETFs...")

        with self._get_connection() as conn:
            cursor = conn.execute("""
                SELECT
                    symbol, etf_name,
                    ytd_return, one_month_return, three_month_return, six_month_return,
                    one_year_return, three_year_return, five_year_return,
                    expense_ratio, net_assets, dividend_yield,
                    asset_class, investment_style
                FROM etf_master
                ORDER BY symbol
            """)

            rows = cursor.fetchall()

        scores = {}
        scored = 0
        skipped = 0

        for row in rows:
            etf = {
                'symbol': row['symbol'],
                'name': row['etf_name'],
                'ytd_return': row['ytd_return'],
                'one_month_return': row['one_month_return'],
                'three_month_return': row['three_month_return'],
                'six_month_return': row['six_month_return'],
                'one_year_return': row['one_year_return'],
                'three_year_return': row['three_year_return'],
                'five_year_return': row['five_year_return'],
                'expense_ratio': row['expense_ratio'],
                'net_assets': row['net_assets'],
                'dividend_yield': row['dividend_yield'],
                'asset_class': row['asset_class'],
                'investment_style': row['investment_style']
            }

            buy = self.calc_buy_score(etf)
            momentum = self.calc_momentum_score(etf)
            value = self.calc_value_score(etf)

            if buy is not None or momentum is not None or value is not None:
                scores[row['symbol']] = {
                    'buy_score': buy,
                    'momentum_score': momentum,
                    'value_score': value
                }
                scored += 1
            else:
                skipped += 1

        print(f"  Scored: {scored} ETFs")
        print(f"  Skipped (insufficient data): {skipped} ETFs")

        return scores

    def run(self) -> Dict[str, Dict[str, Optional[float]]]:
        """
        Run the full scoring pipeline.

        Returns:
            Dictionary of all scores
        """
        print("=" * 70)
        print("ETF SCORING ALGORITHM")
        print("=" * 70)

        self.load_benchmarks()
        self.load_leveraged_inverse_etfs()
        self.compute_category_stats()
        self.compute_percentiles()

        scores = self.compute_all_scores()

        print("\n" + "=" * 70)
        print(f"[COMPLETE] Scored {len(scores)} ETFs")
        print("=" * 70)

        return scores


# =============================================================================
# CLI INTERFACE
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='ETF Scoring Algorithm - Compute Buy, Momentum, and Value scores'
    )
    parser.add_argument(
        '--db',
        required=True,
        help='Path to SQLite database file'
    )
    parser.add_argument(
        '--output',
        help='Output JSON file for scores (optional)'
    )
    parser.add_argument(
        '--symbol',
        help='Score a single ETF symbol (optional)'
    )

    args = parser.parse_args()

    scorer = ETFScorer(args.db)
    scores = scorer.run()

    # If single symbol requested, print it
    if args.symbol:
        symbol = args.symbol.upper()
        if symbol in scores:
            print(f"\n{symbol} Scores:")
            print(f"  Buy Score:      {scores[symbol]['buy_score']}")
            print(f"  Momentum Score: {scores[symbol]['momentum_score']}")
            print(f"  Value Score:    {scores[symbol]['value_score']}")
        else:
            print(f"\n{symbol} not found or has insufficient data")

    # Save to JSON if requested
    if args.output:
        with open(args.output, 'w') as f:
            json.dump(scores, f, indent=2)
        print(f"\nScores saved to {args.output}")

    # Print sample scores
    print("\nSample Scores:")
    print("-" * 60)
    for symbol in ['SPY', 'QQQ', 'VTI', 'AGG', 'GLD']:
        if symbol in scores:
            s = scores[symbol]
            buy = s['buy_score'] or 'N/A'
            mom = s['momentum_score'] or 'N/A'
            val = s['value_score'] or 'N/A'
            print(f"  {symbol:6s} Buy: {str(buy):>5s} | Momentum: {str(mom):>5s} | Value: {str(val):>5s}")

    return 0


if __name__ == "__main__":
    exit(main())
