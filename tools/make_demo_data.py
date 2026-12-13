"""
Make a demo copy of the app full of made-up trades, for screenshots.

Nothing here touches your real data. The demo lives in its own folder
(default: %USERPROFILE%\\TradingJournal-demo) with its own database.

The easy way is to double-click tools\\demo.bat, which runs this script the
first time and then opens the demo app. To run it by hand:

    python tools/make_demo_data.py                 # build the demo folder
    python tools/make_demo_data.py --fresh         # throw it away and build a new one
    python tools/make_demo_data.py --csv-only demo.csv   # just write the broker CSV
    python tools/make_demo_data.py --samples samples --today 2026-12-13
                                                   # rebuild the sample CSVs in samples/

What it makes:
  * a login:  username "Demo Trader", password "demo"
  * two Schwab-style accounts ("Demo Brokerage" and "Demo IRA")
  * about 8 months of option credit spreads and iron condors on well-known
    tickers, plus a few monthly dividends and some open positions

The trades are written as a Schwab CSV and loaded through the app's own
import code, so they are merged into spreads exactly like a real upload.
Then strategies, a few tags and notes are filled in so every report has
something to show.
"""
import argparse
import csv
import datetime as dtm
import os
import random
import shutil
import sys

CODE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEMO_USER = "Demo Trader"
DEMO_PASSWORD = "demo"
DEMO_ACCOUNTS = [("Demo Brokerage", 0.7), ("Demo IRA", 0.3)]

# ticker, rough price, $ strike step, spread widths to choose from, daily expirations?
UNDERLYINGS = [
    ("SPY", 590, 1, (1, 2, 5), True),
    ("QQQ", 510, 1, (1, 2, 5), True),
    ("IWM", 225, 1, (1, 2), True),
    ("XSP", 590, 1, (1, 2, 5), True),
    ("AAPL", 230, 2.5, (2.5, 5), False),
    ("MSFT", 440, 5, (5,), False),
    ("NVDA", 140, 1, (1, 2, 5), False),
    ("AMZN", 205, 2.5, (2.5, 5), False),
    ("META", 600, 5, (5, 10), False),
    ("TSLA", 280, 2.5, (2.5, 5), False),
    ("AMD", 150, 1, (1, 2.5), False),
    ("GOOGL", 180, 2.5, (2.5, 5), False),
    ("JPM", 240, 2.5, (2.5, 5), False),
    ("XLE", 90, 1, (1, 2), False),
]
# Income holdings (bought in the Demo IRA, strategy "Income"):
# symbol, share price, shares, dividend per share per payment, payments per year
INCOME = [
    ("SCHD", 27.40, 400, 0.26, 4),
    ("JEPI", 57.10, 250, 0.38, 12),
    ("O", 56.80, 200, 0.27, 12),
    ("MAIN", 59.50, 150, 0.25, 12),
    ("VZ", 42.60, 300, 0.68, 4),
    ("SGOV", 100.40, 200, 0.36, 12),   # money market, hidden unless "Include Money Market"
]
FREQ_NAMES = {12: "Monthly", 4: "Quarterly"}

STRATEGY_NAMES = {"PCS": "Put Credit Spread", "CCS": "Call Credit Spread", "IC": "Iron Condor"}
TAGS = ["Followed plan", "Earnings week", "Early exit", "High IV", "Trend day", "Rolled"]
NOTES = [
    "Sold into the morning spike, took profits at 50%.",
    "Market gapped against me, closed for a loss instead of hoping.",
    "Textbook setup, support held all week.",
    "Took this one too early. Wait for confirmation next time.",
    "IV was elevated after the CPI print.",
    "Let it expire worthless.",
]


