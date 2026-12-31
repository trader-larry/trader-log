# Template map

This page is a map of the app's HTML pages (the files in `templates/`). It shows three things:

1. **How the files are built from each other.** Almost every page "extends" `base.html`, which supplies the top menu bar, the filter bar and the footer. Some pages also "include" small shared pieces, such as the stats grid or the trade table.
2. **How you move between pages.** Which menu or link takes you from one page to another, for example from the Monthly report to one month's detail and on to a single trade.
3. **Which Python function in `app.py` shows each page**, and its web address.

The pictures are **Mermaid flowcharts**: plain text inside a `mermaid` code block that is drawn as a diagram.

## How to view the diagrams

- **On GitHub:** open this file in the repository. GitHub draws the diagrams automatically.
- **In VS Code:** version 1.121 and later draws Mermaid in the built-in Markdown preview, with no extension needed. Check your version with menu **Help > About**, and update with **Help > Check for Updates...** if it is older.
  1. Open `docs/TEMPLATE_MAP.md`, then menu **View > Command Palette...**, type **Markdown: Open Preview to the Side**, and press Enter. (Shortcut: `Ctrl+K` then `V`.)
  2. If the diagrams show as blank space or flash and disappear, another Mermaid extension is clashing with the built-in one. Open **View > Extensions**, find **Markdown Preview Mermaid Support** (now deprecated) or any other Mermaid extension, click **Uninstall**, then run **Developer: Reload Window** from the Command Palette.

On an older VS Code you will see the diagram text instead of the picture. The tables below read fine either way.

---

## 1. How the template files are built

Read the arrows as "uses". A solid arrow means the page **extends** (is wrapped by) `base.html`. A dashed arrow means it **includes** a shared piece. A dotted arrow labelled "macros" means it borrows small formatting helpers (`money`, `pnl_class`) from `_macros.html`.

```mermaid
flowchart LR
    base["base.html<br/>top menu, filter bar, footer"]

    subgraph shared["Shared pieces in templates/reports/"]
        stats["_stats_grid.html<br/>stats grid"]
        recap["_recap_breakdown.html<br/>recap breakdown cards"]
        accts["_active_accounts.html<br/>selected accounts label"]
        sharebar["_share_toolbar.html<br/>Share view + Download buttons"]
        table["_trade_table.html<br/>trade list table"]
        addexec["_partial_add_execution.html<br/>add execution form"]
        macros["_macros.html<br/>money, pnl_class"]
    end

    subgraph detail["Detail pages"]
        daily_detail["daily_detail.html"]
        weekly_detail["weekly_detail.html"]
        monthly_detail["monthly_detail.html"]
        symbol_detail["symbol_detail.html"]
        strategy_detail["strategy_detail.html"]
        tag_detail["tag_detail.html"]
    end

    subgraph recaps["Recap pages"]
        monthly_recap["monthly_recap.html"]
        annual_recap["annual_recap.html"]
    end

    overview["overview.html"]
    dashboard["dashboard.html"]
    open_positions["open_positions.html"]
    trade_detail["trade_detail.html"]
    others["All other pages<br/>(see table below)"]

    detail --> base
    recaps --> base
    overview --> base
    dashboard --> base
    open_positions --> base
    trade_detail --> base
    others --> base

    detail -.-> stats
    detail -.-> table
    recaps -.-> stats
    recaps -.-> recap
    recaps -.-> accts
    overview -.-> stats
    overview -.-> recap
    overview -.-> sharebar
    dashboard -.-> table
    open_positions -.-> table
    trade_detail -.-> addexec

    stats -.-> sharebar
    recaps -.-> sharebar
    stats -. macros .-> macros
    recap -. macros .-> macros
    recaps -. macros .-> macros
```

### Which page uses which shared piece

| Page | Stats grid | Recap breakdown | Trade table | Add execution form | Macros | Accounts label |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| dashboard.html |  |  | ✓ |  |  |  |
| reports/overview.html | ✓ | ✓ |  |  |  |  |
| reports/open_positions.html |  |  | ✓ |  |  |  |
| reports/daily_detail.html | ✓ |  | ✓ |  |  |  |
| reports/weekly_detail.html | ✓ |  | ✓ |  |  |  |
| reports/monthly_detail.html | ✓ |  | ✓ |  |  |  |
| reports/symbol_detail.html | ✓ |  | ✓ |  |  |  |
| reports/strategy_detail.html | ✓ |  | ✓ |  |  |  |
| reports/tag_detail.html | ✓ |  | ✓ |  |  |  |
| reports/monthly_recap.html | ✓ | ✓ |  |  | ✓ | ✓ |
| reports/annual_recap.html | ✓ | ✓ |  |  | ✓ | ✓ |
| reports/trade_detail.html |  |  |  | ✓ |  |  |

