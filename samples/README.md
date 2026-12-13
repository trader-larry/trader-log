# Sample broker files (made-up trades)

These CSV files are **made up**. They let you try Trader-Log's import without
using your own trades.

- `demo-schwab-brokerage.csv`: option credit spreads and iron condors on SPY,
  QQQ, AAPL, NVDA and other well-known tickers.
- `demo-schwab-ira.csv`: more spreads, plus a few income stocks (SCHD, JEPI,
  O, MAIN, VZ, SGOV) and their monthly and quarterly dividends.

Both cover April to mid-December 2026 and use Schwab's transaction-history
layout. A few positions are still open at the end.

## Try the import

1. In Trader-Log, go to **Trading Accounts** and add an account with broker
   **Schwab** (for example "Sample Brokerage").
2. Click **Upload** on that account and pick `demo-schwab-brokerage.csv`.
3. Optional: add a second Schwab account and upload `demo-schwab-ira.csv` to it.

When you're done, delete the sample accounts before importing your real trades,
so the made-up trades don't end up in your reports.

You can also download these files from the app: the welcome screen and the
upload page link to them.

## Rather not import anything?

Click **Try the demo** on the welcome screen (or **Settings > Open the demo**).
It opens a separate copy of the app with these trades already loaded, in its
own data folder (`%APPDATA%\TradingJournal-demo`), so it never mixes with your
real data.

## Making new ones

The files come from `tools/make_demo_data.py`:

    python tools/make_demo_data.py --samples samples --today 2026-12-13
