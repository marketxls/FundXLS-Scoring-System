# ETF Scoring Algorithm

An open-source ETF scoring system that computes **Buy Score**, **Momentum Score**, and **Value Score** for exchange-traded funds.

## Scores

| Score | Question | Strategy |
|-------|----------|----------|
| **Buy Score** | "Should I buy this ETF now?" | Value + Momentum + Efficiency |
| **Momentum Score** | "Is this ETF trending up?" | Pure trend following |
| **Value Score** | "Is this ETF undervalued?" | Contrarian mean reversion |

## Quick Start

```bash
# Run scoring on sample data
python etf_scoring_algorithm.py --db sample_etf_data.db

# Score a specific ETF
python etf_scoring_algorithm.py --db sample_etf_data.db --symbol SPY

# Export scores to JSON
python etf_scoring_algorithm.py --db sample_etf_data.db --output scores.json
```

## Files

| File | Description |
|------|-------------|
| `etf_scoring_algorithm.py` | Main scoring algorithm (no external dependencies beyond sqlite3) |
| `sample_etf_data.db` | Sample SQLite database with 10 ETFs |
| `create_sample_db.py` | Script used to generate sample data (requires production DB access) |

## Database Schema

The algorithm expects a SQLite database with this schema:

```sql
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
    net_assets REAL,           -- AUM in dollars
    dividend_yield REAL,
    asset_class TEXT,          -- Equity, Bond, Commodity, etc.
    investment_style TEXT      -- Large Cap Growth, etc.
);
```

## Scoring Methodology

### Buy Score (0-100)

**Minimum Requirements:** YTD return + expense ratio

| Component | Weight | Formula |
|-----------|--------|---------|
| Category Outperformance | 35% | `60 + (YTD - StyleAvgYTD) * 2` |
| Cost Advantage | 25% | `100 - (Expense / StyleAvgExpense) * 40` |
| Momentum Strength | 25% | 3 binary signals → {30, 55, 75, 100} |
| Liquidity | 15% | AUM thresholds (asset-class specific) |

**Leveraged/inverse ETFs:** Score reduced by 15%

### Momentum Score (0-100)

**Minimum Requirements:** YTD or 3M return

| Component | Weight | Formula |
|-----------|--------|---------|
| Short-term Momentum | 40% | YTD percentile rank |
| Medium-term Momentum | 30% | 1Y percentile rank |
| Trend Acceleration | 20% | `50 + (YTD_annualized - 1Y) * 2.5` |
| Relative Strength | 10% | `50 + (YTD - BenchmarkYTD) * 2.5` |

### Value Score (0-100)

**Minimum Requirements:** YTD + expense ratio + (3Y or 5Y return)

| Component | Weight | Formula |
|-----------|--------|---------|
| Recent Underperformance | 30% | `100 - YTD_percentile * 0.8` (inverted!) |
| Strong Track Record | 30% | 3Y return vs asset-class thresholds |
| Cost Advantage | 25% | Expense percentile within style |
| Size/Stability | 15% | AUM thresholds |

**Note:** Leveraged/inverse ETFs are excluded from Value scoring.

## Asset-Class Benchmarks

| Asset Class | Benchmark |
|-------------|-----------|
| Equity | SPY (S&P 500) |
| Bond / Fixed Income | AGG (US Aggregate Bond) |
| Commodity | DJP (Bloomberg Commodity) |
| Real Estate | VNQ (Vanguard Real Estate) |
| Currency | UUP (US Dollar Index) |

## Data Attribution

ETF performance data, expense ratios, AUM, and related fundamental metrics in the sample database provided by **[QuoteMedia, Inc.](https://www.quotemedia.com/)**

The sample dataset is provided for educational and demonstration purposes only. For production use, obtain data directly from QuoteMedia or other licensed data providers.

## License

MIT