`_stats_grid.html` and `_recap_breakdown.html` also import from `_macros.html` themselves. So a change to the stats grid shows up on every page with a ✓ in that column.

Other report pages turn the Download buttons on with one line at the top, outside any block: `{% set download_name = "daily-report" %}`. base.html then wraps the page content and adds the buttons below it (no Share view toggle, unless the page also sets `share_toggle_title`, as Monthly does to hide its table). Anything marked `data-html2canvas-ignore="true"`, such as the Action / Report column, is left out of the file. Pages with it on: daily, weekly, monthly, symbol, strategy.

`_share_toolbar.html` holds the Share view toggle (hides anything marked `data-share-hide` on the page) and, when the page sets `share_capture_id`, the Download image / Download PDF buttons. The stats grid includes it right below itself. The recap pages set `share_toolbar_external = true` and include it at the very bottom instead, so it never shows in screenshots or downloads. Those pages and the Overview also set `stats_grid_share_hide = true`, which hides the whole stats grid in Share view. The image is drawn by `static/js/vendor/html2canvas.min.js`, bundled so it works offline.

`_active_accounts.html` shows the accounts picked in the Active Account filter (or "All Accounts") next to a page title. Its text, `active_account_label`, is available on every page, so adding it to another report is one line: `{% include "reports/_active_accounts.html" %}` beside the page's `<h2>`.

---

## 2. How you move between pages

The top menu bar in `base.html` is on every page. Its **Reports** drop-down lists the report pages. Most report pages are lists, and clicking a row opens a detail page. Any detail page with the trade table lets you click a trade to open **Trade Detail**.

```mermaid
flowchart TD
    nav(["Top menu bar (base.html)"])

    nav --> Dashboard
    nav --> Overview
    nav --> Calendar
    nav --> Accounts["Accounts"]
    nav --> Reports{{"Reports drop-down"}}
    nav --> Sitemap
    nav --> FAQ

    Reports --> Open["Open Positions"]
    Reports --> Daily
    Reports --> Weekly
    Reports --> Monthly
    Reports --> MRecap["Monthly Recap"]
    Reports --> Yearly
    Reports --> ARecap["Annual Recap"]
    Reports --> Symbol
    Reports --> Strategy
    Reports --> Tag
    Reports --> Dividend

    Calendar -- "click a day" --> DailyD["Daily Detail"]
    Daily -- "click a day" --> DailyD
    Weekly -- "click a week" --> WeeklyD["Weekly Detail"]
    Monthly -- "click a month" --> MonthlyD["Monthly Detail"]
    Symbol -- "click a symbol" --> SymbolD["Symbol Detail"]
    Strategy -- "click a strategy" --> StrategyD["Strategy Detail"]
    Tag -- "click a tag" --> TagD["Tag Detail"]

    Dividend -- "click a month" --> DivM["Dividend Monthly"]
    DivM -- "click a symbol" --> DivD["Dividend Detail"]
    Dividend --> Yield["Dividend Yield Tracker"]

    Dashboard -- "click a trade" --> Trade["Trade Detail"]
    Open -- "click a trade" --> Trade
    DailyD -- "click a trade" --> Trade
    WeeklyD -- "click a trade" --> Trade
    MonthlyD -- "click a trade" --> Trade
    SymbolD -- "click a trade" --> Trade
    StrategyD -- "click a trade" --> Trade
    TagD -- "click a trade" --> Trade

    Accounts --> Upload["Upload CSV"]
    Accounts --> History["Account History"]
    Accounts --> Manual["Add Manual Execution"]
    Trade --> Manual

    Sitemap -. "links to every page" .-> Reports
    Sitemap -.-> Manage["Manage Strategies"]
    Sitemap -.-> Admin["Admin Dashboard"]
```

Detail pages also link **back** to their list page (for example Monthly Detail back to Monthly), and several detail pages link to themselves for paging through the trade list or switching between daily, weekly and monthly views. Those links are left out of the picture to keep it readable.

Login pages (Login, Register, Verify 2FA, Set up 2FA, Verify Recovery) sit outside the menu. After you log in you land on the Dashboard. The web address `/` also sends you to the Dashboard.

---

## 3. Every page: address, function and template

"Function" is the Python function in `app.py` that builds the page. Search `app.py` for `def <function>` to find it (menu **Edit > Find**, or `Ctrl+F`).

### Main pages