def business_days(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += dtm.timedelta(days=1)


def next_expirations(day, daily, horizon=15):
    """Expiration dates from `day` up to `horizon` days out."""
    out = []
    for i in range(0, horizon):
        e = day + dtm.timedelta(days=i)
        if e.weekday() >= 5:
            continue
        if daily or e.weekday() == 4:
            out.append(e)
    return out


def round_strike(x, step):
    return round(round(x / step) * step, 2)


def money(x):
    return f"${x:,.2f}" if x >= 0 else f"-${-x:,.2f}"


class Builder:
    def __init__(self, seed, months, today):
        self.rng = random.Random(seed)
        self.today = today
        self.start = (today.replace(day=1) - dtm.timedelta(days=31 * (months - 1))).replace(day=1)
        self.rows = {name: [] for name, _ in DEMO_ACCOUNTS}
        self.used = set()          # (account, underlying, expiration) already taken
        self.kinds = {}            # (account, underlying, expiration iso) -> strategy code
        self.prices = {u[0]: float(u[1]) for u in UNDERLYINGS}
        self.paid = set()          # months with dividends already paid
        self.bought = False        # income holdings bought yet?

    # --- one CSV row in Schwab's export layout ---
    def row(self, account, day, action, symbol, desc, qty, price, fees, amount):
        self.rows[account].append({
            "Date": day.strftime("%m/%d/%Y"),
            "Action": action,
            "Symbol": symbol,
            "Description": desc,
            "Quantity": str(int(qty)) if qty != "" else "",
            "Price": f"${price:,.2f}" if price != "" else "",
            "Fees & Comm": f"${fees:,.2f}" if fees != "" else "",
            "Amount": money(amount) if amount != "" else "",
        })

    def leg_symbol(self, und, exp, strike, pc):
        return f"{und} {exp.strftime('%m/%d/%Y')} {strike:.2f} {pc}"

    def leg_desc(self, und, exp, strike, pc):
        kind = "PUT" if pc == "P" else "CALL"
        return f"{kind} {und} ${strike:.2f} EXP {exp.strftime('%m/%d/%Y')}"

    def vertical(self, account, und, exp, pc, short_k, long_k, qty, credit, open_day, close_day, close_debit):
        """Open a credit vertical, then close it (or let it expire, or leave it open)."""
        long_px = round(max(0.02, credit * self.rng.uniform(0.25, 0.6)), 2)
        short_px = round(credit + long_px, 2)
        fee = round(0.66 * qty, 2)
        s_sym, l_sym = self.leg_symbol(und, exp, short_k, pc), self.leg_symbol(und, exp, long_k, pc)
        s_desc, l_desc = self.leg_desc(und, exp, short_k, pc), self.leg_desc(und, exp, long_k, pc)

        self.row(account, open_day, "Sell to Open", s_sym, s_desc, qty, short_px, fee, short_px * 100 * qty - fee)
        self.row(account, open_day, "Buy to Open", l_sym, l_desc, qty, long_px, fee, -long_px * 100 * qty - fee)

        if close_day is None:
            return  # still open
        if close_debit is None:
            for sym, desc in ((s_sym, s_desc), (l_sym, l_desc)):
                self.row(account, close_day, "Expired", sym, desc, qty, "", "", "")
            return
        long_close = round(max(0.01, close_debit * self.rng.uniform(0.1, 0.4)), 2)
        short_close = round(close_debit + long_close, 2)
        self.row(account, close_day, "Buy to Close", s_sym, s_desc, qty, short_close, fee, -short_close * 100 * qty - fee)
        self.row(account, close_day, "Sell to Close", l_sym, l_desc, qty, long_close, fee, long_close * 100 * qty - fee)

    def walk_prices(self):
        for und in self.prices:
            self.prices[und] *= 1 + self.rng.gauss(0.0004, 0.011)

    def one_trade(self, day):
        rng = self.rng
        account = rng.choices([a for a, _ in DEMO_ACCOUNTS], [w for _, w in DEMO_ACCOUNTS])[0]
        und, _, step, widths, daily = rng.choice(UNDERLYINGS)
        exps = [e for e in next_expirations(day, daily) if (account, und, e) not in self.used]
        if not exps:
            return
        # favour short-dated trades
        exp = exps[min(int(rng.expovariate(0.45)), len(exps) - 1)]
        self.used.add((account, und, exp))

        kind = rng.choices(["PCS", "CCS", "IC"], [55, 30, 15])[0]
        self.kinds[(account, und, exp.isoformat())] = kind
        width = rng.choice(widths)
        qty = rng.choice([1, 1, 2, 2, 3, 4, 5, 5, 8, 10])
        px = self.prices[und]
        otm = rng.uniform(0.015, 0.05)

        # How it ends: most trades win a little, some lose more.
        dte = (exp - day).days
        hold = 0 if dte == 0 else rng.randint(0, dte)
        close_day = day + dtm.timedelta(days=hold)
        while close_day.weekday() >= 5:
            close_day -= dtm.timedelta(days=1)
        if close_day < day:
            close_day = day
        still_open = close_day >= self.today or exp >= self.today and rng.random() < 0.5

        sides = []
        if kind in ("PCS", "IC"):
            short_k = round_strike(px * (1 - otm), step)
            sides.append(("P", short_k, round(short_k - width, 2)))
        if kind in ("CCS", "IC"):
            short_k = round_strike(px * (1 + otm), step)
            sides.append(("C", short_k, round(short_k + width, 2)))

        for pc, short_k, long_k in sides:
            credit = round(width * rng.uniform(0.12, 0.35), 2)
            if still_open:
                self.vertical(account, und, exp, pc, short_k, long_k, qty, credit, day, None, None)
                continue
            r = rng.random()
            if r < 0.22 and close_day == exp:
                debit = None  # expired worthless
            elif r < 0.70:
                debit = round(credit * rng.uniform(0.15, 0.6), 2)      # winner
            elif r < 0.80:
                debit = round(credit * rng.uniform(0.85, 1.1), 2)      # scratch
            else:
                debit = round(min(width * 0.95, credit * rng.uniform(1.6, 3.0)), 2)  # loser
            if debit is None and close_day != exp:
                debit = round(credit * 0.1, 2)
            self.vertical(account, und, exp, pc, short_k, long_k, qty, credit, day, close_day, debit)

    def build(self):
        end = self.today - dtm.timedelta(days=1)
        for day in business_days(self.start, end):
            self.walk_prices()
            for _ in range(self.rng.choice([1, 2, 3, 3, 4, 4, 5, 6])):
                self.one_trade(day)
            # buy the income holdings in the first weeks
            if not self.bought:
                self.bought = True
                for i, (sym, price, shares, _, _) in enumerate(INCOME):
                    buy_day = day + dtm.timedelta(days=i * 3)
                    while buy_day.weekday() >= 5:
                        buy_day += dtm.timedelta(days=1)
                    self.row("Demo IRA", buy_day, "Buy", sym, f"{sym} SHARES", shares, price, 0.0,
                             -price * shares)
            # dividends, paid on the first business day from the 15th
            if day.day >= 15 and (day.year, day.month) not in self.paid and day > self.start + dtm.timedelta(days=20):
                self.paid.add((day.year, day.month))
                for sym, _, shares, per_share, per_year in INCOME:
                    if per_year == 4 and day.month % 3 != 2:
                        continue  # quarterly payers: Feb, May, Aug, Nov
                    amt = per_share * self.rng.uniform(0.95, 1.05) * shares
                    self.row("Demo IRA", day, "Cash Dividend", sym, f"{sym} DIVIDEND", "", "", "", round(amt, 2))
        for name in self.rows:
            # Schwab lists the newest rows first
            self.rows[name].sort(key=lambda r: dtm.datetime.strptime(r["Date"], "%m/%d/%Y"), reverse=True)
        return self

    def write_csv(self, account, path):
        cols = ["Date", "Action", "Symbol", "Description", "Quantity", "Price", "Fees & Comm", "Amount"]
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(self.rows[account])


def default_demo_dir():
    return os.path.join(os.path.expanduser("~"), "TradingJournal-demo")


def safe_to_reset(data_dir):
    """Only ever wipe a folder that holds nothing but demo data."""
    import sqlite3
    db = os.path.join(data_dir, "trading_journal.db")
    if not os.path.exists(db):
        return True
    try:
        con = sqlite3.connect(db)
        names = [r[0] for r in con.execute("SELECT username FROM user")]
        con.close()
    except Exception:
        return False
    return all(n == DEMO_USER for n in names)


class DemoError(Exception):
    """A reason the demo can't be built, in words for the person running it."""


def demo_csv_name(account):
    return f"{account.replace(' ', '_')}_transactions.csv"


def write_sample_csvs(builder, folder):
    """One Schwab-style CSV per demo account, the files a new user can import to try the app."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for name, _ in DEMO_ACCOUNTS:
        path = os.path.join(folder, f"demo-schwab-{name.split()[-1].lower()}.csv")
        builder.write_csv(name, path)
        paths.append(path)
    return paths


def build_demo(data_dir, seed=7, months=8, fresh=False, today=None, quiet=False):
    """Make a demo data folder: a "Demo Trader" login with made-up trades.

    Used by this script and by the app's "Try the demo" button (launcher.py --demo).
    Must run BEFORE the app module is imported anywhere else in this process,
    because the app picks its database from TRADING_JOURNAL_DATA when imported.
    Returns (closed trades, open legs)."""
    say = (lambda *a: None) if quiet else print
    builder = Builder(seed, months, today or dtm.date.today()).build()

    data_dir = os.path.abspath(data_dir)
    if sys.platform == "darwin":
        real_base = os.path.expanduser("~/Library/Application Support")
    else:
        real_base = os.getenv("APPDATA") or os.path.expanduser("~")
    real_dir = os.path.abspath(os.path.join(real_base, "TradingJournal"))
    if os.path.normcase(data_dir) == os.path.normcase(real_dir):
        raise DemoError("That is the real app's data folder. Pick another folder for the demo.")

    if os.path.exists(os.path.join(data_dir, "trading_journal.db")):
        if not fresh:
            raise DemoError(f"A demo already exists in {data_dir}. Use --fresh to rebuild it.")
        if not safe_to_reset(data_dir):
            raise DemoError(f"{data_dir} has a database with real users in it. Not touching it.")
        try:
            shutil.rmtree(data_dir)
        except PermissionError:
            raise DemoError("The demo app is still open. Close its window (Trader-Log DEMO) and try again.")

    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, ".env"), "w", encoding="utf-8") as f:
        f.write("# Demo copy of Trader-Log (made by tools/make_demo_data.py)\n"
                "BACKUP=0\nUPDATE_CHECK=0\nTRADING_JOURNAL_PORT=5055\n")

    # Point the app at the demo folder BEFORE importing it.
    os.environ["TRADING_JOURNAL_DESKTOP"] = "1"
    os.environ["TRADING_JOURNAL_DATA"] = data_dir
    if CODE_DIR not in sys.path:
        sys.path.insert(0, CODE_DIR)
    import app as tj  # noqa: E402

    upload_dir = os.path.join(data_dir, "uploads")
    os.makedirs(upload_dir, exist_ok=True)

    with tj.app.app_context():
        # id 2 on purpose: some reports show hard-coded dividend history for user id 1.
        user = tj.User(id=2, username=DEMO_USER, is_admin=True, is_std_user=False,
                       password_hash=tj.generate_password_hash(DEMO_PASSWORD, method="pbkdf2:sha256"))
        tj.db.session.add(user)
        tj.db.session.commit()

        for name, _ in DEMO_ACCOUNTS:
            acc = tj.Account(name=name, broker="Schwab", user_id=user.id)
            tj.db.session.add(acc)
            tj.db.session.commit()
            csv_path = os.path.join(upload_dir, demo_csv_name(name))
            builder.write_csv(name, csv_path)
            say(f"Importing {len(builder.rows[name])} rows into {name}...")
            tj.process_trades(csv_path, account_id=acc.id, user_id=user.id,
                              filename=os.path.basename(csv_path),
                              batch_id=tj.uuid.uuid4().hex[:8])

        # Name the strategies and sprinkle in tags and notes.
        rng = random.Random(seed + 1)
        accounts = {a.id: a.name for a in tj.Account.query.filter_by(user_id=user.id)}
        trades = tj.Trade.query.filter(tj.Trade.user_id == user.id,
                                       tj.Trade.security_type == "Option",
                                       tj.Trade.status.in_(["Closed", "Open"])).all()
        for t in trades:
            kind = builder.kinds.get((accounts[t.account_id], t.underlying, t.expiration_date))
            if kind:
                t.strategy = STRATEGY_NAMES[kind]
            if t.status == "Closed" and t.strategy != "Dividends":
                if rng.random() < 0.2:
                    t.tags = rng.choice(TAGS)
                if rng.random() < 0.05:
                    t.notes = rng.choice(NOTES)
        # Income holdings: open stock buys tagged "Income", plus their yield info.
        income_syms = [i[0] for i in INCOME]
        for t in tj.Trade.query.filter(tj.Trade.user_id == user.id, tj.Trade.status == "Open",
                                       tj.Trade.security_type == "Stock",
                                       tj.Trade.underlying.in_(income_syms)):
            t.strategy = "Income"
        for sym, price, _, per_share, per_year in INCOME:
            annual = round(per_share * per_year, 2)
            tj.db.session.merge(tj.DividendTracker(
                symbol=sym, manual_dividend_amt=annual, manual_yield=round(annual / price * 100, 2),
                frequency=FREQ_NAMES[per_year], first_payment_month=1 if per_year == 12 else 2,
                status="OK"))
        tj.db.session.commit()

        closed = tj.Trade.query.filter_by(user_id=user.id, status="Closed").count()
        still_open = tj.Trade.query.filter_by(user_id=user.id, status="Open").count()
    return closed, still_open


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=os.getenv("TRADING_JOURNAL_DATA") or default_demo_dir(),
                    help="demo data folder (default: %%USERPROFILE%%\\TradingJournal-demo)")
    ap.add_argument("--months", type=int, default=8)
    ap.add_argument("--seed", type=int, default=7, help="change for a different set of trades")
    ap.add_argument("--fresh", action="store_true", help="delete the demo folder first")
    ap.add_argument("--csv-only", metavar="FILE", help="only write a Schwab-style CSV and stop")
    ap.add_argument("--samples", metavar="FOLDER",
                    help="only write the sample CSVs shipped with the app (one per demo account) and stop")
    ap.add_argument("--today", metavar="YYYY-MM-DD", help="pretend today is this date (trades end the day before)")
    args = ap.parse_args()
    today = dtm.date.fromisoformat(args.today) if args.today else dtm.date.today()

    if args.csv_only or args.samples:
        builder = Builder(args.seed, args.months, today).build()
        if args.csv_only:
            builder.write_csv(DEMO_ACCOUNTS[0][0], args.csv_only)
            print(f"Wrote {args.csv_only}")
        if args.samples:
            for path in write_sample_csvs(builder, args.samples):
                print(f"Wrote {path}")
        return

    try:
        closed, still_open = build_demo(args.data, args.seed, args.months, args.fresh, today)
    except DemoError as exc:
        sys.exit(str(exc))

    print()
    print(f"Demo ready in {os.path.abspath(args.data)}")
    print(f"  {closed} closed trades, {still_open} open legs")
    print(f'  Log in as "{DEMO_USER}", password "{DEMO_PASSWORD}"')


if __name__ == "__main__":
    main()