| Page | Web address | Function in app.py | Template | Links to |
|---|---|---|---|---|
| Dashboard | `/dashboard` | `dashboard` | `dashboard.html` | Trade Detail, Set up 2FA |
| Overview | `/reports/overview` | `reports_overview` | `reports/overview.html` | (stats only) |
| Calendar | `/reports/calendar` | `reports_calendar` | `reports/calendar.html` | Daily Detail |
| Accounts | `/accounts` | `trading_accounts` | `trading_accounts.html` | Upload, Account History, Add Manual Execution |
| Upload CSV | `/upload/<account_id>` | `upload_file` | `upload.html` | Dashboard, Accounts |
| Account History | `/account/history/<account_id>` | `view_account_history` | `view_account_history.html` | Dashboard, Accounts |
| Add Manual Execution | `/account/manual-execution` | `add_manual_execution` | `manual_execution_form.html` | Dashboard, Accounts |
| Manage Strategies | `/manage_strategies` | `manage_strategies` | `manage_strategies.html` | |
| Sitemap | `/sitemap` | `sitemap` | `sitemap.html` | Every page |
| FAQ | `/faq` | `faq` | `faq.html` | |

### Reports

| Page | Web address | Function in app.py | Template | Links to |
|---|---|---|---|---|
| Open Positions | `/reports/open` | `reports_open_positions` | `reports/open_positions.html` | Trade Detail |
| Daily | `/reports/daily` | `reports_daily` | `reports/daily.html` | Daily Detail |
| Daily Detail | `/reports/daily_detail/<date>` | `reports_daily_detail` | `reports/daily_detail.html` | Daily, Trade Detail |
| Weekly | `/reports/weekly` | `reports_weekly` | `reports/weekly.html` | Weekly Detail |
| Weekly Detail | `/reports/weekly/<year>/<month>/<day>` | `weekly_report_detail` | `reports/weekly_detail.html` | Weekly, Trade Detail |
| Monthly | `/reports/monthly` | `reports_monthly` | `reports/monthly.html` | Monthly Detail |
| Monthly Detail | `/reports/monthly/<year>/<month>` | `monthly_report_detail` | `reports/monthly_detail.html` | Monthly, Trade Detail |
| Monthly Recap | `/reports/monthly-recap` | `reports_monthly_recap` | `reports/monthly_recap.html` | |
| Yearly | `/reports/yearly` | `reports_yearly` | `reports/yearly.html` | |
| Annual Recap | `/reports/annual-recap` | `reports_annual_recap` | `reports/annual_recap.html` | |
| Symbol | `/reports/symbol` | `reports_symbol` | `reports/symbol.html` | Symbol Detail |
| Symbol Detail | `/reports/symbol_detail` | `reports_symbol_detail` | `reports/symbol_detail.html` | Symbol, Trade Detail |
| Strategy | `/reports/strategy` | `reports_strategy` | `reports/strategy.html` | Strategy Detail |
| Strategy Detail | `/reports/strategy/<name>` | `strategy_detail` | `reports/strategy_detail.html` | Strategy, Trade Detail |
| Tag | `/reports/tag` | `reports_tag` | `reports/tag.html` | Tag Detail |
| Tag Detail | `/reports/tag/<name>` | `tag_detail` | `reports/tag_detail.html` | Tag, Trade Detail |
| Dividend | `/reports/dividend` | `reports_dividend` | `reports/dividend.html` | Dividend Monthly, Yield Tracker |
| Dividend Monthly | `/reports/dividend/<year>/<month>` | `reports_dividend_monthly` | `reports/dividend_monthly.html` | Dividend, Dividend Detail |
| Dividend Detail | `/reports/dividend/<symbol>` | `dividend_detail` | `reports/dividend_detail.html` | Dividend |
| Dividend Yield Tracker | `/dividend-yield-tracker` | `dividend_yield_tracker` | `dividend_yield_tracker.html` | Dividend |
| Trade Detail | `/trade/<trade_id>/detail` | `trade_detail` | `reports/trade_detail.html` | Add Manual Execution |

### Login and admin pages

| Page | Web address | Function in app.py | Template |
|---|---|---|---|
| Login | `/login` | `login` | `login.html` |
| Register | `/register` | `register` | `register.html` |
| Verify 2FA | `/verify-2fa` | `verify_2fa` | `verify_2fa.html` |
| Set up 2FA | `/setup-2fa` | `setup_2fa` | `setup_2fa.html` |
| Verify Recovery | `/verify-recovery` | `verify_recovery` | `verify_recovery.html` |
| Admin Dashboard | `/admin/dashboard` | `admin_dashboard` | `admin_dashboard.html` |

---

## Keeping this map up to date

When a new page or shared piece is added, add a row to the tables and a box to the diagrams. These commands (in a cmd window, from the repository folder) list what to check:

```bat
:: Which pages extend or include which files
findstr /S /R /C:"{%.*extends" /C:"{%.*include" /C:"{%.*import" templates\*.html

:: Which function renders which template
findstr /N /C:"render_template(" /C:"@app.route(" app.py
```
