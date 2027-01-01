import os
import app_config
basedir = app_config.CODE_DIR
app_config.load_settings()
import re
import glob
import time
import uuid
import math
import calendar
import statistics
import json
import datetime  # Import the whole module
from datetime import timedelta, timezone, datetime as dt # Keep these as specific helpers
import pytz
import pyotp
import qrcode
import io
import base64
import yfinance as yf

# 1. Matplotlib Configuration (Must stay at the very top before other plotting imports)
import matplotlib
matplotlib.use('Agg') 
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.dates import DateFormatter
import matplotlib.colors as mcolors
import matplotlib.patches as mpatches

# 2. Third-Party Libraries
import pandas as pd
import numpy as np
import seaborn as sns
import squarify

# 3. Flask & Extensions
from flask import Flask, render_template, request, url_for, redirect, flash, session, g
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import and_, distinct, func, or_ 
from sqlalchemy.orm import joinedload
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask import send_from_directory
from flask_migrate import Migrate


def get_date_filters(args):
    qf_name = args.get('quick_filter')
    m_start = args.get('start_date')
    m_end = args.get('end_date')

    start_date_str = None
    end_date_str = None
    current_qf = qf_name

    # Priority 1: Manual Dates (Always check this first)
    if m_start and m_end and m_start != '' and m_end != '':
        start_date_str = m_start
        end_date_str = m_end
        current_qf = "" # Clear quick filter if manual is used

    # Priority 2: Quick Filter
    elif qf_name and qf_name != "":
        start_date_str, end_date_str = calculate_quick_filter_dates(qf_name)

    # Priority 3: THE SAFETY NET (If nothing else worked, force 7 Days)
    if not start_date_str:
        current_qf = 'Last 7 Days'
        start_date_str, end_date_str = calculate_quick_filter_dates(current_qf)

    return current_qf, start_date_str, end_date_str

def get_filtered_trades(start_date_str=None, end_date_str=None):
    
    # 1. Start with the base query: exclude merged children
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # 2. Apply Date Filters 
    if start_date_str:
        try:
            start_date = datetime.datetime.strptime(start_date_str, '%Y-%m-%d').date()
            query = query.filter(Trade.entry_date >= start_date)
        except ValueError:
            pass 
    
    if end_date_str:
        try:
            end_date = datetime.datetime.strptime(end_date_str, '%Y-%m-%d').date()
            end_date_inclusive = end_date + datetime.timedelta(days=1)
            query = query.filter(Trade.entry_date < end_date_inclusive)
        except ValueError:
            pass
    
    # 3. Execute the query
    query = query.order_by(Trade.entry_date, Trade.sort_id)
    active_trades = db.session.execute(query).scalars().all()
    
    return active_trades

def get_calendar_days_for_month(year, month):

    cal = calendar.Calendar(firstweekday=calendar.SUNDAY)
    
    # Returns a list of lists (weeks), where each week is a list of 
    return cal.monthdatescalendar(year, month)

def get_table_headers(trade_data):
    """
    Centralized logic to manage table columns. 
    Hides technical IDs and ensures 'Account' is always the last column.
    """
    # Define fields we never want to show in the UI table
    excluded_fields = {'id', 'is_merged_parent', 'merged_children_ids'}
    
    if trade_data:
        # Create list from dictionary keys, skipping excluded ones
        headers = [k for k in trade_data[0].keys() if k not in excluded_fields]
        
        # Global ordering: Move 'Account' to the end
        if 'Account' in headers:
            headers.remove('Account')
            headers.append('Account')
        return headers
    
    # Fallback order if the table is empty
    return ['Underlying', 'Action', 'Quantity', 'Strike', 'Status', 'Strategy', 'Account']

# --- 1. FLASK SETUP ---
# instance_path holds the database. On the desktop app it is the per-user data
# folder (%APPDATA%\\TradingJournal), so installing an update never touches your data.
app = Flask(__name__, instance_path=app_config.INSTANCE_DIR)
app.config['UPLOAD_FOLDER'] = app_config.UPLOAD_DIR
app.config['IS_DESKTOP'] = app_config.IS_DESKTOP

# --- DATABASE CONFIGURATION ---
app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{app_config.DB_PATH}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# 🟢 SECRET KEY (Required for Sessions, Logins, and Flash Messages)
# From FLASK_SECRET_KEY in .env, or generated once and saved in the data folder.
app.config['SECRET_KEY'] = app_config.get_secret_key()

db = SQLAlchemy(app)
migrate = Migrate(app, db)

# --- PERFORMANCE MIDDLEWARE ---
@app.before_request
def start_timer():
    g.start = time.time()

@app.after_request
def log_response(response):
    if hasattr(g, 'start'):
        elapsed = time.time() - g.start
        
        # Initialize history if it doesn't exist
        if not hasattr(app, 'perf_history'):
            app.perf_history = []
        
        # Add the current request to the top of the list
        app.perf_history.insert(0, {
            'path': request.path,
            'time': round(elapsed, 4),
            'timestamp': dt.now().strftime('%H:%M:%S') # Using your 'dt' helper
        })
        
        # Keep only the last 10 entries
        app.perf_history = app.perf_history[:10]
        
    return response



@app.template_filter('clean_qty')
def clean_qty(value):
    if value is None:
        return "0"
    try:
        # Convert to float and format to 3 decimals
        # rstrip('0') removes trailing zeros, rstrip('.') removes the dot if it's a whole number
        return f"{float(value):.3f}".rstrip('0').rstrip('.')
    except (ValueError, TypeError):
        return value

# --- LOGIN MANAGER CONFIGURATION --- 
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login' 

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

# --- MODELS ---
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    last_login = db.Column(db.DateTime, nullable=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_std_user = db.Column(db.Boolean, default=False)

    # 🟢 NEW: 2FA Columns
    otp_secret = db.Column(db.String(32)) 
    is_2fa_enabled = db.Column(db.Boolean, default=False)
    recovery_code = db.Column(db.String(6))  # old email recovery, no longer used
    backup_codes = db.Column(db.Text)  # JSON list of hashed one-time codes

    # Relationships
    trades = db.relationship('Trade', backref='user', lazy=True)
    accounts = db.relationship('Account', backref='owner', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    # 🟢 NEW: 2FA Methods
    def get_totp_uri(self):
        """Generates the provisioning URI for the QR Code."""
        return pyotp.totp.TOTP(self.otp_secret).provisioning_uri(
            name=self.username, 
            issuer_name="Trader-Log"
        )

    def verify_totp(self, token):
        """Checks the 6-digit code provided by the user."""
        totp = pyotp.totp.TOTP(self.otp_secret)
        return totp.verify(token)
    

class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    broker = db.Column(db.String(100))
    connection_type = db.Column(db.String(50), default='File Upload')
    
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False)
    
    # 🟢 THE FINAL TWEAK: Adding the backref names to the overlaps list
    trades = db.relationship('Trade', backref='account_info', lazy=True, 
                             overlaps="account_info,account_trades,account_rel,trades")
    
    uploads = db.relationship('UploadEvent', backref='account_ref', lazy=True, 
                              overlaps="account_ref,event_list,account_rel,uploads")

    def __repr__(self):
        return f'<Account {self.name}>'

class UploadEvent(db.Model):
    __tablename__ = 'upload_event'
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.String(50), unique=True, nullable=False)
    filename = db.Column(db.String(100))
    upload_time = db.Column(db.DateTime, default=datetime.datetime.now)
    trades_added = db.Column(db.Integer)

    # 🟢 Link to User (Required to fix Mapper error and for multi-user privacy)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False)
    
    # 🟢 Link to Account by ID (Standard Practice) (We changed this from account.name to account.id)
    account_id = db.Column(db.Integer, db.ForeignKey('account.id'), index=True, nullable=False)
    account_rel = db.relationship(
        'Account', 
        backref=db.backref('event_list', overlaps="account_ref,uploads"), 
        overlaps="account_ref,uploads"
    )

class Trade(db.Model):
    __tablename__ = 'trade'
    id = db.Column(db.Integer, primary_key=True)    
    
    # 🟢 User and Account Links
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False)
    account_id = db.Column(db.Integer, db.ForeignKey('account.id'), index=True, nullable=False)
    
    account_rel = db.relationship(
        'Account', 
        backref=db.backref('account_trades', overlaps="account_info"), 
        overlaps="account_info,trades"
    )
    
    # 🟢 Trade Identifiers
    batch_id = db.Column(db.String(50), index=True) 
    broker = db.Column(db.String(100))    
    underlying = db.Column(db.String, index=True)    
    security_type = db.Column(db.String) 
    option_type = db.Column(db.String, index=True)     
    symbol = db.Column(db.String, index=True)
    strike = db.Column(db.String) 
    expiration_date = db.Column(db.String)   
    
    # 🟢 Dates and Values
    entry_date = db.Column(db.DateTime, index=True)
    exit_date = db.Column(db.DateTime, index=True, nullable=True)    
    quantity = db.Column(db.Float) 
    price = db.Column(db.Float)
    commission = db.Column(db.Float)
    fees = db.Column(db.Float)
    amount = db.Column(db.Float)
    net_pnl = db.Column(db.Float)
    
    # 🟢 Hierarchy and Status
    merged_children_ids = db.Column(db.String) 
    num_transactions = db.Column(db.Float)    
    status = db.Column(db.String, index=True)   
    
    # 🟢 CATEGORY COLUMNS
    action = db.Column(db.String, index=True)  
    setup = db.Column(db.String, index=True, default='TBD', server_default='TBD')    
    strategy = db.Column(db.String, index=True, default='TBD', server_default='TBD')
    
    # 🟢 Extras
    sort_id = db.Column(db.Integer, index=True)
    notes = db.Column(db.Text, nullable=True)
    tags = db.Column(db.String(255), nullable=True)

    # 🟢 Kept your preferred underlying/pnl focus
    def __repr__(self):
        return f'<Trade {self.account_id} | {self.underlying} PnL:{self.net_pnl}>'

class HistoricalSummary(db.Model):
    __tablename__ = 'historical_summary'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)  # 1-12
    net_pnl = db.Column(db.Float, default=0.0)
    win_pct = db.Column(db.Float, default=0.0)
    avg_return = db.Column(db.Float, default=0.0)
    profit_factor = db.Column(db.Float, default=1.0)
    fees = db.Column(db.Float, default=0.0)
    gross_pnl = db.Column(db.Float, default=0.0)
    trade_count = db.Column(db.Integer, default=0)

    __table_args__ = (db.UniqueConstraint('user_id', 'year', 'month', name='_user_month_year_uc'),)

class YearlySummary(db.Model):
    __tablename__ = 'yearly_summary'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    net_pnl = db.Column(db.Float, default=0.0)
    win_pct = db.Column(db.Float, default=0.0)
    avg_return = db.Column(db.Float, default=0.0)
    profit_factor = db.Column(db.Float, default=1.0)
    fees = db.Column(db.Float, default=0.0)
    gross_pnl = db.Column(db.Float, default=0.0)
    trade_count = db.Column(db.Integer, default=0)

    __table_args__ = (db.UniqueConstraint('user_id', 'year', name='_user_year_uc'),)

class DividendTracker(db.Model):
    __tablename__ = 'dividend_tracker'
    symbol = db.Column(db.String(20), primary_key=True)
    manual_yield = db.Column(db.Float, default=0.0)
    manual_dividend_amt = db.Column(db.Float, default=0.0)
    frequency = db.Column(db.String(20), default='Monthly')
    first_payment_month = db.Column(db.Integer, default=1)
    status = db.Column(db.String(20), default='OK')
    yield_direction = db.Column(db.String(10), default='same')
    last_updated = db.Column(db.DateTime, 
                             default=lambda: dt.now(timezone.utc), 
                             onupdate=lambda: dt.now(timezone.utc))

    def __repr__(self):
        return f"<DividendTracker {self.symbol}: {self.manual_yield}%>"

# Helper function to check if the uploaded file is a CSV
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() == 'csv'

# --- 2. CORE TRADE PROCESSING FUNCTION ---
# 🟢 Now accepting IDs for better scaling and security
def process_trades(filepath, account_id, user_id, filename, batch_id): 
    
    # 🟢 Fetch account object using ID and verify owner
    acc_info = Account.query.filter_by(id=account_id, user_id=user_id).first()
    broker_name = acc_info.broker if acc_info else "Other"
    account_name = acc_info.name if acc_info else "Unknown"

    # --- STEP 1: Data Preparation and Cleanup ---
    if broker_name == 'Schwab':
        df = pd.read_csv(filepath) 
        df.columns = df.columns.str.strip()
        df = df.rename(columns={'Date': 'Run Date', 'Fees & Comm': 'Fees'})
        df['Commission'] = 0.0 

    elif broker_name == 'Etrade':
        # Skip the first summary row
        df = pd.read_csv(filepath, header=1).copy()
        df.columns = df.columns.str.strip()
        # Rename Etrade to match your "Master" Fidelity-based headers
        df = df.rename(columns={
            'Date': 'Run Date',
            'U/L Symbol': 'Symbol',
            'Type': 'Action',
            'Qty': 'Quantity',
            'Est. Fee': 'Fees',
            'Est. Comm': 'Commission',
            'Est. Amount': 'Amount'
        })
        df = df.reset_index(drop=True)

    elif broker_name == 'TastyTrade':
        df = pd.read_csv(filepath)
        df.columns = df.columns.str.strip()

        # If 'Sub Type' exists and is 'Dividend', fill blank 'Action' values with 'Dividend'
        if 'Sub Type' in df.columns and 'Action' in df.columns:
            df.loc[(df['Sub Type'] == 'Dividend') & (df['Action'].isna() | (df['Action'] == '')), 'Action'] = 'Dividend'
            df.loc[(df['Sub Type'] == 'Assignment') & (df['Action'].isna() | (df['Action'] == '')), 'Action'] = 'ASSIGNED'
        
        # Drop non-trade rows (ACH deposits, cash movements, etc.)
        df = df.dropna(subset=['Action']).reset_index(drop=True)
        
        # Map columns to Master format
        df = df.rename(columns={
            'Date': 'Run Date',
            'Underlying Symbol': 'Underlying',
            'Average Price': 'Price',
            'Commissions': 'Commission',
            'Fees': 'Fees',
            'Total': 'Amount'
        })
        
        if 'Run Date' in df.columns:
            df['Run Date'] = pd.to_datetime(df['Run Date'], errors='coerce').dt.date.astype(str)

        # Ensure price is always stored as a positive absolute value (matching other brokers)
        if 'Price' in df.columns:
            df['Price'] = pd.to_numeric(df['Price'], errors='coerce').abs()

    else:
        # Fidelity
        df = pd.read_csv(filepath, header=1)
        df.columns = df.columns.str.strip()
        
        # Rename the columns to match your "Master" format
        rename_map = {}
        if 'Date' in df.columns:
            rename_map['Date'] = 'Run Date'
        if 'Activity Description' in df.columns:
            rename_map['Activity Description'] = 'Action'
            
        if rename_map:
            df = df.rename(columns=rename_map)

    # --- STEP 1.5: Fix Fidelity '--' placeholders ---
    # This specifically targets those '--' strings before we convert to numbers
    for col in ['Commission', 'Fees']:
        if col in df.columns:
            df[col] = df[col].replace('--', '0.0')

    # Updated Numeric Cleanup: Handles both Fidelity and Schwab's '$' symbols
    numeric_cols = ['Price', 'Quantity', 'Commission', 'Fees', 'Amount']
    for col in numeric_cols:
        if col in df.columns:
            # This regex removes $, commas, and spaces
            df[col] = df[col].astype(str).str.replace(r'[$,\s]', '', regex=True)
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0) 

    # Ensure Tastytrade commissions and fees are stored as positive expenses
    if 'Commission' in df.columns:
        df['Commission'] = df['Commission'].abs()
    if 'Fees' in df.columns:
        df['Fees'] = df['Fees'].abs()

    df.dropna(subset=['Run Date'], inplace=True)
    df['Symbol'] = df['Symbol'].fillna('')
    df['Account_Official'] = account_name 

    # Filter for valid trade actions
    trade_actions = ['BOUGHT', 'SOLD', 'DIVIDEND RECEIVED', 'REINVEST',
                     'Buy to Open', 'Sell to Open', 'Buy to Close', 'Sell to Close', 
                     'ASSIGNED', 'BOUGHT ASSIGNED', 'ASSIGNMENT', 'SOLD ASSIGNED CALLS', 'EXPIRED',
                     'Bought To Open', 'Sold Short', 'Bought To Cover', 'BOUGHT SHORT COVER', 'Sold To Close',
                     'BOUGHT OPENING', 'SOLD OPENING', 'BOUGHT CLOSING', 'SOLD CLOSING',
                     'BUY', 'SELL', 'Dividend', 'DIVIDEND',
                     'Cash Dividend', 'Non-Qualified Div', 'RETURN OF CAPITAL'
                     ]
    df = df[df['Action'].str.contains('|'.join(trade_actions), na=False, case=False)].reset_index(drop=True)
    df['Sort_ID'] = df.index

    is_future = pd.Series(False, index=df.index)

    # --- STEP 2: Extraction (Option vs Stock) ---
    if broker_name == 'Schwab':
        # Pattern for "ALB 02/06/2026 142.00 P"
        schwab_pattern = r'^(\w+)\s+(\d{2}/\d{2}/\d{4})\s+([\d\.]+)\s+([PC])'
        extracted_data = df['Symbol'].str.extract(schwab_pattern)
        is_option = extracted_data[0].notna()
        
        # Mapping Schwab data to your columns
        df.loc[is_option, 'Security_Type'] = 'Option'
        df.loc[is_option, 'Underlying'] = extracted_data[0]
        df.loc[is_option, 'Strike'] = extracted_data[2]
        # Schwab uses MM/DD/YYYY in the symbol
        df.loc[is_option, 'Expiration_Date'] = pd.to_datetime(extracted_data[1], errors='coerce').dt.date.astype(str)
        
        option_map = {'P': 'PUT', 'C': 'CALL'}
        df.loc[is_option, 'Option_Type'] = extracted_data[3].map(option_map)

    elif broker_name == 'Etrade':
        # 1. Pre-initialize columns to avoid the "no defined index" ValueError
        df['Security_Type'] = 'Stock'
        df['Underlying'] = df['Symbol']
        df['Strike'] = None
        df['Expiration_Date'] = None
        df['Option_Type'] = 'STOCK'

        # 2. Target the 'Description' column for the regex
        # Pattern: [Underlying] [Month] [Day] '[Year] $[Strike] [Type]
        et_pattern = r'^(\w+)\s+(\w{3})\s+(\d{1,2})\s+\'(\d{2})\s+\$([\d\.]+)\s+(Put|Call)'
        extracted = df['Description'].astype(str).str.extract(et_pattern)
        
        # 3. Create the boolean mask
        is_option = extracted[0].notna()

        # 4. Only assign if we actually found options in the file
        if is_option.any():
            df.loc[is_option, 'Security_Type'] = 'Option'
            df.loc[is_option, 'Underlying'] = extracted.loc[is_option, 0]
            df.loc[is_option, 'Strike'] = extracted.loc[is_option, 4]
            
            # Convert "Mar 20 '26" -> "2026-03-20"
            # We build the string: Mar 20 2026
            date_build = extracted.loc[is_option, 1] + " " + \
                         extracted.loc[is_option, 2] + " 20" + \
                         extracted.loc[is_option, 3]
            
            df.loc[is_option, 'Expiration_Date'] = pd.to_datetime(
                date_build, format='%b %d %Y', errors='coerce'
            ).dt.date.astype(str)
            
            # Map "Put"/"Call" to "PUT"/"CALL"
            df.loc[is_option, 'Option_Type'] = extracted.loc[is_option, 5].str.upper()

    elif broker_name == 'TastyTrade':
        is_option = df['Instrument Type'] == 'Equity Option'
        is_future = df['Instrument Type'] == 'Future'
        
        # Security Type
        df['Security_Type'] = 'Stock'
        df.loc[is_option, 'Security_Type'] = 'Option'
        df.loc[is_future, 'Security_Type'] = 'Future'

        is_div = df['Action'].astype(str).str.contains('DIVIDEND|DIV', case=False, na=False) | (df.get('Sub Type', pd.Series(dtype=str)) == 'Dividend')
        df.loc[is_div, 'Security_Type'] = 'Dividend'
        
        # is_div = df['Action'].str.contains('DIVIDEND|DIV', case=False, na=False)
        # df.loc[is_div, 'Security_Type'] = 'Dividend'
        
        # Option & Future details
        df['Option_Type'] = 'STOCK'
        # df.loc[is_option, 'Option_Type'] = df.loc[is_option, 'Call or Put'].str.upper()
        df.loc[is_option, 'Option_Type'] = df.loc[is_option, 'Call or Put'].fillna('').astype(str).str.upper()
        df.loc[is_future, 'Option_Type'] = 'FUTURE'
        df.loc[is_div, 'Option_Type'] = 'DIV'

        # Extract Futures Price from Description (e.g., "Sold 1 /MNQZ6 @ 29130.5")
        if is_future.any():
            extracted_futures_price = df.loc[is_future, 'Description'].astype(str).str.extract(r'@\s*([\d\.]+)')[0]
            df.loc[is_future, 'Price'] = pd.to_numeric(extracted_futures_price, errors='coerce').fillna(df.loc[is_future, 'Price'])
            df.loc[is_future, 'Underlying'] = df.loc[is_future, 'Symbol']

        # For stocks and futures (non-options):
        df.loc[~is_option & df['Action'].str.contains('BUY', case=False, na=False), 'Action'] = 'BOT'
        df.loc[~is_option & df['Action'].str.contains('SELL', case=False, na=False), 'Action'] = 'SLD'
        
        if 'Expiration Date' in df.columns:
            parsed_dates = pd.to_datetime(df['Expiration Date'], format='%m/%d/%y', errors='coerce')
            df['Expiration_Date'] = parsed_dates.dt.date.apply(lambda x: x.strftime('%Y-%m-%d') if pd.notna(x) else None)
        else:
            df['Expiration_Date'] = None
            
        df['Strike'] = None
        if 'Strike Price' in df.columns:
            df.loc[is_option, 'Strike'] = df.loc[is_option, 'Strike Price']

    else:
        # --- YOUR ORIGINAL FIDELITY LOGIC ---
        pattern = r'^\s*-?(\w+)(\d{6})([PC])([\d\.]+)'
        extracted_data = df['Symbol'].str.extract(pattern)
        is_option = extracted_data[1].notna()
        
        df.loc[is_option, 'Security_Type'] = 'Option'
        df.loc[is_option, 'Underlying'] = extracted_data[0]
        df.loc[is_option, 'Strike'] = extracted_data[3]
        df.loc[is_option, 'Expiration_Date'] = pd.to_datetime(extracted_data[1], format='%y%m%d', errors='coerce').dt.date.astype(str)
        
        option_map = {'P': 'PUT', 'C': 'CALL'}
        df.loc[is_option, 'Option_Type'] = extracted_data[2].map(option_map)

    # # --- Back to your original Stock/Dividend fallback ---
    # df.loc[~is_option, 'Security_Type'] = 'Stock'
    # df.loc[~is_option, 'Underlying'] = df['Symbol'] 
    # df.loc[~is_option, 'Option_Type'] = 'STOCK'

    # --- Back to your original Stock/Dividend fallback ---
    is_stock = ~is_option & ~is_future
    df.loc[is_stock, 'Security_Type'] = 'Stock'
    df.loc[is_stock, 'Underlying'] = df['Symbol']
    df.loc[is_stock, 'Option_Type'] = 'STOCK'
    
    is_div = df['Action'].str.contains('DIVIDEND RECEIVED|REINVEST|Cash Dividend|Non-Qualified Div|Dividend|Return of Capital', case=False, na=False)
    df.loc[is_div, 'Security_Type'] = 'Dividend'
    df.loc[is_div, 'Option_Type'] = 'DIV'

    def clean_action(action):
        act_upper = action.upper()
        
        # 1. Handle Dividends
        if 'DIVIDEND RECEIVED' in act_upper: return 'DIV'
        if 'REINVEST' in act_upper: return 'DRIP'
        if 'RETURN OF CAPITAL' in act_upper: return 'DIV'
        if 'DIVIDEND' in act_upper: return 'DIV'

        # --- ADDED FOR SCHWAB MAPPING ---
        if 'CASH DIVIDEND' in act_upper: return 'DIV'
        if 'NON-QUALIFIED DIV' in act_upper: return 'DIV'

        # --- ADDED FOR Etrade MAPPING ---
        if 'DIVIDEND' in act_upper: return 'DIV'

        # 2. Distinguish between Assignment types
        # Check for the share purchase row FIRST
        if 'BOUGHT ASSIGNED' in act_upper: 
            return 'BOT' # Map this to your standard Buy logic

        if 'SOLD ASSIGNED CALLS' in act_upper:
            return 'SLD' # This is the manual marker for the share sale from assignment
        
        # Check for the pure Option Assignment row
        if 'ASSIGNED' in act_upper or 'ASSIGNMENT' in act_upper: 
            return 'BOT-C' # Map this to a Buy to Close since it's the closing of the option leg

        if 'EXPIRED' in act_upper:
            return 'EXP-C'

        # 2. Tastytrade Mapping
        if 'BUY_TO_OPEN' in act_upper: return 'BOT-O'
        if 'SELL_TO_OPEN' in act_upper: return 'SLD-O'
        if 'BUY_TO_CLOSE' in act_upper: return 'BOT-C'
        if 'SELL_TO_CLOSE' in act_upper: return 'SLD-C'
        
        # 3. Explicit Schwab Mapping
        if 'BUY TO OPEN' in act_upper: return 'BOT-O'
        if 'SELL TO OPEN' in act_upper: return 'SLD-O'
        if 'BUY TO CLOSE' in act_upper: return 'BOT-C'
        if 'SELL TO CLOSE' in act_upper: return 'SLD-C'
        
        # 4. Explicit Fidelity Mapping
        if 'BOUGHT OPENING' in act_upper: return 'BOT-O'
        if 'SOLD OPENING' in act_upper: return 'SLD-O'
        if 'BOUGHT CLOSING' in act_upper: return 'BOT-C'
        if 'SOLD CLOSING' in act_upper: return 'SLD-C'
        if 'SOLD SHORT' in act_upper: return 'SLD-O'
        if 'BOUGHT SHORT COVER' in act_upper: return 'BOT-C'

        # 5. E*Trade Mapping
        if 'BOUGHT TO OPEN' in act_upper: return 'BOT-O'
        if 'SOLD SHORT' in act_upper: return 'SLD-O'
        if 'BOUGHT TO COVER' in act_upper: return 'BOT-C'
        if 'SOLD TO CLOSE' in act_upper: return 'SLD-C'

        # 6. Standard Stock & Futures Trades (Catch-all for simple BOUGHT/SOLD/BUY/SELL)
        if 'BUY' == act_upper: return 'BOT'
        if 'SELL' == act_upper: return 'SLD'        
        if 'BOUGHT' in act_upper or 'BOT' in act_upper: return 'BOT'
        if 'SOLD' in act_upper or 'SLD' in act_upper: return 'SLD'

        # If it's not one of the above, we don't want to guess.
        return 'OTHER'

    df['Setup_Action'] = df['Action'].apply(clean_action)
    trades_added_count = 0

    # Newer Fidelity files list the option side of a call assignment as its
    # own "ASSIGNED" row, next to the "YOU SOLD ASSIGNED CALLS" share sale.
    # When that row is in the file, it already closes the call, so the
    # interceptor below must not add a second closing leg.
    def _is_option_assigned_row(action):
        a = str(action or '').upper()
        return ('ASSIGNED' in a or 'ASSIGNMENT' in a) and 'SOLD ASSIGNED' not in a \
            and 'BOUGHT ASSIGNED' not in a
    assigned_option_rows = {
        (str(r['Underlying']).upper(), str(r['Run Date']))
        for _, r in df.iterrows()
        if _is_option_assigned_row(r.get('Action'))
    }

    # --- STEP 3: DB SAVE ---
    for index, row in df.iterrows():
        entry_date_py = pd.to_datetime(row['Run Date']).to_pydatetime()
        qty = abs(float(row['Quantity'])) if float(row['Quantity']) != 0 else 1.0
        raw_action = str(row.get('Action', '')).upper()

        # Dividend & Futures/Stock Logic
        # Checking for "BOUGHT" first prevents ETFs with "Dividend" in the name from being caught here
        if "BOUGHT" in raw_action or "SOLD" in raw_action or "BUY" in raw_action or "SELL" in raw_action:
             trade_status, realized_pnl, exit_date_val, current_option_type = 'Open', None, None, row['Option_Type']
        elif any(kw in raw_action for kw in ["DIVIDEND RECEIVED", "CASH DIVIDEND", "DIVIDEND", "NON-QUALIFIED DIV", "RETURN OF CAPITAL"]):
            trade_status, realized_pnl, exit_date_val, current_option_type = 'Closed', float(row['Amount']), entry_date_py, 'DIV'
        elif "REINVEST" in raw_action:
            trade_status, realized_pnl, exit_date_val, current_option_type = 'Open', 0.0, None, 'DRIP'
        else:
            trade_status, realized_pnl, exit_date_val, current_option_type = 'Open', None, None, row['Option_Type']

        # 2. INSERT THE DYNAMIC MAPPING HERE 🟢
        if current_option_type == 'DIV':
            final_strategy = 'Dividends'
        elif current_option_type == 'DRIP':
            final_strategy = 'Income'
        else:
            final_strategy = 'TBD'

        # --- 🟢 SURGICAL CALL ASSIGNMENT INTERCEPTOR ---
        if 'SOLD ASSIGNED CALLS' in raw_action and \
                (str(row['Underlying']).upper(), str(row['Run Date'])) not in assigned_option_rows:
            opt_qty = qty / 100 if qty >= 100 else qty
            
            # 1. Look for the 'Open' version of this contract already in your DB
            # We look for the same Underlying where status is 'Open'
            opening_leg = Trade.query.filter_by(
                user_id=user_id,
                underlying=row['Underlying'],
                status='Open',
                security_type='Option'
            ).first()

            # 2. IF-ELSE: If we find the opening leg, use its metadata. Else, use defaults.
            if opening_leg:
                found_exp = opening_leg.expiration_date
                found_strike = opening_leg.strike
                found_symbol = opening_leg.symbol
            else:
                found_exp = None
                found_strike = row['Price'] # Fallback to the assignment price
                found_symbol = row['Symbol']

            assigned_opt = Trade(
                user_id=user_id,
                account_id=account_id,
                batch_id=batch_id,
                broker=broker_name,
                underlying=row['Underlying'],
                security_type='Option',
                option_type='CALL',
                symbol=found_symbol,         # Pulled from DB
                strike=found_strike,         # Pulled from DB
                expiration_date=found_exp,   # Pulled from DB
                entry_date=entry_date_py,
                exit_date=exit_date_val,
                price=0.0,
                commission=0.0,
                fees=0.0,
                amount=0.0,
                net_pnl=None,
                quantity=opt_qty,
                num_transactions=opt_qty,
                status='Open',
                action='BOT-C',
                strategy=final_strategy,
                sort_id=row['Sort_ID']
            )
            db.session.add(assigned_opt)
            trades_added_count += 1 
        # --- 🏁 END CALL SURGICAL INTERCEPTOR ---

        # 🟢 Create the new trade with the CORRECTED MAPPING
        new_trade = Trade(
            user_id=user_id,
            account_id=account_id,
            batch_id=batch_id,
            broker=broker_name,
            underlying=row['Underlying'],
            security_type=row['Security_Type'], 
            option_type=current_option_type,
            symbol=row['Symbol'],
            strike=row['Strike'],  
            expiration_date=row.get('Expiration_Date'), 
            entry_date=entry_date_py,
            exit_date=exit_date_val,
            price=row['Price'], 
            commission=row['Commission'],
            fees=row['Fees'],
            amount=row['Amount'],
            net_pnl=realized_pnl,
            quantity=qty,
            num_transactions=qty,
            status=trade_status,
            action=row['Setup_Action'], # This saves BOT, SLD, or DIV to the 'action' column
            strategy=final_strategy,             # Keeps 'strategy' clean for your manual categories
            sort_id=row['Sort_ID']
        )
        db.session.add(new_trade)
        trades_added_count += 1

    # 🟢 STEP 4: CREATE THE HISTORY LOG ENTRY
    new_event = UploadEvent(
        user_id=user_id,             
        account_id=account_id,       
        batch_id=batch_id,
        filename=filename,
        trades_added=trades_added_count
    )
    db.session.add(new_event)

    # --- UPDATED AUTO-MERGE: WIDTH-AWARE FIFO ---
    all_new = [t for t in Trade.query.filter_by(batch_id=batch_id).order_by(Trade.id.asc()).all() 
               if str(t.option_type).upper() in ['PUT', 'CALL']]
    used_ids = set()

    closing_legs = [t for t in all_new if "-C" in (t.action or "")]
    
    for c_leg in closing_legs:
        if c_leg.id in used_ids: continue
        
        # --- NEW STEP 2: SMART PARTNER MATCHING ---
        # Instead of 'any' different strike, we look for the standard widths first ($1 or $0.50)
        potential_partners = [t for t in closing_legs if t.id != c_leg.id and t.id not in used_ids 
                             and t.underlying == c_leg.underlying
                             and t.expiration_date == c_leg.expiration_date 
                             and t.quantity == c_leg.quantity 
                             and t.strike != c_leg.strike]
        
        # Sort partners by proximity to the current strike (prioritize $1.00 or $0.50 widths)
        # This prevents a 65 from grabbing a 67 if a 64 or 66 is available.
        partner_c = None
        if potential_partners:
            partner_c = min(potential_partners, key=lambda x: abs(float(x.strike) - float(c_leg.strike)))

        if partner_c:
            # 3. FIFO Collection (Remains largely the same, but now uses the smarter partner)
            strike_a_opens = []
            strike_b_opens = []
            
            potential_opens = [t for t in all_new if "-O" in (t.action or "") and t.id not in used_ids]
            
            # Accumulate Strike A
            qty_found_a = 0
            for o in potential_opens:
                if (o.strike == c_leg.strike and 
                    o.underlying == c_leg.underlying and
                    o.expiration_date == c_leg.expiration_date):
                    strike_a_opens.append(o)
                    qty_found_a += o.quantity
                    if qty_found_a >= c_leg.quantity: break
            
            # Accumulate Strike B
            qty_found_b = 0
            for o in potential_opens:
                if (o.strike == partner_c.strike and 
                    o.underlying == partner_c.underlying and
                    o.expiration_date == partner_c.expiration_date):
                    strike_b_opens.append(o)
                    qty_found_b += o.quantity
                    if qty_found_b >= partner_c.quantity: break

            # 4. Strict Quantity Match
            if qty_found_a == c_leg.quantity and qty_found_b == partner_c.quantity:
                all_legs = strike_a_opens + strike_b_opens + [c_leg, partner_c]
                
                total_pnl = sum(l.amount for l in all_legs)
                total_comm = sum(l.commission or 0.0 for l in all_legs)
                total_fees = sum(l.fees or 0.0 for l in all_legs)

                # Create the Parent representing this specific closing event
                parent = Trade(
                    user_id=user_id, account_id=account_id, batch_id=batch_id,
                    broker=broker_name, underlying=c_leg.underlying, 
                    security_type='Option', option_type=c_leg.option_type, 
                    symbol=f"Merged {c_leg.underlying}",
                    quantity=c_leg.quantity, # e.g., 5.0
                    net_pnl=total_pnl, amount=total_pnl,
                    commission=total_comm, fees=total_fees,
                    strike=f"{c_leg.strike}/{partner_c.strike}",
                    expiration_date=c_leg.expiration_date,
                    entry_date=min(l.entry_date for l in all_legs),
                    exit_date=c_leg.entry_date,
                    status='Closed',
                    merged_children_ids=",".join([str(l.id) for l in all_legs])
                )
                db.session.add(parent)
                db.session.flush()
                
                # Mark all used legs as Merged
                for l in all_legs:
                    l.status = 'Merged'
                    l.merged_children_ids = f"PARENT:{parent.id}"
                    used_ids.add(l.id)

    db.session.commit()
    return True

# Helper function to generate chart URLs with cache buster
# This prevents the browser from showing the old image
def get_chart_url(base_name, ts):

    return url_for('static', filename=f'charts/{base_name}', v=ts)

def get_chart_path(app, filename):
    """Centralized helper to get the absolute path for saving charts."""
    chart_dir = os.path.join(app.root_path, 'static', 'charts')
    os.makedirs(chart_dir, exist_ok=True)
    return os.path.join(chart_dir, filename)

def _save_no_data_chart(app, filename=None):
    """
    Creates a 'No Data' placeholder. 
    If filename is provided, it saves that specific file.
    If no filename is provided, it saves a placeholder for all standard report charts.
    """
    output_files = [
        'reports_net_pnl_curve.png',
        'reports_gross_pnl_curve.png',
        'reports_win_loss_pie.png',       
        'reports_monthly_pnl_bar.png',
        'pnl_by_symbol.png',
        'reports_setup_pnl_bar.png',
        'tag_report_chart.png'
    ]

    # If a specific one-off filename is requested, prioritize that
    if filename:
        targets = [filename]
    else:
        targets = output_files

    plt.figure(figsize=(10, 6))
    plt.text(0.5, 0.5, 'No Closed Trade Data Found for Selected Period', 
             ha='center', va='center', fontsize=14, color='gray')
    plt.axis('off')
    
    for f_name in targets:
        path = get_chart_path(app, f_name)
        plt.savefig(path, bbox_inches='tight')
        
    plt.close()   

def draw_line_chart(app, dates, cumulative_values, title, filename, metric_label="Net PnL", is_dark=False):
    """The Master Engine for all equity curves and line charts with Light/Dark support."""
    if dates is None or len(dates) == 0:
        return _save_no_data_chart(app, filename)

    # Use subplots to get ax and fig for theme control
    fig, ax = plt.subplots(figsize=(10, 6))
    
    final_val = cumulative_values.iloc[-1] if hasattr(cumulative_values, 'iloc') else cumulative_values[-1]
    
    # 1. Theme and Colors
    if is_dark:
        apply_dark_theme(ax, fig)
        line_color = '#2ea043' if final_val >= 0 else '#da3633'
        zero_line_color = '#e6edf3'
        text_color = '#f0f6fc'
    else:
        fig.patch.set_facecolor('#ffffff')
        ax.set_facecolor('#ffffff')
        line_color = '#198754' if final_val >= 0 else '#dc3545'
        zero_line_color = 'black'
        text_color = 'black'
        ax.grid(True, linestyle=':', alpha=0.6)

    # 2. Plotting the Main Line and Fill
    ax.plot(dates, cumulative_values, color=line_color, linewidth=2, zorder=3)
    ax.fill_between(dates, cumulative_values, 0, color=line_color, alpha=0.15, zorder=2)
    ax.axhline(0, color=zero_line_color, linestyle='-', alpha=0.2 if not is_dark else 0.3)

    # 3. Titles and Labels
    ax.set_title(f"{title}: ${final_val:,.2f}", fontsize=13, pad=10, color=text_color)
    ax.set_ylabel(f"{metric_label} ($)", color=text_color if not is_dark else '#8b949e')

    # 4. Dynamic Date Formatting
    date_range = (dates.max() - dates.min()).days if hasattr(dates, 'max') else 30
    formatter = DateFormatter("%m-%d") if date_range <= 31 else DateFormatter("%m-%d-%Y")
    ax.xaxis.set_major_formatter(formatter)
    
    # Apply tick colors
    ax.tick_params(axis='both', colors=text_color if not is_dark else '#e6edf3')
    fig.autofmt_xdate()
    
    plt.tight_layout()
    
    # 5. Save with the 1px border logic
    plt.savefig(
        get_chart_path(app, filename), 
        bbox_inches='tight',
        facecolor=fig.get_facecolor(),
    )
    plt.close(fig)

def draw_bar_chart(app, labels, values, title, xlabel, ylabel, filename, figsize=(14, 6), is_dark=False, show_labels=False):
    """Master Engine for Bar Charts with toggleable Light/Dark modes."""
    # if not labels.any() or not values.any():
    #     return _save_no_data_chart(app, filename)

    # mask = values != 0
    # labels = labels[mask]
    # values = values[mask]

    # if len(values) == 0:
    #     return _save_no_data_chart(app, filename)

    # Change 1: Use len() instead of .any() for standard Python/Pandas compatibility
    if len(labels) == 0 or len(values) == 0:
        return _save_no_data_chart(app, filename)

    fig, ax = plt.subplots(figsize=figsize)
    
    # Define text and line colors based on theme
    text_color = '#e6edf3' if is_dark else 'black'
    
    if is_dark:
        apply_dark_theme(ax, fig)
        colors = ['#2ea043' if v > 0 else '#da3633' for v in values]
        zero_line_color = '#e6edf3'
    else:
        fig.patch.set_facecolor('#ffffff')
        ax.set_facecolor('#ffffff')
        colors = ['#198754' if v > 0 else '#dc3545' for v in values]
        zero_line_color = 'black'
        ax.grid(True, linestyle=':', alpha=0.6)

    # 🟢 Capture the bar container in a variable 'bars'
    bars = ax.bar(labels, values, color=colors)
    
    # 🟢 Add the labels on top of the bars
    # 2. Only run this if show_labels is True
    if show_labels:
        ax.bar_label(bars, fmt='$%.2f', padding=3, color=text_color, fontsize=10)

        # 🟢 Increase Y-limit slightly so labels aren't cut off at the top
        # if not values.empty:
        if len(values) > 0:
            # Increase the top of the chart by 15% to create head-room for the text
            ax.set_ylim(top=ax.get_ylim()[1] * 1.05)

    ax.axhline(0, color=zero_line_color, linestyle='-', alpha=0.2 if not is_dark else 0.3)
    
    ax.set_title(title, fontsize=13, pad=10, color='#f0f6fc' if is_dark else 'black')
    ax.set_xlabel(xlabel, color='#8b949e' if is_dark else 'black')
    ax.set_ylabel(ylabel, color='#8b949e' if is_dark else 'black')

    rotation = 45 if figsize[0] > 10 else 0 
    ax.tick_params(axis='x', rotation=rotation, colors=text_color)
    ax.tick_params(axis='y', colors=text_color)

    plt.tight_layout()
    
    plt.savefig(
        get_chart_path(app, filename), 
        bbox_inches='tight',
        facecolor=fig.get_facecolor(), 
    )
    plt.close(fig)

def apply_dark_theme(ax, fig):
    # 1. Background Colors
    dark_bg = '#0d1117'  # Card background
    fig.patch.set_facecolor(dark_bg)
    fig.patch.set_linewidth(1)
    fig.patch.set_edgecolor('#444444')
    ax.set_facecolor(dark_bg)

    # 2. Text and Label Colors
    text_color = '#e6edf3' # Off-white
    ax.title.set_color(text_color)
    ax.xaxis.label.set_color(text_color)
    ax.yaxis.label.set_color(text_color)
    ax.tick_params(axis='x', colors=text_color)
    ax.tick_params(axis='y', colors=text_color)

    # 3. Spines (Borders) and Grids
    grid_color = '#444444' # Your 1px border color
    for spine in ax.spines.values():
        spine.set_edgecolor(grid_color)
    
    ax.grid(True, linestyle='--', alpha=0.3, color=grid_color)

def draw_horizontal_bar_chart(app, labels, values, title, xlabel, ylabel, filename, figsize=(10, 8)):
    """Master Engine for Horizontal Bar Charts (ideal for many symbols)."""
    # Use .any() if they are numpy arrays, otherwise check length
    if len(labels) == 0 or len(values) == 0:
        return _save_no_data_chart(app, filename)

    # Dynamic height: Adjust based on number of items so bars don't get squashed
    # 0.4 inches per bar is usually the "sweet spot"
    num_items = len(labels)
    dynamic_height = max(6, num_items * 0.4)
    plt.figure(figsize=(figsize[0], dynamic_height))
    
    # Auto-color: Green for positive, Red for negative
    colors = ['#198754' if v > 0 else '#dc3545' for v in values]
    
    # barh swaps labels and values (y, width)
    plt.barh(labels, values, color=colors)

    # Vertical line at 0 for clear PnL separation
    plt.axvline(0, color='black', linestyle='-', alpha=0.3)
    
    plt.title(title, fontsize=13, pad=15)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)

    # Invert Y-axis so the first symbol in your data is at the top
    plt.gca().invert_yaxis()

    # Grid on X-axis (vertical lines) helps trace values to the bars
    plt.grid(True, axis='x', linestyle=':', alpha=0.6)
    
    plt.tight_layout()
    plt.savefig(get_chart_path(app, filename), bbox_inches='tight')
    plt.close()

def draw_pie_chart(app, values, labels, title, filename, is_dark=False):
    import numpy as np
    import matplotlib.pyplot as plt
    import math

    if not values or sum(values) == 0:
        return _save_no_data_chart(app, filename)

    # Automatically fetch symbol statuses inside the app context
    symbol_statuses = {}
    try:
        with app.app_context():
            symbol_statuses = {dt.symbol: dt.status for dt in DividendTracker.query.all()}
    except Exception:
        pass

    total = sum(values)
    
    # 1. Prepare ALL individual positions for the table (Sorted descending by value)
    all_positions = [{'label': l, 'val': v} for l, v in zip(labels, values)]
    all_positions.sort(key=lambda x: x['val'], reverse=True)

    # 2. Group Smaller Slices into 'Other' ONLY for the Pie Chart (keeps the pie readable)
    tickers = []
    other_subs = []
    other_total = 0

    for item in all_positions:
        pct = (item['val'] / total) * 100
        if pct > 1.7:
            tickers.append({'label': item['label'], 'val': item['val'], 'is_other': False})
        else:
            other_total += item['val']
            other_subs.append((item['label'], item['val']))
    
    tickers.sort(key=lambda x: x['val'], reverse=True)

    pie_items = list(tickers)
    if other_total > 0:
        pie_items.append({'label': 'Other', 'val': other_total, 'is_other': True, 'subs': other_subs})

    # 3. Setup Figure and Subplots (Pie on Left, Modern Table on Right)
    fig, (ax_pie, ax_table_box) = plt.subplots(1, 2, figsize=(15, 7.5), gridspec_kw={'width_ratios': [1, 1.4], 'wspace': 0.1})
    
    text_color = '#e6edf3' if is_dark else '#1f2328'
    sub_text_color = '#8b949e' if is_dark else '#656d76'
    bg_color = '#0d1117' if is_dark else '#ffffff'
    
    fig.patch.set_facecolor(bg_color)
    ax_pie.set_facecolor(bg_color)
    ax_table_box.set_facecolor(bg_color)
    ax_table_box.axis('off')

    cmap = plt.cm.get_cmap('tab20')
    
    # Assign consistent colors to ALL positions based on their index
    color_map = {pos['label']: cmap(i % 20) for i, pos in enumerate(all_positions)}
    color_map['Other'] = cmap(len(all_positions) % 20)

    # 4. Generate Pie Chart on Left Axis
    pie_values = [item['val'] for item in pie_items]
    pie_labels = [item['label'] for item in pie_items]
    pie_colors = [color_map.get(item['label'], cmap(0)) for item in pie_items]

    wedges, texts = ax_pie.pie(
        pie_values, 
        labels=pie_labels, 
        startangle=140, 
        colors=pie_colors,
        textprops={'fontsize': 9, 'weight': '500', 'color': text_color},
        wedgeprops={'linewidth': 1, 'edgecolor': bg_color}
    )
    
    for text in texts:
        text.set_color(text_color)

    # 5. Build 6-Column Table Data for ALL Individual Holdings (Left Side & Right Side)
    half_len = math.ceil(len(all_positions) / 2)
    left_side = all_positions[:half_len]
    right_side = all_positions[half_len:]
    
    while len(right_side) < len(left_side):
        right_side.append({'label': '', 'val': 0})

    table_data = []
    col_labels = ["Key", "Symbol", "%", "Key", "Symbol", "%"]

    for l_item, r_item in zip(left_side, right_side):
        l_sym = l_item['label']
        l_pct = f"{(l_item['val'] / total) * 100:.1f}%" if l_sym else ""
        l_key = "■" if l_sym else ""
        
        r_sym = r_item['label']
        r_pct = f"{(r_item['val'] / total) * 100:.1f}%" if r_sym else ""
        r_key = "■" if r_sym else ""
        
        table_data.append([l_key, l_sym, l_pct, r_key, r_sym, r_pct])

    # Draw the Table on the Right Axis
    table_cell_bg = '#161b22' if is_dark else '#f8fafc'
    table_header_bg = '#21262d' if is_dark else '#f1f5f9'
    border_color = '#30363d' if is_dark else '#e2e8f0'

    table = ax_table_box.table(
        cellText=table_data,
        colLabels=col_labels,
        loc='center',
        cellLoc='center'
    )
    
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    
    # Set column widths safely per cell
    col_widths = [0.08, 0.17, 0.17, 0.08, 0.17, 0.17]
    for (row_idx, col_idx), cell in table.get_celld().items():
        if col_idx < len(col_widths):
            cell.set_width(col_widths[col_idx])

    # Style table cells, modern zebra striping, and color key swatches
    for (row_idx, col_idx), cell in table.get_celld().items():
        cell.set_edgecolor(border_color)
        cell.set_linewidth(0.8)
        cell.set_height(0.045)
        
        if row_idx == 0:
            cell.set_facecolor(table_header_bg)
            cell.set_text_props(weight='bold', color=text_color, size=9.5)
        else:
            base_bg = bg_color if row_idx % 2 == 1 else table_cell_bg
            cell.set_facecolor(base_bg)
            cell.set_text_props(color=text_color)
            
            # Check if this row's symbol is marked as 'Hold'
            if col_idx in (1, 4):
                sym_text = cell.get_text().get_text()
                if symbol_statuses.get(sym_text) == 'Hold':
                    hold_bg = '#fff3cd' if not is_dark else '#3d3200'
                    cell.set_facecolor(hold_bg)
                    cell.set_text_props(color='#000000' if not is_dark else '#ffecb5', weight='bold')

            if col_idx in (0, 3):
                sym_col = col_idx + 1
                sym_text = table.get_celld()[(row_idx, sym_col)].get_text().get_text()
                
                if symbol_statuses.get(sym_text) == 'Hold':
                    hold_bg = '#fff3cd' if not is_dark else '#3d3200'
                    cell.set_facecolor(hold_bg)

                if sym_text in color_map:
                    rgba = color_map[sym_text]
                    cell.set_text_props(color=rgba, size=12, weight='bold')

    # 6. Title and Save 
    ax_pie.set_title(title, fontsize=16, fontweight='bold', color=text_color, pad=20)

    plt.savefig(
        get_chart_path(app, filename), 
        transparent=True, 
        facecolor=fig.get_facecolor(),
        bbox_inches='tight',
        pad_inches=0.3 
    )
    plt.close(fig)

def draw_daily_buys_chart(app, today_trades_data, filename, is_dark=False):
    import matplotlib.pyplot as plt
    import numpy as np
    import datetime
    
    if not today_trades_data:
        return _save_no_data_chart(app, filename)
        
    total_amount = sum(item['amount'] for item in today_trades_data)
    
    # Sort descending by amount
    today_trades_data.sort(key=lambda x: x['amount'], reverse=True)
    
    fig, (ax_donut, ax_table) = plt.subplots(1, 2, figsize=(14, 8), gridspec_kw={'width_ratios': [1, 1.2], 'wspace': 0.15})
    
    # Adapt to app's dark/light theme
    bg_color = '#0d1117' if is_dark else '#ffffff'
    text_color = '#e6edf3' if is_dark else '#1f2328'
    fig.patch.set_facecolor(bg_color)
    ax_donut.set_facecolor(bg_color)
    ax_table.set_facecolor(bg_color)
    ax_table.axis('off')
    
    cmap = plt.cm.get_cmap('tab20')
    colors = [cmap(i % 20) for i in range(len(today_trades_data))]
    
    amounts = [item['amount'] for item in today_trades_data]
    symbols = [item['symbol'] for item in today_trades_data]
    percentages = [(amt / total_amount) * 100 for amt in amounts]
    
    # Draw Donut Chart with Symbols as labels on the slices
    wedges, texts = ax_donut.pie(
        amounts,
        labels=symbols,
        startangle=140,
        colors=colors,
        textprops={'fontsize': 9, 'color': text_color, 'weight': '600'},
        wedgeprops=dict(width=0.4, edgecolor=bg_color, linewidth=1.5)
    )
    
    # Center Total Text
    ax_donut.text(0, 0.1, "TOTAL", ha='center', va='center', fontsize=12, fontweight='bold', color='#8b949e')
    ax_donut.text(0, -0.08, f"${total_amount:,.0f}", ha='center', va='center', fontsize=26, fontweight='bold', color='#238636' if not is_dark else '#3fb950')
    
    # Build Table Data
    table_data = []
    col_labels = ["SYMBOL", "SHARES", "AMOUNT", "% OF TOTAL"]
    
    for item, pct in zip(today_trades_data, percentages):
        table_data.append([
            item['symbol'],
            f"{item['shares']:,.0f}",
            f"${item['amount']:,.2f}",
            f"{pct:.1f}%"
        ])
        
    table = ax_table.table(
        cellText=table_data,
        colLabels=col_labels,
        loc='center',
        cellLoc='center'
    )
    
    table.auto_set_font_size(False)
    table.set_fontsize(9.5)
    
    # Column widths & cell styling matching theme
    col_widths = [0.22, 0.2, 0.3, 0.28]
    table_cell_bg = '#161b22' if is_dark else '#f8fafc'
    table_header_bg = '#21262d' if is_dark else '#f1f5f9'
    border_color = '#30363d' if is_dark else '#e2e8f0'

    for (row_idx, col_idx), cell in table.get_celld().items():
        if col_idx < len(col_widths):
            cell.set_width(col_widths[col_idx])
        cell.set_edgecolor(border_color)
        cell.set_linewidth(0.8)
        cell.set_height(0.045)
        
        if row_idx == 0:
            cell.set_facecolor(table_header_bg)
            cell.set_text_props(weight='bold', color='#238636' if not is_dark else '#3fb950', size=10)
        else:
            cell.set_facecolor(bg_color if row_idx % 2 == 1 else table_cell_bg)
            cell.set_text_props(color=text_color)
            
    # Header title with current date
    date_str = datetime.date.today().strftime('%B %d, %Y')
    fig.suptitle(f"{date_str} – ETF Buys Summary (All Symbols)", fontsize=18, fontweight='bold', color='#238636' if not is_dark else '#3fb950', y=0.93)
    
    plt.savefig(
        get_chart_path(app, filename),
        transparent=False,
        facecolor=fig.get_facecolor(),
        edgecolor='none',
        bbox_inches='tight',
        pad_inches=0.3
    )
    plt.close(fig)

# --- NEW: EQUITY CURVE CHART GENERATION (for /reports/overview) ---
def generate_report_charts(app, active_trades, chart_metric, start_date_str=None, end_date_str=None, win_percentage=None):
    
    sns.set_style('white')
    chart_dir = os.path.join(app.root_path, 'static', 'charts')
    os.makedirs(chart_dir, exist_ok=True)
    
    # --- HELPER FOR SAFE DATE PARSING ---
    def safe_parse_date(date_str, default_date):
        if not date_str or not isinstance(date_str, str) or not date_str.strip():
            return default_date
        try:
            return datetime.datetime.strptime(date_str, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            return default_date

    # 1. PREPARE DATA
    if not active_trades: 
        _save_no_data_chart(app)
        return

    closed_trades = [t for t in active_trades if t.net_pnl is not None]
    if not closed_trades:
        _save_no_data_chart(app) 
        return

    sorted_trades = sorted(
            closed_trades, 
            key=lambda t: (
                # 1. Fallback to entry_date if exit_date is None, 
                # then fallback to a very old date if BOTH are None
                t.exit_date or t.entry_date or datetime.datetime(1970, 1, 1), 
                
                # 2. Ensure sort_id is always an integer
                int(t.sort_id) if t.sort_id is not None else 0
            )
        )
        
    realized_pnl_data = []
    for t in sorted_trades:
        event_date = t.exit_date if t.exit_date is not None else t.entry_date
        realized_pnl_data.append({
            'pnl': t.net_pnl, 
            'sort_id': t.sort_id if t.sort_id is not None else 0, 
            'event_date': event_date,
            'commission': t.commission if t.commission is not None else 0.0,
            'fees': t.fees if t.fees is not None else 0.0
        })
   
    df_equity = pd.DataFrame(realized_pnl_data)
    df_equity['event_date'] = pd.to_datetime(df_equity['event_date'])
    df_equity = df_equity.sort_values(by=['event_date', 'sort_id'])

    # Determine fallback dates if strings are empty
    fallback_start = df_equity['event_date'].min().date() if not df_equity.empty else datetime.date.today()
    fallback_end = df_equity['event_date'].max().date() if not df_equity.empty else datetime.date.today()

    # Apply the safe parser
    filter_start_date = safe_parse_date(start_date_str, fallback_start)
    filter_end_date = safe_parse_date(end_date_str, fallback_end)

    # 2. PLOT GENERATION
    if chart_metric == 'Return Net $':
            # --- DATA PREP (Keep this here) ---
            df_equity_daily = df_equity.groupby('event_date')['pnl'].sum().reset_index()
            df_equity_daily.rename(columns={'pnl': 'Daily Net Pnl'}, inplace=True)
            df_equity_daily['event_date'] = pd.to_datetime(df_equity_daily['event_date']).dt.date

            all_dates = pd.date_range(start=filter_start_date, end=filter_end_date, freq='D').date
            all_dates_df = pd.DataFrame({'event_date': all_dates})
            
            df_equity_daily = all_dates_df.merge(df_equity_daily, on='event_date', how='left')
            df_equity_daily['Daily Net Pnl'] = df_equity_daily['Daily Net Pnl'].fillna(0)
            df_equity_daily['cumulative_net_pnl'] = df_equity_daily['Daily Net Pnl'].cumsum()
            
            # --- MASTER ENGINE CALL (Replaces all plt. lines) ---
            # --- GENERATE LIGHT VERSION ---
            draw_line_chart(
                app=app,
                dates=df_equity_daily['event_date'],
                cumulative_values=df_equity_daily['cumulative_net_pnl'],
                title='Cumulative Realized Net P&L',
                filename='reports_net_pnl_curve_light.png', # Added _light
                is_dark=False
            )
            # --- GENERATE DARK VERSION ---
            draw_line_chart(
                app=app,
                dates=df_equity_daily['event_date'],
                cumulative_values=df_equity_daily['cumulative_net_pnl'],
                title='Cumulative Realized Net P&L',
                filename='reports_net_pnl_curve_dark.png', # Added _dark
                is_dark=True
            )

    elif chart_metric == 'Win %':
            # --- DATA PREP ---
            # Using your existing win_percentage variable
            loss_percentage_value = 100 - win_percentage 
            sizes = [win_percentage, loss_percentage_value]
            labels = ['Wins', 'Losses']
            
            # --- MASTER ENGINE CALL ---
            draw_pie_chart(
                app=app,
                values=sizes,
                labels=labels,
                title=f'Win/Loss Trade Ratio (Overall: {win_percentage:.2f}%)',
                filename='reports_win_loss_pie.png'
            )

def create_symbol_pnl_chart(app, active_trades, start_date=str, end_date=str):
    # --- 1. DATA PREP ---
    df = pd.DataFrame([{'pnl': t.net_pnl, 'symbol': t.underlying} 
                       for t in active_trades if t.net_pnl is not None])

    # Group by symbol
    pnl_by_symbol = df.groupby('symbol')['pnl'].sum()

    # --- ADD THIS LINE TO GET THE TOTAL ---
    total_unique_symbols = len(pnl_by_symbol)

    # --- 2. TOP 40 FILTERING ---
    # Sort by absolute value to find the 40 biggest movers (winners AND losers)
    top_40 = pnl_by_symbol.abs().sort_values(ascending=False).head(40)
    
    # Filter original series to keep only these 40, then sort alphabetically
    final_data = pnl_by_symbol[top_40.index].sort_index()

    # --- ADD THIS LINE TO GET THE SHOWN COUNT ---
    shown_count = len(final_data)

    # --- 3. MASTER ENGINE CALL (Back to Vertical) ---
    draw_bar_chart(
        app=app,
        labels=final_data.index,
        values=final_data.values,       
        title=f'Top {shown_count} of {total_unique_symbols} Underlyings by Impact',
        xlabel='Underlying Symbol',
        ylabel='Total P&L ($)',
        filename='pnl_by_symbol.png',
        figsize=(12, 6) # Slightly wider to fit 40 bars comfortably
    )

def create_monthly_pnl_chart(df_monthly, pnl_metric, start_date_str, end_date_str, filename=None, is_dark=False):
    # 1. Standardize column name (as you had it)
    pnl_column_name = 'Net PnL'
    if df_monthly.columns[1] != pnl_column_name:
        df_monthly.rename(columns={df_monthly.columns[1]: pnl_column_name}, inplace=True)

    # --- ADD THIS: Ensure chronological order ---
    # We sort by the 'month' column so the chart reads left-to-right in time
    df_monthly.sort_values(by='month', ascending=True, inplace=True)

    # 2. Call the Master Engine
    # 1. Generate the Light Version
    draw_bar_chart(
        app=app,
        labels=df_monthly['month'],
        values=df_monthly[pnl_column_name],
        title='Net PnL by Month',
        xlabel='Month',
        ylabel=f'Total Monthly {pnl_column_name} ($)',
        filename='reports_monthly_pnl_bar_light.png', # Added _light suffix
        is_dark=False
    )

    # 2. Generate the Dark Version
    draw_bar_chart(
        app=app,
        labels=df_monthly['month'],
        values=df_monthly[pnl_column_name],
        title='Net PnL by Month',
        xlabel='Month',
        ylabel=f'Total Monthly {pnl_column_name} ($)',
        filename='reports_monthly_pnl_bar_dark.png',  # Added _dark suffix
        is_dark=True
    )

def create_yearly_pnl_chart(df_yearly, pnl_metric, start_date_str, end_date_str):
    # 1. Standardize column name
    pnl_column_name = 'Net PnL'
    # Ensure the second column is treated as our PnL value
    if df_yearly.columns[1] != pnl_column_name:
        df_yearly.rename(columns={df_yearly.columns[1]: pnl_column_name}, inplace=True)

    # 2. Ensure chronological order (Oldest Year on Left)
    df_yearly.sort_values(by='month', ascending=True, inplace=True)

    # 3. Generate the Light Version
    draw_bar_chart(
        app=app,
        labels=df_yearly['month'].astype(str), # Ensure years are strings for labels
        values=df_yearly[pnl_column_name],
        title='Net PnL by Year',
        xlabel='Year',
        ylabel=f'Total Yearly {pnl_column_name} ($)',
        filename='reports_yearly_pnl_bar_light.png',
        is_dark=False
    )

    # 4. Generate the Dark Version
    draw_bar_chart(
        app=app,
        labels=df_yearly['month'].astype(str),
        values=df_yearly[pnl_column_name],
        title='Net PnL by Year',
        xlabel='Year',
        ylabel=f'Total Yearly {pnl_column_name} ($)',
        filename='reports_yearly_pnl_bar_dark.png',
        is_dark=True
    )

def create_daily_pnl_chart(df_daily, pnl_metric, start_date_str, end_date_str):
    """
    df_daily expected to have columns: 'Day_Start' and 'Return Net PnL'
    """
    # 1. Standardize column name for the engine
    pnl_column_name = 'Net PnL'
    
    # Simple Month/Day label (e.g., "Jan 26")
    df_daily['chart_label'] = df_daily['Day_Start'].dt.strftime('%b %d')

    # --- Ensure chronological order (Left to Right) ---
    df_daily.sort_values(by='Day_Start', ascending=True, inplace=True)

    # 2. Call the Master Engine for both themes
    # Light Version
    draw_bar_chart(
        app=app,
        labels=df_daily['chart_label'],
        values=df_daily['Return Net PnL'],
        title='Net PnL by Day',
        xlabel='Trade Date',
        ylabel=f'Daily {pnl_column_name} ($)',
        filename='reports_daily_pnl_bar_light.png',
        is_dark=False
    )

    # Dark Version
    draw_bar_chart(
        app=app,
        labels=df_daily['chart_label'],
        values=df_daily['Return Net PnL'],
        title='Net PnL by Day',
        xlabel='Trade Date',
        ylabel=f'Daily {pnl_column_name} ($)',
        filename='reports_daily_pnl_bar_dark.png',
        is_dark=True
    )

def create_weekly_pnl_chart(df_weekly, pnl_metric, start_date_str, end_date_str):
    """
    df_weekly expected to have columns: 'Week_Start' and 'Return Net PnL'
    """
    # 1. Standardize column name for the engine
    pnl_column_name = 'Net PnL'
    
    # Calculate the Saturday Label for the X-Axis
    # We do this here to ensure the chart labels match your table exactly
    df_weekly['chart_label'] = (df_weekly['Week_Start'] + pd.Timedelta(days=6)).dt.strftime('%b %d')

    # --- Ensure chronological order (Left to Right) ---
    df_weekly.sort_values(by='Week_Start', ascending=True, inplace=True)

    # 2. Call the Master Engine for both themes
    # Light Version
    draw_bar_chart(
        app=app,
        labels=df_weekly['chart_label'],
        values=df_weekly['Return Net PnL'],
        title='Net PnL by Week',
        xlabel='Week Ending (Sat)',
        ylabel=f'Weekly {pnl_column_name} ($)',
        filename='reports_weekly_pnl_bar_light.png',
        is_dark=False
    )

    # Dark Version
    draw_bar_chart(
        app=app,
        labels=df_weekly['chart_label'],
        values=df_weekly['Return Net PnL'],
        title='Net PnL by Week',
        xlabel='Week Ending (Sat)',
        ylabel=f'Weekly {pnl_column_name} ($)',
        filename='reports_weekly_pnl_bar_dark.png',
        is_dark=True
    )

def create_strategy_pnl_chart(df_strategy, pnl_metric, start_date_str, end_date_str, chart_filename, is_dark=False):
    # 1. Standardize column names (Strategy name is col 0, PnL is col 1)
    pnl_col = 'Net PnL' if pnl_metric == 'Return Net $' else 'Gross PnL'
    df_strategy.rename(columns={
        df_strategy.columns[0]: 'strategy', 
        df_strategy.columns[1]: pnl_col
    }, inplace=True)

    # 2. Sort Alphabetically for a clean X-axis
    df_strategy = df_strategy.sort_values(by='strategy', ascending=True)
    
    # 3. Call Master Engine (Passing the is_dark flag)
    draw_bar_chart(
        app=app,
        labels=df_strategy['strategy'],
        values=df_strategy[pnl_col],
        title='Net PnL by Strategy',
        xlabel='Strategy',
        ylabel=f'Total {pnl_col} ($)',
        filename=chart_filename,
        is_dark=is_dark  # <--- Pass the theme toggle here
    )

def create_tag_pnl_chart(app, df_stats, chart_filename):
    if df_stats.empty:
        return

    # 1. Sort Alphabetically for consistency (optional but recommended)
    df_stats = df_stats.sort_values(by='Tag', ascending=True)

    # 2. MASTER ENGINE CALL
    draw_bar_chart(
        app=app,
        labels=df_stats['Tag'],
        values=df_stats['Return Net PnL'],
        title='Net PnL by Tag',
        xlabel='Tags',
        ylabel='Net PnL ($)',
        filename=chart_filename
    )

def create_dividend_charts(app, all_div_trades, start_date, end_date):
    """
    Standard pattern: Generates both light and dark versions internally.
    Forces all 12 months to show if the range covers a full year.
    """
    # 1. Prepare Data
    data = []
    for t in all_div_trades:
        income = t.net_pnl or t.amount or t.price or 0
        trade_date = t.exit_date or t.entry_date
        if trade_date:
            data.append({
                'month': trade_date.strftime('%Y-%m'),
                'amount': income
            })

    # Create the DataFrame from actual trade data
    df = pd.DataFrame(data)
    if not df.empty:
        df_monthly = df.groupby('month')['amount'].sum().reset_index()
    else:
        df_monthly = pd.DataFrame(columns=['month', 'amount'])

    # --- NEW: Force 12 Months Logic ---
    # Create a list of all months for the current year (e.g., '2026-01' through '2026-12')
    current_year = datetime.date.today().year
    all_months = [f"{current_year}-{month:02d}" for month in range(1, 13)]
    
    # Create a template DataFrame with all 12 months
    df_template = pd.DataFrame({'month': all_months})
    
    # Merge actual data into the template, filling missing months with 0
    df_final = pd.merge(df_template, df_monthly, on='month', how='left').fillna(0)
    # ----------------------------------

    # 2. Call the Master Engine twice
    # We use the 'month' column which now contains all 12 entries
    
    # Light Version
    draw_bar_chart(
        app=app,
        labels=df_final['month'],
        values=df_final['amount'],
        title=f'Monthly Dividend Income ({current_year})',
        xlabel='Month',
        ylabel='Total Income ($)',
        filename='div_by_month_light.png',
        is_dark=False
    )

    # Dark Version
    draw_bar_chart(
        app=app,
        labels=df_final['month'],
        values=df_final['amount'],
        title=f'Monthly Dividend Income ({current_year})',
        xlabel='Month',
        ylabel='Total Income ($)',
        filename='div_by_month_dark.png',
        is_dark=True
    )

def get_treemap_colors(pnl):
    # --- GREEN BUCKETS (4 Shades) ---
    if pnl >= 1000:
        return '#089950'  # Level 4: Brightest Green ($1000+ Profit)
    elif 500 <= pnl < 1000:
        return '#056636'  # Level 3: Medium-Bright Green ($500-$999 Profit)
    elif 250 <= pnl < 500:
        return '#134d31'  # Level 2: NEW Forest Green ($250-$499 Profit)
    elif 0 <= pnl < 250:
        return '#1a3326'  # Level 1: Darkest Green ($0-$249 Profit)

    # --- BREAKEVEN BUCKET ---
    elif pnl == 0:
        return '#555555'  # Breakeven: Neutral Gray
    
    # --- RED BUCKETS (4 Shades) ---
    elif -250 <= pnl < 0:
        return '#801922'  # Level 1: Deep Red ($0-$249 Loss)
    elif -500 < pnl <= -250:
        return '#880808'  # Level 2: Blood Red ($250-$499 Loss)
    elif -1000 < pnl <= -500:
        return '#b22833'  # Level 3: Medium-Deep Red ($500-$999 Loss)
    else: # pnl <= -1000
        return '#F23645'  # Level 4 ($1000+ Loss)

def draw_symbol_treemap(app, df_symbols, filename, sort_by='Trade Count', is_dark=False):
    if df_symbols.empty:
        return _save_no_data_chart(app, filename)

    # --- THEME OVERRIDES ---
    if is_dark:
        bg_color = '#0d1117'  # GitHub Dark style
        text_color = '#f0f6fc'
        swatch_label_color = '#8b949e'
        edge_color = 'white' # Hide borders against background
    else:
        bg_color = 'white'
        text_color = 'black'
        swatch_label_color = '#555555'
        edge_color = 'white'

    # --- DATA PREP (Your Existing Logic) ---
    # Work on our own copy: callers often pass a slice (e.g. one heatmap page via
    # .iloc), and adding a column to a slice triggers pandas' SettingWithCopyWarning.
    df_symbols = df_symbols.copy()
    if sort_by == 'PnL':
        df_symbols['size_metric'] = df_symbols['net_pnl'].abs()
        title_text = "Symbol Heatmap (Size: PnL Magnitude | Color: PnL)"
    else:
        df_symbols['size_metric'] = df_symbols['count']
        title_text = "Symbol Heatmap (Size: Trade Count | Color: PnL)"

    df_symbols = df_symbols.sort_values(by='size_metric', ascending=False)
    sizes = df_symbols['size_metric'].values

    labels = []
    for s, c, v in zip(df_symbols['underlying'], df_symbols['count'], df_symbols['net_pnl']):
        pnl_str = f"+${v:,.0f}" if v > 0 else f"-${abs(v):,.0f}"
        if v == 0: pnl_str = "$0"
        labels.append(f"{s}\n{c} trades\n{pnl_str}")

    # Create figure with the theme-aware facecolor AND the #444 border
    fig = plt.figure(figsize=(20, 9), facecolor=bg_color, linewidth=2, edgecolor='#444444')
    ax = fig.add_subplot(111)
    ax.set_facecolor(bg_color)
    
    colors = [get_treemap_colors(v) for v in df_symbols['net_pnl']]

    # Main Treemap
    squarify.plot(sizes=sizes, label=labels, color=colors, alpha=1.0,
                  pad=False, edgecolor=edge_color, linewidth=0.5, ax=ax,
                  text_kwargs={'fontsize': 9, 'fontweight': 'bold', 'color': 'white'})

    plt.title(title_text, fontsize=14, pad=20, color=text_color)
    plt.axis('off') 
    plt.gca().invert_yaxis()

    # --- SWATCH BAR (Updated for Theme) ---
    swatch_colors = ['#F23645', '#b22833', '#880808', '#801922', '#555555', '#1a3326', '#134d31', '#056636', '#089950']
    cax = fig.add_axes([0.35, 0.05, 0.3, 0.025]) 
    
    for i, col in enumerate(swatch_colors):
        cax.barh(0, 1, left=i, color=col, edgecolor=edge_color, linewidth=0.5)
    
    cax.set_facecolor(bg_color)
    cax.set_yticks([])
    cax.set_xticks([0, 4.5, 9])
    cax.set_xticklabels(['− LOSS', '0', 'PROFIT +'], fontsize=10, fontweight='bold', color=swatch_label_color)
    
    for spine in cax.spines.values():
        spine.set_visible(False)
    cax.tick_params(length=0)

    plt.subplots_adjust(bottom=0.12)
    
    # Final Save: ensure we don't crop the new border
    plt.savefig(
        get_chart_path(app, filename), 
        bbox_inches='tight', 
        pad_inches=0.1,      # Added slight padding so the border isn't cut off
        facecolor=fig.get_facecolor(),
        edgecolor=fig.get_edgecolor() # This tells Matplotlib to actually draw the #444 edge
    )
    plt.close()

# Helper function for trade status conversion
def get_simplified_status(trade_object):

    # 1. Check for Open Trades first
    status = getattr(trade_object, 'status', 'Closed')
    
    if status == 'Open':
        return 'Open'

    # 2. Handle Closed Trades based on PnL
    pnl = getattr(trade_object, 'net_pnl', 0)
    
    if pnl is None:
        return 'Closed' 
        
    BE_THRESHOLD = 0.01 
    
    if pnl > BE_THRESHOLD:
        return 'Win'
    elif pnl < -BE_THRESHOLD:
        return 'Loss'
    else:
        return 'BE'

def calculate_quick_filter_dates(filter_name, tz=None):
    # If a timezone is provided, use it. Otherwise, use server time.
    if tz:
        today = datetime.datetime.now(tz).date()
    else:
        today = datetime.date.today()
        
    start_date = None
    end_date = None
    
    if filter_name == 'Today':
        start_date = today
        end_date = today
    elif filter_name == 'Yesterday':
        yesterday = today - datetime.timedelta(days=1)
        start_date = yesterday
        end_date = yesterday
    elif filter_name == 'Last 7 Days':
        start_date = today - datetime.timedelta(days=7)
        end_date = today
    elif filter_name == 'This Month':
        start_date = today.replace(day=1)
        # Calculate the last day of the current month (28, 29, 30, or 31)
        last_day = calendar.monthrange(today.year, today.month)[1]
        end_date = today.replace(day=last_day)
    elif filter_name == 'Last Month':
        first_day_this_month = today.replace(day=1)
        end_date = first_day_this_month - datetime.timedelta(days=1)
        start_date = end_date.replace(day=1)
    elif filter_name == 'Year to Date':
        start_date = today.replace(month=1, day=1)
        end_date = today
    elif filter_name == 'This Year':
        # Start at Jan 1st of the current year
        start_date = datetime.date(today.year, 1, 1)
        # End at Dec 31st of the current year
        end_date = datetime.date(today.year, 12, 31)
    elif filter_name == 'Last Year':
        last_year = today.year - 1
        start_date = datetime.date(last_year, 1, 1)
        end_date = datetime.date(last_year, 12, 31)
    elif filter_name == 'All Years':
        start_date = None  # Leave None to fetch earliest possible trade
        end_date = today   # End date is today (or can be None if you prefer no end limit)
    
    # Format dates as strings for the query and template
    start_date_str = start_date.strftime('%Y-%m-%d') if start_date else None
    end_date_str = end_date.strftime('%Y-%m-%d') if end_date else None
    
    return start_date_str, end_date_str

def load_dividend_history():
    """Past monthly dividend totals from dividend_history.json in the data folder.

    Returns {year (int): {"January": amount, ...}}. Missing or unreadable file -> {}.
    """
    path = os.path.join(app_config.DATA_DIR, "dividend_history.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        return {int(y): {str(m): float(v) for m, v in months.items()} for y, months in raw.items()}
    except Exception as exc:
        print(f"Could not read {path}: {exc}")
        return {}


def apply_global_filters(query, ignore_dates=False, is_dividend_detail=False):
    # ==========================================
    # 0. ACCOUNT & USER FILTERING
    # ==========================================
    # 1. Try URL first, then Session
    # We use the name 'account_id' so the rest of the function doesn't break
    account_id = request.args.get('account_id')
    session_account_name = session.get('active_account', 'ALL')
    
    # 1. ALWAYS filter by current user
    query = query.filter(Trade.user_id == current_user.id)

    # 2. Apply specific account filter logic
    if account_id and account_id not in ['all', 'None', '', 'ALL']:
        # If we have an ID in the URL, use it directly
        query = query.filter(Trade.account_id == account_id)
    elif session_account_name and session_account_name not in ['all', 'None', '', 'ALL']:
        # If no URL ID, find matching account IDs for the Name(s) in the session
        if isinstance(session_account_name, list):
            acct_names = [str(n).strip() for n in session_account_name if str(n).strip() and str(n).strip().upper() != 'ALL']
        else:
            acct_names = [p.strip() for p in str(session_account_name).split(',') if p.strip() and p.strip().upper() != 'ALL']

        if acct_names:
            matched_accounts = Account.query.filter(
                Account.name.in_(acct_names),
                Account.user_id == current_user.id
            ).all()

            if matched_accounts:
                matched_ids = [acc.id for acc in matched_accounts]
                account_id = matched_ids[0] if len(matched_ids) == 1 else matched_ids
                query = query.filter(Trade.account_id.in_(matched_ids))

    # ==========================================
    # 1. Capture names from the URL
    # ==========================================
    status_f = request.args.get('status_filter', 'ALL')
    # Use getlist to capture multiple checkboxes; fallback to 'ALL' if empty
    strategy_f = request.args.getlist('strategy_filter') or request.args.getlist('strategy')   
    underlying_f = request.args.getlist('underlying_filter')
    tag_f = request.args.getlist('tag_filter')    
    quick_f = request.args.get('quick_filter', '')
    start_str = request.args.get('start_date', '')
    end_str = request.args.get('end_date', '')

    # Standardize 'ALL' for list-based filters
    if not strategy_f or 'ALL' in strategy_f: strategy_f = 'ALL'
    if not underlying_f or 'ALL' in underlying_f: underlying_f = 'ALL'
    if not tag_f or 'ALL' in tag_f: tag_f = 'ALL'

    # ==========================================
    # 2. Apply Column Filters (Status, Strategy)
    # ==========================================
    BE_THRESHOLD = 0.01 

    # --- Status Logic ---
    if status_f and status_f != 'ALL':
        from sqlalchemy import or_, and_, not_
        is_not_child = or_(
            Trade.merged_children_ids == None,
            Trade.merged_children_ids == '',
            not_(Trade.merged_children_ids.like('PARENT:%'))
        )
        
        # We always want to allow children (PARENT:%) so the expansion toggle works.
        # The first part of the 'or_' filters the main list rows.
        if status_f == 'Open':
            query = query.filter(or_(
                and_(Trade.status == 'Open', is_not_child),
                Trade.merged_children_ids.like('PARENT:%')
            ))
        elif status_f == 'Closed':
            query = query.filter(or_(
                and_(Trade.status != 'Open', is_not_child),
                Trade.merged_children_ids.like('PARENT:%')
            ))
        elif status_f == 'Win':
            query = query.filter(or_(
                and_(Trade.status != 'Open', Trade.net_pnl > BE_THRESHOLD, is_not_child),
                Trade.merged_children_ids.like('PARENT:%')
            ))
        elif status_f == 'Loss':
            query = query.filter(or_(
                and_(Trade.status != 'Open', Trade.net_pnl < -BE_THRESHOLD, is_not_child),
                Trade.merged_children_ids.like('PARENT:%')
            ))
        elif status_f == 'BE':
            query = query.filter(or_(
                and_(Trade.status != 'Open', Trade.net_pnl >= -BE_THRESHOLD, Trade.net_pnl <= BE_THRESHOLD, is_not_child),
                Trade.merged_children_ids.like('PARENT:%')
            ))
    
    # --- Strategy Filter ---
    if strategy_f != 'ALL':
        # strategy_f is now guaranteed to be a list because of getlist above
        query = query.filter(Trade.strategy.in_(strategy_f))

    # --- Underlying/Tag Filters ---
    if underlying_f != 'ALL':
        query = query.filter(Trade.underlying.in_(underlying_f))
    if tag_f != 'ALL':
        from sqlalchemy import or_
        tag_conditions = [Trade.tags.contains(t) for t in tag_f]
        query = query.filter(or_(*tag_conditions))

    # ==========================================
    # 3. Apply Date Filters (3-Way Default)
    # ==========================================
    from sqlalchemy import func
    import pytz
    local_tz = pytz.timezone('US/Eastern')

    # Determine the correct default string based on the current page
    if request.endpoint == 'reports_dividend':
        default_period = 'This Year'
    elif is_dividend_detail or request.endpoint in ['reports_overview', 'reports_monthly']:
        default_period = 'Year to Date'
    elif request.endpoint in ['reports_open_positions', 'reports_yearly']:
        default_period = 'All Years'
    elif request.endpoint == 'dashboard' or request.path == '/':
        default_period = 'Today'
    elif request.endpoint in ['monthly_report_detail', 'reports_dividend_monthly']:
        ignore_dates = True 
        default_period = 'Custom'
    else:
        default_period = 'This Month'

    # 1. Determine which filter label we are using
    quick_f = request.args.get('quick_filter')

    if request.endpoint == 'monthly_report_detail':
        ignore_dates = True
        quick_f = quick_f or 'Custom'
    else:
        quick_f = quick_f or default_period

    # 2. HANDLE THE DATE STRINGS
    # We need to decide: Calculate new dates? Or use the ones from the URL?
    if quick_f == 'All Years':
        start_str, end_str = None, None
    
    elif quick_f == 'Custom Range':
        # --- THE FIX ---
        # Do NOT call calculate_quick_filter_dates.
        # We keep the start_str and end_str we got from request.args.get at the top.
        pass 

    else:
        # For 'Today', 'Last Month', etc., calculate the new strings
        start_str, end_str = calculate_quick_filter_dates(quick_f, tz=local_tz)

    # 3. CONVERT TO DATE OBJECTS (For the filters dictionary later)
    start_dt = datetime.datetime.strptime(start_str, '%Y-%m-%d').date() if start_str else None
    end_dt = datetime.datetime.strptime(end_str, '%Y-%m-%d').date() if end_str else None

    # 4. APPLY THE SQL FILTER
    if not ignore_dates and start_str and end_str:
        from sqlalchemy import or_, and_, cast, Integer

        # A. KEEP THIS: Defines what matches the date range
        date_logic = or_(
            and_(
                Trade.status != 'Open',
                Trade.status != 'Merged',
                func.date(Trade.exit_date) >= start_str,
                func.date(Trade.exit_date) <= end_str
            ),
            and_(
                Trade.status == 'Open',
                func.date(Trade.entry_date) >= start_str,
                func.date(Trade.entry_date) <= end_str
            )
        )

        # B. NEW: Define the Family ID logic
        # This identifies the "Household" for every row
        row_family_id = db.case(
            (Trade.merged_children_ids.like('PARENT:%'), 
             cast(func.substr(Trade.merged_children_ids, 8), Integer)),
            else_=Trade.id
        )

        # C. NEW: The Subquery
        # "Get a list of Family IDs where at least one member matches the date"
        matching_families = (
            db.select(row_family_id)
            .filter(date_logic)
            .scalar_subquery()
        )

        # D. THE NEW FILTER:
        # Instead of filtering rows, we filter families.
        query = query.filter(row_family_id.in_(matching_families))

    # ==========================================
    # 4. Final Return Dictionary (With Sidebar Lists)
    # ==========================================
    filters_applied = (
        status_f != 'ALL' or 
        strategy_f != 'ALL' or 
        underlying_f != 'ALL' or 
        tag_f != 'ALL' or 
        (account_id and account_id not in ['all', 'ALL', 'None', ''])
    )

    # Centralized queries for base.html dropdowns
    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(Trade.user_id == current_user.id, Trade.strategy != None, Trade.strategy != '').order_by(Trade.strategy)
    ).scalars().all()
    
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().filter(Trade.user_id == current_user.id, Trade.underlying != None, Trade.underlying != '').order_by(Trade.underlying)
    ).scalars().all()

    # 🟢 If quick_f is empty but we have dates, try to reverse-engineer the label 
    # so the UI dropdown doesn't look blank
    if not quick_f or quick_f == '':
        if start_str == end_str and start_str == (datetime.date.today() - datetime.timedelta(days=1)).strftime('%Y-%m-%d'):
            quick_f = 'Yesterday'
        elif start_str == end_str and start_str == datetime.date.today().strftime('%Y-%m-%d'):
            quick_f = 'Today'
        else:
            quick_f = 'Custom' # Fallback so it's not empty

    filters = {
        'current_account': account_id,
        'current_status': status_f,
        'current_strategy': strategy_f, 
        'current_underlying': underlying_f,
        'current_tag_filter': tag_f,
        'quick_filter': quick_f,
        # 2. Old names (Now safe for 'All Years' / None values)
        'start_date': start_str if start_str else (start_dt.strftime('%Y-%m-%d') if start_dt else ''),
        'end_date': end_str if end_str else (end_dt.strftime('%Y-%m-%d') if end_dt else ''),
        'filters_applied': filters_applied,
        'unique_strategies': unique_strategies,
        'unique_underlyings': unique_underlyings
    }
    
    return query, filters

def pct_label(part, whole):
    """Percent with two decimals that never overstates: it reads 100.00% only when
    part == whole and 0.00% only when part == 0 (edge values are cut, not rounded)."""
    if not whole:
        return "0.00%"
    pct = part / whole * 100
    shown = round(pct, 2)
    if part < whole and shown >= 100:
        shown = math.floor(pct * 100) / 100
    if part > 0 and shown <= 0:
        shown = 0.01
    return f"{shown:.2f}%"


def get_detailed_performance_stats(all_trades, chart_metric='Return Gross $', start_date_str=None, end_date_str=None):
    # closed_trades = [t for t in all_trades if (t.status or "").lower() == 'closed']
    closed_trades = get_valid_closed_trades(all_trades)
    
    if not closed_trades:
            return {
                'has_data': False,
                'total_trades_value': 0,
                'options_quantity': 0,
                'total_net_pnl': 0.0,
                'total_gross_pnl': 0.0,
                'total_costs': 0.0,
                'win_percentage': "0.00%",
                'loss_percentage': "0.00%",
                'profit_factor': "0.00",
                'avg_win': 0.0,
                'avg_loss': 0.0,
                'gross_profit': 0.0,
                'gross_loss': 0.0,
                'biggest_win': 0.0,
                'biggest_loss': 0.0,
                'expectancy': 0.0,
                'expectancy_gross': 0.0,
                'expectancy_net': 0.0,
                'pnl_std_dev': 0.0,
                'sharpe_ratio': 0.0, 
                'sortino_ratio': 0.0,         
                'sqn': 0.0,
                'kelly': 0.0,
                'r_multiple': 0.0,
                'max_drawdown_val': 0.0,
                'recovery_factor': 0.0,
                'max_win_streak': 0,
                'max_loss_streak': 0,
                'avg_pnl_per_day': 0.0,
                'underlyings_count': 0,
                'chart_url': url_for('static', filename='charts/no_data.png'),
                'cache_buster': str(int(time.time()))
            }

    # BASIC CALCULATIONS
    pnl_list = [t.net_pnl for t in closed_trades]
    total_net_pnl_value = sum(pnl_list)

    options_quantity = sum(abs(t.quantity or 0) for t in closed_trades 
                          if str(t.option_type).upper() in ['PUT', 'CALL'])

    winning_trades = [t for t in closed_trades if t.net_pnl > 0]
    losing_trades = [t for t in closed_trades if t.net_pnl < 0]
    
    gross_profit = sum(t.net_pnl for t in winning_trades) if winning_trades else 0.0
    gross_loss = sum(t.net_pnl for t in losing_trades) if losing_trades else 0.0
    
    total_closed_trades = len(closed_trades)
    win_rate = (len(winning_trades) / total_closed_trades) if total_closed_trades > 0 else 0.0

    avg_win_val = (gross_profit / len(winning_trades)) if winning_trades else 0.0
    avg_loss_val = (gross_loss / len(losing_trades)) if losing_trades else 0.0
    biggest_win_val = max(pnl_list) if winning_trades else 0.0
    biggest_loss_val = min(pnl_list) if losing_trades else 0.0

    # ADVANCED METRICS (SQN, Kelly)

    pnl_std_dev = statistics.stdev(pnl_list) if len(pnl_list) > 1 else 0.0

    # 1. Sharpe and Sortino Ratios (daily, annualized)
    # Group net PnL by exit day. Every weekday from the first to the last
    # exit day counts, so days with no closed trade count as $0 (as brokers
    # do). Counting only days with a trade would overstate both ratios.
    #   Sharpe  = mean(daily PnL) / stdev(daily PnL) * sqrt(252)
    #   Sortino = mean(daily PnL) / downside deviation * sqrt(252), where
    #   downside deviation = sqrt(sum(min(day, 0)^2) / number of days).
    # Dollar based, no risk-free rate (the app doesn't know account size).
    # Needs at least 2 days; otherwise 0 (shown as N/A).
    avg_trade_pnl = (total_net_pnl_value / total_closed_trades) if total_closed_trades > 0 else 0.0
    daily_pnl_totals = {}
    for t in closed_trades:
        d = t.exit_date.date() if hasattr(t.exit_date, 'date') else t.exit_date
        if d is None:
            continue
        daily_pnl_totals[d] = daily_pnl_totals.get(d, 0.0) + (t.net_pnl or 0)
    if daily_pnl_totals:
        first_day, last_day = min(daily_pnl_totals), max(daily_pnl_totals)
        span = (last_day - first_day).days
        for i in range(span + 1):
            d = first_day + datetime.timedelta(days=i)
            if d.weekday() < 5 and d not in daily_pnl_totals:
                daily_pnl_totals[d] = 0.0
    daily_pnls = list(daily_pnl_totals.values())
    sharpe_ratio = 0.0
    sortino_ratio = 0.0
    if len(daily_pnls) > 1:
        daily_mean = statistics.mean(daily_pnls)
        daily_std = statistics.stdev(daily_pnls)
        if daily_std > 0:
            sharpe_ratio = (daily_mean / daily_std) * math.sqrt(252)
        downside_deviation = math.sqrt(sum(min(p, 0.0) ** 2 for p in daily_pnls) / len(daily_pnls))
        if downside_deviation > 0:
            sortino_ratio = (daily_mean / downside_deviation) * math.sqrt(252)

    sqn = ((total_net_pnl_value / total_closed_trades) / pnl_std_dev) * math.sqrt(total_closed_trades) if pnl_std_dev > 0 else 0.0

    win_loss_ratio = avg_win_val / abs(avg_loss_val) if avg_loss_val != 0 else 0.0
    kelly = win_rate - ((1 - win_rate) / win_loss_ratio) if win_loss_ratio != 0 else 0.0
    profit_factor_value = gross_profit / abs(gross_loss) if gross_loss != 0 else (gross_profit if gross_profit > 0 else 0.0)
    
    # STREAKS & DRAWDOWN
    # chronological_trades = sorted(closed_trades, key=lambda x: (x.entry_date or datetime.date.min, x.sort_id or 0))
    # Use Exit Date primarily (since streaks are realized on exit)
    # Fallback to Entry Date, then use ID as the ultimate tie-breaker
    chronological_trades = sorted(
        closed_trades, 
        key=lambda x: (
            x.exit_date or x.entry_date or datetime.date.min, 
            x.id or 0
        )
    )
    max_win_streak = 0; max_loss_streak = 0; curr_win = 0; curr_loss = 0; max_dd = 0.0; peak = 0.0; balance = 0.0
    
    for t in chronological_trades:
        pnl = t.net_pnl or 0
        balance += pnl
        if balance > peak: peak = balance
        dd = peak - balance
        if dd > max_dd: max_dd = dd
        
        if pnl > 0.01:
            curr_win += 1; curr_loss = 0
            if curr_win > max_win_streak: max_win_streak = curr_win
        elif pnl < -0.01:
            curr_loss += 1; curr_win = 0
            if curr_loss > max_loss_streak: max_loss_streak = curr_loss
        else:
            # OPTIONAL: Decide if a breakeven trade resets streaks. 
            # Usually, a wash (0.00) resets both streaks to 0.
            curr_win = 0
            curr_loss = 0
        
    # COSTS
    commissions = sum(t.commission or 0 for t in all_trades)
    fees = sum(t.fees or 0 for t in all_trades)
    total_costs = commissions + fees

    # --- CHARTING ---
    generate_report_charts(
        app, all_trades, chart_metric, start_date_str, end_date_str, (win_rate*100),
    )
    
    time_stamp = str(int(time.time()))

    chart_map = {
        'Return Gross $': 'reports_gross_pnl_curve.png',
        'Return Net $': 'reports_net_pnl_curve.png',
        'Win %': 'reports_win_loss_pie.png',
    }
    
    selected_filename = chart_map.get(chart_metric, 'reports_net_pnl_curve.png')
    
    # --- COST & GROSS PNL CALCULATIONS ---
    total_commissions_value = sum(t.commission for t in closed_trades if t.commission)
    total_fees_value = sum(t.fees for t in closed_trades if t.fees)
    realized_costs = sum((t.commission or 0) + (t.fees or 0) for t in closed_trades)
    
    # Calculate Total Gross PnL for the Return Gross $ card
    total_gross_pnl_value = total_net_pnl_value + realized_costs

    # --- EXPECTANCY: average PnL per closed trade ---
    # Total PnL / trades, so break-even ($0) trades count as $0, not as average losses.
    expectancy_net = (total_net_pnl_value / total_closed_trades) if total_closed_trades > 0 else 0.0
    expectancy_gross = (total_gross_pnl_value / total_closed_trades) if total_closed_trades > 0 else 0.0

    # --- AVG PNL PER DAY CALCULATION ---
    # 1. Use exit_date (so money realized today counts as today's work)
    # 2. Use .date() to strip timestamps so multiple scalps = 1 day
    # 3. Filter for 'closed' status within the current month/year view
    unique_trading_days = set()
    for t in closed_trades:
        # We only care about exits that happen in the report period
        if t.exit_date:
            # Strip the time so 10:00 AM and 2:00 PM are the same day
            d = t.exit_date.date() if hasattr(t.exit_date, 'date') else t.exit_date
            
            # This ensures those 2023 entry dates aren't used to calculate your average
            unique_trading_days.add(d)

    num_days = len(unique_trading_days) 
    avg_pnl_per_day = (total_net_pnl_value / num_days) if num_days > 0 else 0.0  

    # --- UNIQUE UNDERLYINGS TRADED ---
    # We look at the 'underlying' column of the trades currently being analyzed
    current_symbols = set(t.underlying for t in closed_trades if t.underlying)
    underlyings_count = len(current_symbols)

    # =========================================================
    # 🟢 STEP 2 NEW CODE: COMPILE ARRAY VECTORS FOR CHART.JS
    # =========================================================
    chart_dates = []
    chart_values = []
    monthly_totals = {}   # 'YYYY-MM' -> PnL for the Monthly PnL bars
    running_balance = 0.0

    for t in chronological_trades:
        # Determine whether to build the curve out of Net or Gross values based on the dropdown filter
        pnl = (t.net_pnl or 0) if chart_metric == 'Return Net $' else ((t.net_pnl or 0) + ((t.commission or 0) + (t.fees or 0)))
        running_balance += pnl
        
        event_date = t.exit_date or t.entry_date or datetime.date.min
        date_str = event_date.strftime("%Y-%m-%d") if hasattr(event_date, 'strftime') else str(event_date)
        
        chart_dates.append(date_str)
        chart_values.append(round(running_balance, 2))

        # Monthly PnL bars (Overview): same trades and same PnL as the curve,
        # so the bars always add up to the curve's last value.
        month_key = date_str[:7]
        monthly_totals[month_key] = monthly_totals.get(month_key, 0.0) + pnl

    # Fill in months with no trades as $0 so the bars show real gaps.
    monthly_labels, monthly_values = [], []
    if monthly_totals:
        first, last = min(monthly_totals), max(monthly_totals)
        y, m = int(first[:4]), int(first[5:7])
        while True:
            key = f"{y:04d}-{m:02d}"
            if key > last:
                break
            monthly_labels.append(key)
            monthly_values.append(round(monthly_totals.get(key, 0.0), 2))
            m += 1
            if m > 12:
                m, y = 1, y + 1

    # Serialize native lists directly to pure JSON strings
    import json
    chart_dates_json = json.dumps(chart_dates)
    chart_values_json = json.dumps(chart_values)
    # =========================================================

    return {
        'has_data': True,
        'total_trades_value': total_closed_trades,
        'options_quantity': options_quantity,
        'num_winning_trades': len(winning_trades),
        'num_losing_trades': len(losing_trades),
        'total_net_pnl': total_net_pnl_value,
        'total_gross_pnl': total_gross_pnl_value,
        'total_costs': (total_commissions_value + total_fees_value),
        'profit_factor': f"{profit_factor_value:.2f}" if isinstance(profit_factor_value, float) else profit_factor_value,
        'win_percentage': pct_label(len(winning_trades), total_closed_trades),
        'loss_percentage': pct_label(len(losing_trades), total_closed_trades),
        'avg_win': avg_win_val,
        'avg_loss': avg_loss_val,
        'gross_profit': gross_profit,
        'gross_loss': gross_loss,
        'biggest_win': biggest_win_val,
        'biggest_loss': biggest_loss_val,
        'expectancy': expectancy_net,
        'expectancy_net': expectancy_net,
        'expectancy_gross': expectancy_gross,
        'pnl_std_dev': pnl_std_dev,
        'sharpe_ratio': sharpe_ratio,  
        'sortino_ratio': sortino_ratio,
        'sqn': sqn,
        'kelly': kelly,
        'r_multiple': win_loss_ratio,
        'max_drawdown_val': max_dd,
        'recovery_factor': total_net_pnl_value / max_dd if max_dd > 0 else 0.0,
        'max_win_streak': max_win_streak,
        'max_loss_streak': max_loss_streak,
        'avg_pnl_per_day': avg_pnl_per_day,
        'underlyings_count': underlyings_count,

        # 🟢 Pass the live data streams down to the templates
        'chart_dates_json': chart_dates_json,
        'chart_values_json': chart_values_json,
        'monthly_pnl_labels_json': json.dumps(monthly_labels),
        'monthly_pnl_values_json': json.dumps(monthly_values),

        'chart_url': get_chart_url(selected_filename, time_stamp),
        'cache_buster': time_stamp
    }

def get_valid_closed_trades(all_trades):
    """
    Standardized filter: If a trade passes this, it's 'Closed'.
    This matches the logic in your Summary page.
    """
    return [
        t for t in all_trades 
        if t.net_pnl is not None and t.exit_date is not None
    ]

@app.after_request
def add_header(response):
    # This prevents the browser from caching pages
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# --- 3. FLASK ROUTES ---

@app.route('/')
@login_required
def index():
    # This ensures that visiting the base URL always takes you to your Dashboard
    return redirect(url_for('dashboard'))

@app.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(app.root_path, 'static'),
                               'favicon.ico', mimetype='image/vnd.microsoft.icon')

def owner_exists():
    """Each copy of Trader-Log has one owner: the account made on first start."""
    return User.query.first() is not None


def password_reset_file():
    """reset-password.txt in the data folder, or None. Also accepts
    reset-password.txt.txt (Windows hides extensions, so that's easy to make)."""
    try:
        for name in os.listdir(app_config.DATA_DIR):
            if name.lower().startswith("reset-password"):
                return os.path.join(app_config.DATA_DIR, name)
    except OSError:
        pass
    return None


def password_problem(password, confirm):
    if not password or len(password) < 6:
        return "Use a password of at least 6 characters."
    if password != confirm:
        return "The two passwords don't match."
    return None


def data_location_tools():
    """tools/data_location.py: finds Google Drive and saves the data-folder choice."""
    try:
        import data_location
    except ImportError:
        import sys
        sys.path.insert(0, os.path.join(app_config.CODE_DIR, "tools"))
        import data_location
    return data_location


def set_env_line(env_path, key, value, note):
    """Add KEY=value to a .env file unless KEY is already set there."""
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    if any(l.strip().upper().startswith(key + "=") for l in lines):
        return False
    lines += ["", f"# {note}", f"{key}={value}"]
    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).lstrip("\n") + "\n")
    return True


def drive_info():
    """What the welcome screen needs to know about Google Drive on this PC."""
    can_choose = bool(app_config.IS_DESKTOP and os.name == "nt" and not app_config.uses_chosen_data_dir())
    info = {"can_choose": can_choose, "installed": False, "folder": None, "has_data": False}
    if not can_choose:
        return info
    try:
        dl = data_location_tools()
        folder = dl.default_drive_folder()
        info.update(folder=folder,
                    installed=os.path.isdir(os.path.dirname(folder)),
                    has_data=os.path.exists(os.path.join(folder, dl.DB_NAME)))
    except Exception as exc:
        print(f"Could not look for Google Drive: {exc}")
    return info


@app.route('/welcome', methods=['GET', 'POST'])
def welcome():
    """First start: choose where to keep your data, then create your account."""
    if owner_exists():
        return redirect(url_for('login'))
    drive = drive_info()

    if request.method == 'POST':
        choice = request.form.get('where', 'local')
        if choice == 'drive' and drive["can_choose"] and drive["installed"]:
            dl = data_location_tools()
            folder = drive["folder"]
            os.makedirs(folder, exist_ok=True)
            # Each PC also keeps backups on its own disk, in case something goes wrong in Drive.
            set_env_line(os.path.join(folder, ".env"), "LOCAL_BACKUP_DIR",
                         r"%USERPROFILE%\TradingJournal-backups",
                         "Each PC also keeps backups on its own disk (added by the welcome screen)")
            dl.save_setting(folder)
            return render_template('welcome_restart.html', folder=folder, has_data=drive["has_data"])

        if request.form.get('backups_to_drive') and drive["installed"]:
            backup_dir = os.path.join(os.path.dirname(drive["folder"]), "TradingJournal-backups")
            set_env_line(os.path.join(app_config.DATA_DIR, ".env"), "BACKUP_DIR", backup_dir,
                         "Backups go to Google Drive (chosen on the welcome screen)")
            os.environ["BACKUP_DIR"] = backup_dir
        return redirect(url_for('register'))

    return render_template('welcome.html', drive=drive, data_dir=app_config.DATA_DIR)


# --- Demo data: try the app on made-up trades -------------------------------
SAMPLE_CSVS = ("demo-schwab-brokerage.csv", "demo-schwab-ira.csv")


def demo_can_start():
    """The demo button shows on the desktop app (not in the demo or a preview itself)."""
    return (app_config.IS_DESKTOP and os.getenv("TRADING_JOURNAL_DEMO") != "1"
            and os.getenv("TRADING_JOURNAL_PREVIEW") != "1")


@app.context_processor
def inject_demo_flags():
    return dict(demo_can_start=demo_can_start(), sample_csvs=SAMPLE_CSVS)


@app.route('/samples/<name>')
def sample_csv(name):
    """Made-up Schwab CSVs that anyone can import to try the app (samples/ folder)."""
    if name not in SAMPLE_CSVS:
        return "Not found", 404
    return send_from_directory(os.path.join(app_config.CODE_DIR, "samples"), name,
                               mimetype="text/csv", as_attachment=True)


def _open_in_mac_terminal(cmd, env):
    """Mac version of CREATE_NEW_CONSOLE: run cmd in its own Terminal window, so the
    demo has a window of its own to close, just like on Windows."""
    import shlex
    import subprocess
    import tempfile
    keep = ("TRADING_JOURNAL_DESKTOP", "PYINSTALLER_RESET_ENVIRONMENT")
    lines = ["#!/bin/bash", 'rm -f "$0"',  # this file is only needed once
             f"cd {shlex.quote(app_config.CODE_DIR)}"]
    lines += [f"export {k}={shlex.quote(env[k])}" for k in keep if k in env]
    lines.append("exec " + " ".join(shlex.quote(c) for c in cmd))
    fd, path = tempfile.mkstemp(prefix="TraderLog-demo-", suffix=".command")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o700)
    subprocess.Popen(["open", "-a", "Terminal", path], close_fds=True)


@app.route('/demo', methods=['POST'])
def start_demo():
    """Open a second copy of the app on made-up trades (launcher.py --demo).
    It has its own data folder, port and login, so it never touches the real data."""
    back = url_for('login') if owner_exists() else url_for('welcome')
    if owner_exists() and not current_user.is_authenticated:
        return redirect(back)
    if not demo_can_start():
        flash("The demo can only be started from the desktop app.", "warning")
        return redirect(back)
    import subprocess
    import sys
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--demo"]
    else:
        cmd = [sys.executable, os.path.join(app_config.CODE_DIR, "launcher.py"), "--demo"]
    # The demo picks its own folder and port; don't pass on this copy's choices.
    env = {k: v for k, v in os.environ.items()
           if k not in ("TRADING_JOURNAL_DATA", "TRADING_JOURNAL_PORT", "TRADING_JOURNAL_PREVIEW",
                        "BACKUP_DIR", "LOCAL_BACKUP_DIR", "LOCAL_WORKING_COPY")}
    # A frozen app starting another copy of itself must ask PyInstaller for a clean
    # start, or the new copy tries to reuse this one's temporary files.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    try:
        if sys.platform == "darwin":
            _open_in_mac_terminal(cmd, env)
        else:
            subprocess.Popen(cmd, env=env, cwd=app_config.CODE_DIR, creationflags=flags,
                             close_fds=True)
    except OSError as exc:
        flash(f"Could not start the demo: {exc}", "danger")
        return redirect(back)
    flash("The demo is opening in a new browser tab (the first time takes about 15 seconds). "
          "It runs in its own black window marked DEMO; close that window to quit it. "
          "Your own data isn't touched.", "info")
    return redirect(back)


@app.route('/register', methods=['GET', 'POST'])
def register():
    # Only the very first account can be created: the owner of this copy.
    if owner_exists():
        return redirect(url_for('login'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password') or ''
        problem = None if username else "Pick a username."
        problem = problem or password_problem(password, request.form.get('confirm') or '')
        if problem:
            flash(problem, "warning")
            return redirect(url_for('register'))

        owner = User(username=username, is_admin=True, is_std_user=False,
                     password_hash=generate_password_hash(password, method='pbkdf2:sha256'))
        db.session.add(owner)
        db.session.commit()
        login_user(owner)
        session['active_account'] = 'ALL'
        flash("Your account is ready. Next, add a trading account and upload your trades.", "success")
        return redirect(url_for('trading_accounts'))

    return render_template('register.html')


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    """Forgot your password? Put reset-password.txt in the data folder and restart.
    Anyone who can do that can already open the database file, so this gives
    away nothing extra."""
    owner = User.query.order_by(User.id).first()
    if not owner:
        return redirect(url_for('register'))
    if not password_reset_file():
        return render_template('reset_password.html', allowed=False,
                               data_dir=app_config.DATA_DIR)

    if request.method == 'POST':
        password = request.form.get('password') or ''
        problem = password_problem(password, request.form.get('confirm') or '')
        if problem:
            flash(problem, "warning")
            return redirect(url_for('reset_password'))
        owner.password_hash = generate_password_hash(password, method='pbkdf2:sha256')
        owner.is_2fa_enabled = False
        owner.otp_secret = None
        owner.backup_codes = None
        db.session.commit()
        try:
            os.remove(password_reset_file())
        except (OSError, TypeError):
            pass
        flash("Password changed and two-factor login turned off. Log in with your new password.", "success")
        return redirect(url_for('login'))

    return render_template('reset_password.html', allowed=True, username=owner.username)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if not owner_exists():
        return redirect(url_for('welcome'))

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        
        if user and user.check_password(password):
            # 🟢 Check if 2FA is active
            if user.is_2fa_enabled:
                session['temp_2fa_user_id'] = user.id
                return redirect(url_for('verify_2fa'))

            # If 2FA is NOT enabled, proceed with normal login
            login_user(user)
            session.pop('active_account', None)
            user.last_login = dt.now(timezone.utc)
            db.session.commit()
            flash("Logged in successfully!", "success")
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid username or password", "danger")
            
    return render_template('login.html')

@app.route('/verify-2fa', methods=['GET', 'POST'])
def verify_2fa():
    # Get the user ID we stored in the session during the login step
    user_id = session.get('temp_2fa_user_id')
    if not user_id:
        return redirect(url_for('login'))

    if request.method == 'POST':
        token = (request.form.get('token') or '').strip()
        user = User.query.get(user_id)
        
        if user and (user.verify_totp(token) or use_backup_code(user, token)):
            # SUCCESS: Clear the temp session and log them in for real
            session.pop('temp_2fa_user_id')
            login_user(user)
            
            # Carry over your standard login cleanup
            session.pop('active_account', None)
            user.last_login = dt.now(timezone.utc)
            db.session.commit()
            
            flash("2FA Verified!", "success")
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid 2FA code. Please try again.", "danger")

    return render_template('verify_2fa.html')

@app.route('/setup-2fa')
@login_required
def setup_2fa():
    # Only generate a secret if one doesn't exist
    if not current_user.otp_secret:
        current_user.otp_secret = pyotp.random_base32()
        db.session.commit()

    # Generate the QR code image
    uri = current_user.get_totp_uri()
    img = qrcode.make(uri)
    
    # Convert image to base64 string for the HTML template
    buffered = io.BytesIO()
    img.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode()
    
    return render_template('setup_2fa.html', qr_code=img_str)

@app.route('/enable-2fa', methods=['POST'])
@login_required
def enable_2fa():
    token = request.form.get('token')
    if current_user.verify_totp(token):
        current_user.is_2fa_enabled = True
        codes = new_backup_codes(current_user)
        db.session.commit()
        flash("Two-factor login is on.", "success")
        return render_template('backup_codes.html', codes=codes)
    
    flash("Invalid code. Please try scanning the QR code again.", "danger")
    return redirect(url_for('setup_2fa'))

def new_backup_codes(user, count=8):
    """Make one-time backup codes for when the authenticator app isn't at hand.
    Only their hashes are stored; the codes are shown once."""
    import secrets
    codes = [secrets.token_hex(4) for _ in range(count)]
    user.backup_codes = json.dumps([generate_password_hash(c, method='pbkdf2:sha256') for c in codes])
    return codes


def use_backup_code(user, code):
    """True (and the code is used up) if code is one of the user's backup codes."""
    code = (code or '').strip().lower().replace(' ', '').replace('-', '')
    if not code or not user.backup_codes:
        return False
    hashes = json.loads(user.backup_codes)
    for h in hashes:
        if check_password_hash(h, code):
            hashes.remove(h)
            user.backup_codes = json.dumps(hashes)
            db.session.commit()
            return True
    return False


@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    if request.method == 'POST':
        action = request.form.get('action')
        if not current_user.check_password(request.form.get('current_password') or ''):
            flash("Your current password isn't right.", "danger")
            return redirect(url_for('settings'))
        if action == 'change_password':
            password = request.form.get('password') or ''
            problem = password_problem(password, request.form.get('confirm') or '')
            if problem:
                flash(problem, "warning")
            else:
                current_user.password_hash = generate_password_hash(password, method='pbkdf2:sha256')
                db.session.commit()
                flash("Password changed.", "success")
        elif action == 'disable_2fa':
            current_user.is_2fa_enabled = False
            current_user.otp_secret = None
            current_user.backup_codes = None
            db.session.commit()
            flash("Two-factor login is off.", "info")
        elif action == 'new_backup_codes' and current_user.is_2fa_enabled:
            codes = new_backup_codes(current_user)
            db.session.commit()
            return render_template('backup_codes.html', codes=codes)
        return redirect(url_for('settings'))

    codes_left = len(json.loads(current_user.backup_codes)) if current_user.backup_codes else 0
    return render_template('settings.html', codes_left=codes_left,
                           data_dir=app_config.DATA_DIR)


@app.route('/quit', methods=['GET', 'POST'])
@login_required
def quit_app():
    """Close the app properly: save to Google Drive (if used), then stop.
    Closing the black window does the same, but Windows only allows a few seconds for it."""
    if not app.config.get('IS_DESKTOP'):
        flash("Quit only applies to the desktop app.", "info")
        return redirect(url_for('dashboard'))
    if request.method == 'GET':
        return render_template('quit.html', done=False)
    import data_lock
    session.pop('active_account', None)
    logout_user()
    data_lock.quit_app()
    return render_template('quit.html', done=True)


@app.route('/logout')
@login_required
def logout():
    session.pop('active_account', None) # 🟢 Clear the account lock on logout
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for('login'))

@app.route('/accounts')
@login_required
def trading_accounts():
    # 1. Start the query with the ID-based join
    query = db.session.query(
        Account,
        func.count(Trade.id).label('trade_count'),
        func.max(Trade.entry_date).label('last_update')
    ).outerjoin(Trade, Account.id == Trade.account_id)

    # 2. APPLY THE VISIBILITY LOGIC (Standard for all users)
    # Security: Every user only sees accounts THEY own
    query = query.filter(Account.user_id == current_user.id)
    
    # Get the account names belonging to this specific user
    user_owned_accounts = Account.query.filter_by(user_id=current_user.id).all()
    all_accounts_list = ['ALL'] + [acc.name for acc in user_owned_accounts]
    active_acc = session.get('active_account', 'ALL')

    results = query.group_by(Account.id).all()

    return render_template('trading_accounts.html', 
                           accounts=results,
                           active_account=active_acc,
                           all_accounts=all_accounts_list)

@app.route('/add_account', methods=['POST'])
@login_required
def add_account():
    name = request.form.get('acc_name', '').strip()
    broker = request.form.get('broker')
    
    if name:
        # Check if THIS user already has an account with this name
        existing_acc = Account.query.filter_by(name=name, user_id=current_user.id).first()
        if existing_acc:
            flash(f"You already have an account named '{name}'.", "warning")
            return redirect(url_for('trading_accounts'))

        # Assign the user_id so the account is owned by the logged-in user
        new_acc = Account(
            name=name, 
            broker=broker, 
            connection_type='File Upload',
            user_id=current_user.id
        )
        
        try:
            db.session.add(new_acc)
            db.session.commit()
            flash(f"Account '{name}' added successfully!", "success")
        except Exception as e:
            db.session.rollback()
            flash(f"Error adding account: {str(e)}", "danger")
            
    return redirect(url_for('trading_accounts'))

@app.route('/account/rename/<int:account_id>', methods=['POST'])
@login_required
def rename_account(account_id):
    new_name = request.form.get('new_name', '').strip()
    
    # 🟢 SECURITY: Fetch by ID AND ensure the current user owns it
    # This prevents User A from renaming User B's account.
    account_obj = Account.query.filter_by(id=account_id, user_id=current_user.id).first()
    
    if not account_obj or not new_name:
        flash("Account not found or name invalid.", "danger")
        return redirect(url_for('trading_accounts'))

    # 🟢 CHECK FOR DUPLICATES: Ensure THIS user doesn't already have an account with the new name
    existing = Account.query.filter_by(name=new_name, user_id=current_user.id).first()
    if existing:
        flash(f"You already have an account named '{new_name}'.", "warning")
        return redirect(url_for('trading_accounts'))

    try:       
        account_obj.name = new_name
        db.session.commit()
        
        # Update session if the renamed account was the active one
        if session.get('active_account') == account_obj.name:
            session['active_account'] = new_name
            
        flash(f"Account successfully renamed to '{new_name}'.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error during rename: {str(e)}", "danger")
    
    return redirect(url_for('trading_accounts'))

@app.route('/upload/<int:account_id>', methods=['GET', 'POST']) 
@login_required
def upload_file(account_id):
    # 🟢 LOOKUP ACCOUNT: Find by ID and verify it belongs to current_user
    account = Account.query.filter_by(id=account_id, user_id=current_user.id).first_or_404()

    if request.method == 'POST':
        if 'file' not in request.files:
            flash("No file part in the request.", 'danger')
            return redirect(url_for('upload_file', account_id=account.id))
        
        file = request.files['file']
        
        if file.filename == '' or not allowed_file(file.filename):
            flash("Please select a valid CSV file.", 'danger')
            return redirect(url_for('upload_file', account_id=account.id))
        
        if file and allowed_file(file.filename):
            current_batch_id = str(uuid.uuid4())[:8] 

            # os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            # filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
            # file.save(filepath)

            # 🟢 Create a user-specific subdirectory
            user_upload_folder = os.path.join(app.config['UPLOAD_FOLDER'], str(current_user.id))
            os.makedirs(user_upload_folder, exist_ok=True)
            
            # 🟢 Save to that specific user's folder
            filepath = os.path.join(user_upload_folder, file.filename)
            file.save(filepath)
            
            process_trades(
                filepath, 
                account_id=account.id,
                user_id=current_user.id,
                filename=file.filename, 
                batch_id=current_batch_id
            ) 
            
            os.remove(filepath)

            # Update session to this account name for the dashboard filter
            session['active_account'] = account.name
            flash(f"Successfully uploaded trades to {account.name}", "success")
            
            return redirect(url_for('view_account_history', account_id=account.id))

    back_url = request.referrer if request.referrer else url_for('dashboard')
    
    return render_template('upload.html', 
                           account_name=account.name, 
                           account_id=account.id,
                           back_url=back_url)

# --- GLOBAL DATA FOR ALL TEMPLATES ---
@app.context_processor
def inject_active_account():
    from flask_login import current_user
    
    # Default values
    accounts = []
    active_acc = session.get('active_account', 'ALL')

    try:
        # One simple logic for everyone: if you are logged in, get YOUR accounts
        if current_user.is_authenticated:
            # 🟢 Only query accounts that belong to the current user
            user_accounts = Account.query.filter_by(user_id=current_user.id).all()
            accounts = ['ALL'] + sorted([acc.name for acc in user_accounts])
            
    except Exception as e:
        print(f"Error in context processor: {e}")
        accounts = []

    return dict(
        all_accounts=accounts,
        active_account=active_acc,
        # Text for report headers, e.g. "IRA, Taxable" or "All Accounts".
        # Show it with {% include "reports/_active_accounts.html" %}
        active_account_label=active_accounts_label(active_acc, accounts[1:]),
    )

def active_accounts_label(raw, account_names):
    """Text naming the accounts chosen in the Active Account filter.

    raw is session['active_account'] (ALL, one name, a comma-separated list
    or a list); account_names is every account name the user has.
    Returns "All Accounts" when ALL, nothing, or every account is selected;
    otherwise the selected names that still exist, in alphabetical order.
    """
    if not raw or raw == 'ALL':
        return 'All Accounts'
    parts = raw if isinstance(raw, list) else str(raw).split(',')
    chosen = {str(p).strip() for p in parts if str(p).strip()}
    if 'ALL' in {c.upper() for c in chosen}:
        return 'All Accounts'
    names = sorted(n for n in account_names if n in chosen)
    if not names or len(names) == len(account_names):
        return 'All Accounts'
    return ', '.join(names)

def get_active_account_ids(user_id):
    """
    Returns:
      - None if 'ALL' accounts (or invalid/missing selection) should be shown
      - A list of matching Account.id ints if one or more specific accounts are active
    """
    raw = session.get('active_account', 'ALL')

    if not raw or raw == 'ALL':
        return None

    if isinstance(raw, list):
        names = [str(n).strip() for n in raw if str(n).strip() and str(n).strip().upper() != 'ALL']
    else:
        names = [p.strip() for p in str(raw).split(',') if p.strip() and p.strip().upper() != 'ALL']

    if not names:
        return None

    matched_accounts = Account.query.filter(
        Account.user_id == user_id,
        Account.name.in_(names)
    ).all()

    if not matched_accounts:
        session['active_account'] = 'ALL'
        return None

    return [acc.id for acc in matched_accounts]

# 2. This route handles the actual switching when a user clicks a name
@app.route('/switch_account/<string:account_name>')
@login_required
def switch_account(account_name):
    session['active_account'] = account_name
    # Redirect back to where the user was, or the dashboard
    return redirect(request.referrer or url_for('dashboard'))

@app.route('/dashboard', methods=['GET'])
@login_required
def dashboard():
    # Check if we should show the 2FA reminder
    # It shows IF 2FA is off AND you haven't dismissed it this session

    # --- 1. SETTINGS & ACCOUNT CHECK ---
    user_accounts = Account.query.filter_by(user_id=current_user.id).all()
    
    # If the user has zero accounts, send them to create one
    if not user_accounts:
        flash("Welcome! Please create a trading account to get started.", "info")
        return redirect(url_for('trading_accounts'))

    # Determine which account to show
    # active_account_id = 'ALL' 
    active_account_ids = get_active_account_ids(current_user.id)
    active_account_name = session.get('active_account', 'ALL')
    
    if active_account_name != 'ALL':
        acc = Account.query.filter_by(name=active_account_name, user_id=current_user.id).first()
        if acc:
            active_account_id = acc.id
        else:
            # Fallback if the session account name no longer exists
            session['active_account'] = 'ALL'

    # --- 1. FETCH ALL USER ACCOUNTS FOR DROPDOWNS ---
    all_accounts = db.session.execute(
        db.select(Account).filter_by(user_id=current_user.id).order_by(Account.name)
    ).scalars().all()

    # --- 2. INITIALIZE & APPLY GLOBAL FILTERS ---
    # Security: Always filter by the logged-in user's ID
    query = db.select(Trade).filter(
        Trade.user_id == current_user.id, 
        Trade.status.in_(['Open', 'Closed', 'Merged'])
    )
    
    query, filters = apply_global_filters(query)

    # if active_account_id != 'ALL':
    #     query = query.filter(Trade.account_id == active_account_id)
    if active_account_ids:
        query = query.filter(Trade.account_id.in_(active_account_ids))

    # --- 2b. FETCH FILTER OPTIONS ---
    # Fetch unique Strategies
    unique_strategies = db.session.execute(
        db.select(Trade.strategy)
        .filter(Trade.user_id == current_user.id, Trade.strategy != None)
        .distinct()
        .order_by(Trade.strategy)
    ).scalars().all()

    # Do the same for underlyings (Symbols)
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying)
        .filter(Trade.user_id == current_user.id)
        .distinct()
        .order_by(Trade.underlying)
    ).scalars().all()

    # And for tags
    unique_tags_raw = db.session.execute(
        db.select(Trade.tags)
        .filter(Trade.user_id == current_user.id, Trade.tags != None)
        .distinct()
    ).scalars().all()
    unique_tags = sorted(list(set([t.strip() for t in unique_tags_raw if t])))

    # --- 3. PAGINATION & SORTING ---
    page = request.args.get('page', 1, type=int)
    per_page = 125

    # --- 1. DEFINE THE LOGIC ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    # This is the "Magic" line that fixes the timeline:
    # It tells the database: "Look at the newest date in this family and apply it to everyone in the family"
    family_date = db.func.max(sort_date).over(partition_by=family_id)

    # --- 2. APPLY THE SORT (REPLACE YOUR OLD QUERY.ORDER_BY) ---
    query = query.order_by(
        family_date.desc(),    # Groups (and standalone trades) move together by date
        family_id.desc(),      # Keeps the specific family members touching each other
        db.case(
            (Trade.merged_children_ids.like('PARENT:%'), 1), 
            else_=0
        ),                     # Forces Parent to the top of its group
        Trade.id.asc()         # Keeps child executions in order of occurrence
    )

    pagination_result = db.paginate(select=query, page=page, per_page=per_page, error_out=False)

    # --- 4. DATA PREPARATION (NOW THAT SERVER IS RESTARTING) ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        is_child = t.merged_children_ids and 'PARENT:' in t.merged_children_ids
        
        # 1. Status Logic
        pnl = t.net_pnl or 0
        if is_child: status_text = 'Child'
        elif t.status == 'Open': status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        # 2. Logic: Pull 'MERGED' into the primary 'Action' display
        # We check all three possible columns where your CSV might have dropped it
        db_action = t.action or ""
        db_strategy = t.strategy or ""

        # 1. A row is a Summary Parent ONLY if it has children and IS NOT a child itself
        is_parent_summary = (t.merged_children_ids and 'PARENT:' not in str(t.merged_children_ids))

        # 2. A row is a Child Leg if it has the 'PARENT:' prefix
        is_child_leg = (t.merged_children_ids and 'PARENT:' in str(t.merged_children_ids))

        # 3. Now define the display Action
        if is_parent_summary:
            display_action = 'MERGED'
        else:
            # This ensures child legs and standalone trades keep 'BOT', 'SLD', 'DIV', etc.
            display_action = t.action or ""

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': 'MERGED' if is_parent_summary else (t.action or ""),
            'Quantity': t.quantity if (t.merged_children_ids and 'PARENT:' not in str(t.merged_children_ids)) else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                 
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': t.merged_children_ids
        })


    # --- 5. HEADERS --- (NEW CENTRALIZED CALL)
    headers = get_table_headers(trade_data)

    # --- 6. FINAL RENDER ---
    return render_template(
        'dashboard.html',
        journal=trade_data,
        headers=headers, 
        pagination=pagination_result,
        pop_guide=False,  # 🗑️ Guide pop-up logic removed
        active_account=active_account_name,
        all_accounts=all_accounts,
        unique_tags=unique_tags,
        cache_buster=time.time(),
        **filters 
    )

@app.route('/reports/open', methods=['GET'])
@login_required
def reports_open_positions():
    # Determine which account to show
    active_account_id = 'ALL' 
    active_account_name = session.get('active_account', 'ALL')
    
    if active_account_name != 'ALL':
        acc = Account.query.filter_by(name=active_account_name, user_id=current_user.id).first()
        if acc:
            active_account_id = acc.id
        else:
            # Fallback if the session account name no longer exists
            session['active_account'] = 'ALL'

    # --- 1. FETCH ALL USER ACCOUNTS FOR DROPDOWNS ---
    all_accounts = db.session.execute(
        db.select(Account).filter_by(user_id=current_user.id).order_by(Account.name)
    ).scalars().all()

    # --- 2. INITIALIZE & APPLY GLOBAL FILTERS ---
    # We create a subquery to find the IDs of all currently 'Open' trades.
    # This allows us to include their children even if the children are marked 'Merged'.
    open_parent_ids = db.select(Trade.id).filter(
        Trade.user_id == current_user.id,
        Trade.status == 'Open'
    )

    query = db.select(Trade).options(joinedload(Trade.account_rel)).filter(
        Trade.user_id == current_user.id,
        db.or_(
            # 1. Include the Open Parents
            Trade.status == 'Open',
            # 2. Include any row that is a child of an Open Parent
            db.and_(
                Trade.merged_children_ids.like('PARENT:%'),
                db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer).in_(open_parent_ids)
            )
        )
    )
    
    query, filters = apply_global_filters(query)

    if active_account_id != 'ALL':
        query = query.filter(Trade.account_id == active_account_id)

    # --- 3. PAGINATION & SORTING ---
    page = request.args.get('page', 1, type=int)
    per_page = 200

    # --- 1. DEFINE THE LOGIC ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    # This is the "Magic" line that fixes the timeline:
    # It tells the database: "Look at the newest date in this family and apply it to everyone in the family"
    family_date = db.func.max(sort_date).over(partition_by=family_id)

    # --- 2. APPLY THE SORT (REPLACE YOUR OLD QUERY.ORDER_BY) ---
    query = query.order_by(
        family_date.desc(),    # Groups (and standalone trades) move together by date
        family_id.desc(),      # Keeps the specific family members touching each other
        db.case(
            (Trade.merged_children_ids.like('PARENT:%'), 1), 
            else_=0
        ),                     # Forces Parent to the top of its group
        Trade.id.asc()         # Keeps child executions in order of occurrence
    )

    pagination_result = db.paginate(select=query, page=page, per_page=per_page, error_out=False)

    # open_trades = db.session.execute(query).scalars().all()

    # --- 4. DATA TRANSFORMATION ---
    trade_data = []
    BE_THRESHOLD = 0.01

    # for t in open_trades:
    for t in pagination_result.items:
        is_child = t.merged_children_ids and 'PARENT:' in t.merged_children_ids
        
        # 1. Status Logic
        pnl = t.net_pnl or 0
        if is_child: status_text = 'Child'
        elif t.status == 'Open': status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        # 2. Logic: Pull 'MERGED' into the primary 'Action' display
        # We check all three possible columns where your CSV might have dropped it
        db_action = t.action or ""
        db_strategy = t.strategy or ""

        # 1. A row is a Summary Parent ONLY if it has children and IS NOT a child itself
        is_parent_summary = (t.merged_children_ids and 'PARENT:' not in str(t.merged_children_ids))

        # 2. A row is a Child Leg if it has the 'PARENT:' prefix
        is_child_leg = (t.merged_children_ids and 'PARENT:' in str(t.merged_children_ids))

        # 3. Now define the display Action
        if is_parent_summary:
            display_action = 'MERGED'
        else:
            # This ensures child legs and standalone trades keep 'BOT', 'SLD', 'DIV', etc.
            display_action = t.action or ""

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': 'MERGED' if is_parent_summary else (t.action or ""),
            'Quantity': t.quantity if (t.merged_children_ids and 'PARENT:' not in str(t.merged_children_ids)) else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                 
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': t.merged_children_ids
        })

    headers = get_table_headers(trade_data)

    return render_template(
        'reports/open_positions.html', 
        journal=trade_data,
        headers=headers, 
        # open_trades=open_trades,
        pagination=pagination_result,
        active_account=active_account_name,
        all_accounts=all_accounts,
        **filters  # This will no longer error because filters is defined above
    )

@app.route('/sitemap')
@login_required
def sitemap():
    # Call the helper even if we don't use the filters, 
    # just to satisfy the base.html requirements
    _, filters = apply_global_filters(Trade.query, ignore_dates=True)
    
    return render_template('sitemap.html', **filters)

@app.route('/faq')
@login_required
def faq():
    return render_template('faq.html')

from collections import deque

def split_lot_amount(b_trade, qty, lot):
    """Cash amount for part of a buy lot that a merge splits off.

    Buys are stored as negative cash (money out), so the split piece must be
    negative too. It used to be saved as a positive number, which made any
    later merge that summed amounts add the cost instead of subtracting it.
    """
    return round(-(qty * (lot['price'] + lot['comm_per_share'])), 2)


@app.route('/handle_bulk_actions', methods=['POST'])
@login_required
def handle_bulk_actions():
    action = request.form.get('action_type')
    trade_ids_str = request.form.getlist('trade_ids')

    # --- Identify the source page ---
    if request.referrer and 'reports/open' in request.referrer:
        target_endpoint = 'reports_open_positions'
    else:
        target_endpoint = 'dashboard'
    
    # 1. Capture Filter State to maintain view after action
    redirect_args = {
        'page': request.form.get('page', 1),
        'underlying_filter': request.form.get('underlying_filter', 'ALL'),
        'status_filter': request.form.get('status_filter', 'ALL'),
        'strategy_filter': request.form.get('strategy_filter', 'ALL'),
        'start_date': request.form.get('start_date', ''),
        'end_date': request.form.get('end_date', ''),
        'quick_filter': request.form.get('quick_filter', '')
    }

    if not trade_ids_str:
        flash("Error: No trades selected.", "error")
        return redirect(url_for('dashboard', **redirect_args))

    trade_ids = [int(tid) for tid in trade_ids_str]

    try:
        # --- MERGE ACTION ---
        if action == 'merge':
            # 1. Fetch initial selection
            selected_trades = Trade.query.filter(Trade.id.in_(trade_ids), Trade.user_id == current_user.id).all()
            
            # 2. FLATTEN THE LIST: If a selected trade is a parent, get its original kids instead; clean 0-qty trades
            all_ids = []
            for t in selected_trades:
                if t.status == 'Open' and t.merged_children_ids and 'PARENT' not in t.merged_children_ids:
                    child_ids = t.merged_children_ids.split(',')
                    all_ids.extend([int(cid) for cid in child_ids if cid.isdigit()])
                    db.session.delete(t)
                elif t.quantity == 0 or abs(float(t.quantity or 0)) < 0.0001:
                    db.session.delete(t)
                else:
                    all_ids.append(t.id)

            # 3. Refresh the 'trades' list with ONLY original/split executions
            trades = Trade.query.filter(Trade.id.in_(all_ids), Trade.user_id == current_user.id).all()
            
            if not trades:
                return redirect(url_for(target_endpoint, **redirect_args))

            # SAFETY CHECKS
            unique_underlyings = set(t.underlying for t in trades if t.underlying)
            if len(unique_underlyings) > 1:
                flash(f"Merge Error: Cannot merge different symbols ({', '.join(unique_underlyings)})", "danger")
                return redirect(url_for('dashboard', **redirect_args))

            unique_accounts = {t.account_id for t in trades if t.account_id}
            if len(unique_accounts) > 1:
                flash("Merge Error: Cannot merge trades across different accounts.", "danger")
                return redirect(url_for(target_endpoint, **redirect_args))
            
            first = trades[0]

            # =========================================================================
            # BRANCH 1: STOCK / SHARES SPECIFIC FIFO MERGE LOGIC
            # =========================================================================
            if first.security_type == 'Stock':
                vol_a = sum(abs(float(t.quantity or 0)) for t in trades if any(x in (t.action or "").upper() for x in ["BOT", "DRIP", "BUY"]))
                vol_b = sum(abs(float(t.quantity or 0)) for t in trades if any(x in (t.action or "").upper() for x in ["SLD", "SELL"]))

                is_flat = abs(vol_a - vol_b) < 0.0001

                # --- CASE 1: FULLY CLOSED OR ALL BUYS (NO PARTIAL SPLITS) ---
                if is_flat or vol_b < 0.0001:
                    final_status = 'Closed' if is_flat else 'Open'
                    final_qty = round(max(vol_a, vol_b), 3)
                    total_pnl = sum(float(t.amount or 0) for t in trades)
                    
                    if final_status == 'Open' and vol_a > 0:
                        open_cost_basis = sum(abs(float(t.quantity or 0)) * float(t.price or 0) for t in trades if any(x in (t.action or "").upper() for x in ["BOT", "DRIP", "BUY"])) / vol_a
                    else:
                        open_cost_basis = 0.0

                    merged = Trade(
                        account_id=first.account_id,
                        user_id=current_user.id,
                        broker=first.broker,
                        underlying=first.underlying,
                        security_type=first.security_type,
                        symbol=f"Merged {first.underlying}",
                        quantity=final_qty,
                        num_transactions=len(trades),
                        merged_children_ids=",".join([str(t.id) for t in trades]),
                        net_pnl=round(total_pnl, 2) if is_flat else 0.0,
                        amount=round(total_pnl, 2),
                        commission=sum(float(t.commission or 0) for t in trades),
                        fees=sum(float(t.fees or 0) for t in trades),
                        strike="",
                        option_type=first.option_type,
                        expiration_date=None,
                        entry_date=min(t.entry_date for t in trades),
                        exit_date=max(t.entry_date for t in trades) if is_flat else None,
                        status=final_status,
                        strategy='TBD',
                        price=round(open_cost_basis, 4) if final_status == 'Open' else 0.0
                    )
                    db.session.add(merged)
                    db.session.flush()

                    for t in trades:
                        t.status = 'Merged'
                        t.merged_children_ids = f"PARENT:{merged.id}"
                        t.exit_date = merged.exit_date if is_flat else None
                        t.strategy = None

                # --- CASE 2: PARTIAL EXIT (EXPLICIT LOT SPLITTING) ---
                else:
                    sorted_stock_trades = sorted(trades, key=lambda t: (t.entry_date or t.id))
                    buy_trades = [t for t in sorted_stock_trades if any(x in (t.action or "").upper() for x in ["BOT", "DRIP", "BUY"])]
                    sell_trades = [t for t in sorted_stock_trades if any(x in (t.action or "").upper() for x in ["SLD", "SELL"])]

                    buy_lots = []
                    for bt in buy_trades:
                        b_q = abs(float(bt.quantity or 0))
                        b_p = float(bt.price or 0)
                        b_comm = float(bt.commission or 0) + float(bt.fees or 0)
                        if b_q > 0.0001:
                            buy_lots.append({
                                'trade': bt,
                                'qty': b_q,
                                'orig_qty': b_q,
                                'price': b_p,
                                'comm_per_share': b_comm / b_q if b_q > 0 else 0.0
                            })

                    closed_buy_children = []
                    open_buy_children = []
                    fifo_realized_pnl = 0.0

                    for st in sell_trades:
                        s_qty = abs(float(st.quantity or 0))
                        s_price = float(st.price or 0)
                        s_comm = float(st.commission or 0) + float(st.fees or 0)
                        s_comm_per_share = s_comm / s_qty if s_qty > 0 else 0.0
                        
                        rem_sell = s_qty

                        while rem_sell > 0.00001 and buy_lots:
                            lot = buy_lots[0]
                            matched_qty = min(rem_sell, lot['qty'])

                            gross_gain = matched_qty * (s_price - lot['price'])
                            lot_comm = matched_qty * (lot['comm_per_share'] + s_comm_per_share)
                            fifo_realized_pnl += (gross_gain - lot_comm)

                            b_trade = lot['trade']

                            if abs(matched_qty - lot['orig_qty']) < 0.0001:
                                closed_buy_children.append(b_trade)
                                buy_lots.pop(0)
                            else:
                                # Create closed child execution record for matched shares
                                closed_b_child = Trade(
                                    account_id=b_trade.account_id,
                                    user_id=b_trade.user_id,
                                    broker=b_trade.broker,
                                    underlying=b_trade.underlying,
                                    security_type=b_trade.security_type,
                                    symbol=b_trade.symbol,
                                    option_type=b_trade.option_type,
                                    quantity=round(matched_qty, 3),
                                    num_transactions=round(matched_qty, 3),
                                    price=b_trade.price,
                                    amount=split_lot_amount(b_trade, matched_qty, lot),
                                    commission=round(matched_qty * lot['comm_per_share'], 4),
                                    fees=0.0,
                                    entry_date=b_trade.entry_date,
                                    action=b_trade.action,
                                    status='Merged',
                                    strategy=None
                                )
                                db.session.add(closed_b_child)
                                db.session.flush()
                                closed_buy_children.append(closed_b_child)

                                lot['qty'] -= matched_qty
                                lot['is_split'] = True
                                
                                if lot['qty'] <= 0.00001:
                                    db.session.delete(b_trade)
                                    buy_lots.pop(0)

                            rem_sell -= matched_qty

                    # Process remaining unexhausted buy lots for the OPEN parent
                    for lot in buy_lots:
                        rem_qty = round(lot['qty'], 4)
                        if rem_qty <= 0.0001:
                            if lot.get('is_split'):
                                db.session.delete(lot['trade'])
                            continue

                        b_trade = lot['trade']
                        if lot.get('is_split'):
                            # Create new split child trade record for remaining open shares
                            open_b_child = Trade(
                                account_id=b_trade.account_id,
                                user_id=b_trade.user_id,
                                broker=b_trade.broker,
                                underlying=b_trade.underlying,
                                security_type=b_trade.security_type,
                                symbol=b_trade.symbol,
                                option_type=b_trade.option_type,
                                quantity=round(rem_qty, 3),
                                num_transactions=round(rem_qty, 3),
                                price=b_trade.price,
                                amount=split_lot_amount(b_trade, rem_qty, lot),
                                commission=round(rem_qty * lot['comm_per_share'], 4),
                                fees=0.0,
                                entry_date=b_trade.entry_date,
                                action=b_trade.action,
                                status='Merged',
                                strategy=None
                            )
                            db.session.add(open_b_child)
                            db.session.flush()
                            open_buy_children.append(open_b_child)

                            # Remove original unsplit execution record
                            db.session.delete(b_trade)
                        else:
                            open_buy_children.append(b_trade)

                    # 1. CREATE CLOSED PARENT TRADE
                    closed_children = closed_buy_children + sell_trades
                    closed_qty = sum(abs(float(t.quantity or 0)) for t in sell_trades)
                    closed_entry_date = min(t.entry_date for t in closed_children)
                    closed_exit_date = max(t.entry_date for t in sell_trades)
                    closed_buy_price = (
                        sum(abs(float(t.quantity or 0)) * float(t.price or 0) for t in closed_buy_children) / closed_qty 
                        if closed_qty > 0 else 0.0
                    )

                    merged_closed = Trade(
                        account_id=first.account_id,
                        user_id=current_user.id,
                        broker=first.broker,
                        underlying=first.underlying,
                        security_type=first.security_type,
                        symbol=f"Merged {first.underlying}",
                        quantity=round(closed_qty, 3),
                        num_transactions=len(closed_children),
                        merged_children_ids=",".join([str(t.id) for t in closed_children]),
                        net_pnl=round(fifo_realized_pnl, 2),
                        amount=round(fifo_realized_pnl, 2),
                        commission=sum(float(t.commission or 0) for t in closed_children),
                        fees=sum(float(t.fees or 0) for t in closed_children),
                        strike="",
                        option_type=first.option_type,
                        expiration_date=None,
                        entry_date=closed_entry_date,
                        exit_date=closed_exit_date,
                        status='Closed',
                        strategy='TBD',
                        price=round(closed_buy_price, 4)
                    )
                    db.session.add(merged_closed)
                    db.session.flush()

                    for t in closed_children:
                        t.status = 'Merged'
                        t.merged_children_ids = f"PARENT:{merged_closed.id}"
                        t.exit_date = closed_exit_date
                        t.strategy = None

                    # 2. CREATE OPEN PARENT TRADE (ONLY IF OPEN SHARES REMAIN > 0)
                    open_qty = round(sum(abs(float(t.quantity or 0)) for t in open_buy_children), 3) if open_buy_children else 0.0

                    if open_buy_children and open_qty > 0.0001:
                        open_cost_basis = (
                            sum(abs(float(t.quantity or 0)) * float(t.price or 0) for t in open_buy_children) / open_qty 
                            if open_qty > 0 else 0.0
                        )
                        open_entry_date = min(t.entry_date for t in open_buy_children)

                        merged_open = Trade(
                            account_id=first.account_id,
                            user_id=current_user.id,
                            broker=first.broker,
                            underlying=first.underlying,
                            security_type=first.security_type,
                            symbol=f"Merged {first.underlying}",
                            quantity=open_qty,
                            num_transactions=len(open_buy_children),
                            merged_children_ids=",".join([str(t.id) for t in open_buy_children]),
                            net_pnl=0.0,
                            amount=0.0,
                            commission=sum(float(t.commission or 0) for t in open_buy_children),
                            fees=sum(float(t.fees or 0) for t in open_buy_children),
                            strike="",
                            option_type=first.option_type,
                            expiration_date=None,
                            entry_date=open_entry_date,
                            exit_date=None,
                            status='Open',
                            strategy='TBD',
                            price=round(open_cost_basis, 4)
                        )
                        db.session.add(merged_open)
                        db.session.flush()

                        for t in open_buy_children:
                            t.status = 'Merged'
                            t.merged_children_ids = f"PARENT:{merged_open.id}"
                            t.exit_date = None
                            t.strategy = None

            # =========================================================================
            # BRANCH 2: OPTIONS MERGE LOGIC (EXACT ORIGINAL, UNTOUCHED)
            # =========================================================================
            else:
                side_a = [t for t in trades if any(x in (t.action or "").upper() for x in ["BOT", "DRIP"])]
                side_b = [t for t in trades if "SLD" in (t.action or "").upper()]

                if any("EXP-C" in (t.action or "").upper() for t in trades):
                    expired_legs = [t for t in trades if "EXP-C" in (t.action or "").upper()]
                    side_b.extend(expired_legs)

                vol_a = sum(abs(float(t.quantity or 0)) for t in side_a)
                vol_b = sum(abs(float(t.quantity or 0)) for t in side_b)

                has_opening = any("-O" in (t.action or "").upper() for t in trades)
                has_closing = any(suff in (t.action or "").upper() for suff in ["-C", "EXP-C"] for t in trades)

                if has_opening and not has_closing and abs(vol_a - vol_b) >= 0.0001:
                    is_flat = False
                else:
                    is_flat = abs(vol_a - vol_b) < 0.0001

                if any("EXP-C" in (t.action or "").upper() for t in trades):
                    is_flat = True

                final_status = 'Closed' if is_flat else 'Open'

                final_qty = round(max(vol_a, vol_b), 3)

                opening_trades = [t for t in trades if "-O" in (t.action or "").upper()]
                source_legs = opening_trades if opening_trades else side_a

                if first.security_type == 'Option':
                    unique_leg_configs = set((t.strike, t.option_type) for t in source_legs)
                    num_unique_legs = len(unique_leg_configs) if unique_leg_configs else 1
                    final_qty = int(final_qty / num_unique_legs)

                total_pnl = sum(float(t.amount or 0) for t in trades)
                unique_strikes = sorted(list(set(str(t.strike) for t in source_legs if t.strike)))

                merged = Trade(
                    account_id=first.account_id,
                    user_id=current_user.id,
                    broker=first.broker,
                    underlying=first.underlying,
                    security_type=first.security_type,
                    symbol=f"Merged {first.underlying}",
                    quantity=final_qty,
                    num_transactions=len(trades),
                    merged_children_ids=",".join([str(t.id) for t in trades]),
                    net_pnl=total_pnl if is_flat else 0.0,
                    amount=total_pnl,
                    commission=sum(float(t.commission or 0) for t in trades),
                    fees=sum(float(t.fees or 0) for t in trades),
                    strike="/".join(unique_strikes),
                    option_type=first.option_type,
                    expiration_date=next((t.expiration_date for t in trades if t.expiration_date), first.expiration_date),
                    entry_date=min(t.entry_date for t in trades),
                    exit_date=max(t.entry_date for t in trades) if is_flat else None,
                    status=final_status,
                    strategy='TBD',
                    price=0.0
                )
                db.session.add(merged)
                db.session.flush()

                for t in trades:
                    t.status = 'Merged'
                    t.merged_children_ids = f"PARENT:{merged.id}"
                    t.exit_date = merged.exit_date if is_flat else None
                    t.strategy = None

            db.session.commit()
            flash("Trades merged successfully", "success")

        # --- UNMERGE ACTION ---
        elif action == 'unmerge':
            parents = Trade.query.filter(Trade.id.in_(trade_ids), Trade.user_id == current_user.id).all()
            for p in parents:
                if p.merged_children_ids:
                    child_ids = [int(i) for i in p.merged_children_ids.split(',') if i.isdigit()]
                    children = Trade.query.filter(Trade.id.in_(child_ids)).all()
                    for c in children:
                        c.status = 'Open'
                        c.merged_children_ids = None
                        c.exit_date = None
                        c.strategy = 'TBD'
                    
                    db.session.delete(p)
            db.session.commit()
            flash(f"Successfully unmerged {len(parents)} trade(s).", "success")

        # --- DELETE ACTION ---
        elif action == 'delete':            
            sample = Trade.query.filter(Trade.id.in_(trade_ids), Trade.user_id == current_user.id).first()
            target_account_id = sample.account_id if sample else None
            
            Trade.query.filter(Trade.id.in_(trade_ids), Trade.user_id == current_user.id).delete(synchronize_session=False)
            db.session.commit()

            if target_account_id:
                visible_count = Trade.query.filter(
                    Trade.account_id == target_account_id, 
                    Trade.status != 'Merged'
                ).count()
                
                if visible_count == 0:
                    Trade.query.filter_by(account_id=target_account_id).delete()
                    db.session.commit()
                    flash("Account cleared.", "success")
                    return redirect(url_for('trading_accounts'))
            
            flash("Trade(s) deleted.", "success")

        # --- ASSIGN STRATEGY ---
        elif action == 'assign_strategy':
            val = request.form.get('bulk_strategy_input', '').strip()
            if val:
                Trade.query.filter(
                    Trade.id.in_(trade_ids), 
                    Trade.user_id == current_user.id
                ).update({Trade.strategy: val}, synchronize_session='fetch')
                db.session.commit()
                flash(f"Strategy updated to '{val}'.", "success")

        elif action == 'clear_strategy':
            Trade.query.filter(
                Trade.id.in_(trade_ids), 
                Trade.user_id == current_user.id
            ).update({Trade.strategy: 'TBD'}, synchronize_session='fetch')
            db.session.commit()

        # --- ASSIGN / MOVE ACCOUNT ---
        elif action == 'assign_account':
            account_val = request.form.get('bulk_account_input', '').strip()
            
            # 1. Lookup account by Name or ID
            target_account = Account.query.filter(
                Account.user_id == current_user.id,
                (Account.name == account_val) | (Account.id == (int(account_val) if account_val.isdigit() else 0))
            ).first()

            if target_account:
                # 2. Fetch selected trades to check for merged children
                selected_trades = Trade.query.filter(
                    Trade.id.in_(trade_ids), 
                    Trade.user_id == current_user.id
                ).all()

                # 3. Collect parent trade IDs and any underlying child execution IDs
                all_target_ids = set(trade_ids)
                for t in selected_trades:
                    if t.merged_children_ids and 'PARENT' not in t.merged_children_ids:
                        child_ids = [int(cid) for cid in t.merged_children_ids.split(',') if cid.strip().isdigit()]
                        all_target_ids.update(child_ids)

                # 4. Perform atomic batch update across all parents + children
                Trade.query.filter(
                    Trade.id.in_(list(all_target_ids)),
                    Trade.user_id == current_user.id
                ).update({Trade.account_id: target_account.id}, synchronize_session=False)

                db.session.commit()
                flash(f"Moved {len(selected_trades)} trade(s) to account '{target_account.name}'.", "success")
            else:
                flash("Target account not found or invalid.", "danger")

        # --- ASSIGN TAGS ---
        elif action == 'assign_tag':
            raw = request.form.get('bulk_tag_input', '').strip()
            if raw:
                import re
                sanitized = re.sub(r'[^a-zA-Z0-9,]', '', raw.replace(' ', ','))
                new_tags = [t.strip().upper() for t in sanitized.split(',') if t.strip()]
                
                trades = Trade.query.filter(Trade.id.in_(trade_ids), Trade.user_id == current_user.id).all()
                
                for tr in trades:
                    existing = [t.strip().upper() for t in (tr.tags or "").split(',') if t.strip()]
                    combined = list(dict.fromkeys(existing + new_tags))
                    tr.tags = ",".join(combined)
                
                db.session.commit()
                flash(f"Added {len(new_tags)} tag(s) to {len(trades)} trades.", "success")

    except Exception as e:
        db.session.rollback()
        flash(f"Bulk Action Error: {e}", "danger")

    return redirect(url_for(target_endpoint, **redirect_args))

@app.route('/reports/overview', methods=['GET'])
@login_required
def reports_overview():
    # 1. SETUP & FILTERS
    chart_metric = request.args.get('metric', 'Return Net $')
    
    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    query = db.select(Trade).filter(Trade.status != 'Merged')
    
    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')
        
    query, filters = apply_global_filters(query)
    
    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # 2. FETCH DATA
    all_trades = db.session.execute(query.order_by(Trade.entry_date)).scalars().all()
    closed_trades = [t for t in all_trades if t.net_pnl is not None]

    # 3. THE "BRAIN"
    stats = get_detailed_performance_stats(
        closed_trades, 
        chart_metric=chart_metric,
        start_date_str=filters.get('start_date'), 
        end_date_str=filters.get('end_date')      
    )

    # 4. DROPDOWNS
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()
    
    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(Trade.strategy != None).order_by(Trade.strategy)
    ).scalars().all()

    # 5. TOP / BOTTOM CARDS (same as the recap pages)
    top_strategies, top_symbols, bottom_symbols = get_recap_breakdown(closed_trades)

    # 6. SUMMARY CARDS' GREEN DAYS (same helper as the recap pages)
    day_stats = get_recap_day_stats(get_valid_closed_trades(closed_trades))

    return render_template(
        'reports/overview.html',
        chart_metric=chart_metric,
        top_strategies=top_strategies,
        top_symbols=top_symbols,
        bottom_symbols=bottom_symbols,
        time_stamp=int(time.time()),
        **day_stats,
        **stats,    
        **filters 
    )
   
@app.route('/reports/calendar')
@login_required
def reports_calendar():
    # --- 1. SETUP & FILTERS ---
    active_account = session.get('active_account', 'ALL')

        # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 3. THE "BRIDGE" (UNPACKING) ---
    # We need these for the calendar iteration logic below
    start_date = filters['start_date']
    end_date = filters['end_date']

    # --- 4. DROPDOWN LISTS (Sidebar Consistency) ---
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    # New: Fetch unique Strategies
    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(Trade.strategy != None, Trade.strategy != '')
    ).scalars().all()

    unique_strategies.sort()

    # Execute the filtered query for the calendar data
    active_trades = db.session.execute(query).scalars().all()

    # --- 5. CALENDAR DATE LOGIC ---
    # Define your local timezone
    local_tz = pytz.timezone('US/Eastern')
    today_local = datetime.datetime.now(local_tz).date()

    try:
        if start_date:
            start_date_obj = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
        else:
            # Fallback: Start of the "Local" current year
            start_date_obj = today_local.replace(month=1, day=1)
            
        if end_date:
            end_date_obj = datetime.datetime.strptime(end_date, '%Y-%m-%d').date()
        else:
            # Fallback: Use "Local" today instead of server today
            end_date_obj = today_local
    except ValueError:
        start_date_obj = datetime.date.today().replace(month=1, day=1)
        end_date_obj = datetime.date.today()

    # --- 6. PREPARE DAILY STATS ---
    daily_stats = {}
    closed_trades = [t for t in active_trades if t.net_pnl is not None and t.exit_date is not None]
    
    for t in closed_trades:
        exit_date_str = t.exit_date.strftime('%Y-%m-%d')
        if exit_date_str not in daily_stats:
            daily_stats[exit_date_str] = {'pnl': 0.0, 'count': 0}
        
        daily_stats[exit_date_str]['pnl'] += t.net_pnl
        daily_stats[exit_date_str]['count'] += 1
        
    # --- 7. DYNAMIC MONTH GENERATION ---
    calendar_months_data = []
    current_iter_date = start_date_obj.replace(day=1) 
    
    while current_iter_date <= end_date_obj:
        year = current_iter_date.year
        month = current_iter_date.month
        month_name = current_iter_date.strftime('%B %Y')
        month_prefix = f"{year}-{month:02d}"

        # This returns a list of weeks, each week is a list of 7 date objects
        calendar_grid = get_calendar_days_for_month(year, month)
        
        # Calculate monthly PnL
        month_pnl = sum(stats['pnl'] for date_str, stats in daily_stats.items() 
                        if date_str.startswith(month_prefix))

        # --- NEW: Calculate Monthly Count ---
        month_count = sum(stats['count'] for date_str, stats in daily_stats.items() 
                          if date_str.startswith(month_prefix))

        # --- NEW: Calculate Weekly Totals (REPLACE YOUR INNER LOOPS WITH THIS) ---
        weeks_with_totals = []
        for week in calendar_grid:
            week_pnl = 0.0
            week_count = 0
            for day_date in week:
                # 🟢 THE CRITICAL FIX: Only add to totals if the day belongs to the current month
                if day_date.month == month: 
                    date_str = day_date.strftime('%Y-%m-%d')
                    stats = daily_stats.get(date_str, {'pnl': 0.0, 'count': 0})
                    week_pnl += stats['pnl']
                    week_count += stats['count']
            
            # Store the week days AND the pre-calculated totals
            weeks_with_totals.append({
                'days': week,
                'weekly_pnl': week_pnl,
                'weekly_count': week_count,
                'month_id': month # 🟢 Pass this so the HTML knows which month owns this week
            })

        calendar_months_data.append({
            'name': month_name,
            'pnl': month_pnl,
            'count': month_count,
            'weeks': weeks_with_totals # Changed from 'grid' to 'weeks'
        })
        
        # Move to the first day of the next month logic remains same
        if month == 12:
            current_iter_date = datetime.date(year + 1, 1, 1)
        else:
            current_iter_date = datetime.date(year, month + 1, 1)

    # --- 8. RENDER ---
    return render_template(
        'reports/calendar.html',
        daily_stats=daily_stats,
        calendar_months_data=calendar_months_data, 
        start_date_obj=start_date_obj,
        end_date_obj=end_date_obj,
        **filters # Pass all filter states (current_setup, current_status, etc.)
    )

@app.route('/reports/symbol', methods=['GET'])
@login_required
def reports_symbol():
    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # filters contains 'start_date' and 'end_date'
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 2. FETCH DROPDOWN LISTS ---
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    # New: Fetch unique Strategies
    unique_strategies = db.session.execute(
        db.select(Trade.strategy)
        .distinct()
        .filter(Trade.strategy != None, Trade.strategy != '')
    ).scalars().all()
    unique_strategies.sort()

    # --- 3. EXECUTE & PROCESS DATA ---
    all_trades = db.session.execute(query).scalars().all()
    closed_trades = [t for t in all_trades if t.status == 'Closed' and t.net_pnl is not None]
    df_stats = pd.DataFrame()
    cache_buster = time.time()
    chart_url = url_for('static', filename='charts/pnl_by_symbol.png', v=cache_buster)
    trade_stats_list = []
    no_data_for_chart = True

    if closed_trades:
        # Generate Charts
        try:
            start_dt = filters.get('start_date')
            end_dt = filters.get('end_date')
            
            create_symbol_pnl_chart(
                app, 
                all_trades, 
                start_date=start_dt, 
                end_date=end_dt
            )
            no_data_for_chart = False
        except Exception as e:
            print(f"Chart Generation Error: {e}")

        # --- 4. AGGREGATE STATS VIA PANDAS ---
        data = [
            {
                'symbol': t.underlying,
                'net_pnl': t.net_pnl, 
                'commission': t.commission or 0,
                'fees': t.fees or 0,
                'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
                'is_win': 1 if t.net_pnl > 0 else 0, 
                'is_trade': 1, 
                'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
                'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
            } for t in closed_trades
        ]

        df = pd.DataFrame(data)
        
        aggregations = {
            'net_pnl': ['sum', 'mean'], 
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_trade': 'sum', 
            'is_win': 'sum', 
            'gross_profit': 'sum', 
            'gross_loss': 'sum',   
        }

        df_stats = df.groupby('symbol').agg(aggregations)
        df_stats.columns = ['_'.join(col).strip() for col in df_stats.columns.values]
        df_stats.reset_index(inplace=True)

        df_stats.rename(columns={
            'symbol': 'Underlying',
            'net_pnl_sum': 'Return Net PnL',
            'net_pnl_mean': 'Average Return $',
            'gross_pnl_sum': 'Return Gross PnL',
            'is_trade_sum': '# of Trades',
            'is_win_sum': '# of Wins',
        }, inplace=True)

        df_stats['Commissions & Fees'] = df_stats['commission_sum'] + df_stats['fees_sum']
        df_stats['Win %'] = (df_stats['# of Wins'] / df_stats['# of Trades']) * 100
        
        df_stats['Profit Factor'] = df_stats.apply(
            lambda row: row['gross_profit_sum'] / row['gross_loss_sum'] if row['gross_loss_sum'] else 0.0, 
            axis=1
        )
        
        # 1. Sort alphabetically for the DATA TABLE and save to trade_stats_list
        df_stats.sort_values(by='Underlying', ascending=True, inplace=True)
        trade_stats_list = df_stats.to_dict('records')

        # 2. Create a separate copy sorted by PnL descending specifically for the CHARTS
        df_charts = df_stats.copy()
        df_charts.sort_values(by='Return Net PnL', ascending=False, inplace=True)

        # Extract dataset ordered by highest to lowest PnL for the visual splits
        symbol_labels = [s['Underlying'] for s in df_charts.to_dict('records')]
        symbol_values = [float(s['Return Net PnL']) for s in df_charts.to_dict('records')]

        # --- MATHEMATICALLY SPLIT SYMBOLS EQUALLY INTO 4 CHUNKS ---
        total_items = len(symbol_labels)
        import math
        chunk_size = math.ceil(total_items / 4) if total_items > 0 else 0

        def get_chunk_json(index):
            if chunk_size == 0:
                return json.dumps({"labels": [], "values": []})
            
            start = index * chunk_size
            end = start + chunk_size
            
            return json.dumps({
                "labels": symbol_labels[start:end],
                "values": symbol_values[start:end]
            })

        symbol_data_1 = get_chunk_json(0)
        symbol_data_2 = get_chunk_json(1)
        symbol_data_3 = get_chunk_json(2)
        symbol_data_4 = get_chunk_json(3)

        # --- 5. GENERATE HEATMAP (Refactored) ---
    heatmap_url = None
    has_next_map = False
    has_prev_map = False
    
    # Capture sort and page from the request
    map_sort = request.args.get('map_sort', 'Trade Count')
    map_page = request.args.get('map_page', 1, type=int)
    map_limit = 25

    # If df_stats was empty, initialize empty blocks for safety
    if df_stats.empty:
        symbol_data_1 = symbol_data_2 = symbol_data_3 = symbol_data_4 = json.dumps({"labels": [], "values": []})

    # The heatmap isn't shown on the symbol page anymore. Set to True (and add
    # heatmap_url back to reports/symbol.html) to bring it back.
    SHOW_SYMBOL_HEATMAP = False

    if not df_stats.empty and SHOW_SYMBOL_HEATMAP:
        # Prepare the dataframe
        df_for_heatmap = df_stats.copy()
        df_for_heatmap.rename(columns={
            'Underlying': 'underlying',
            '# of Trades': 'count',
            'Return Net PnL': 'net_pnl'
        }, inplace=True)

        # 1. Sort the entire list first
        if map_sort == 'PnL':
            # Sort by absolute PnL value descending
            df_for_heatmap = df_for_heatmap.reindex(
                df_for_heatmap.net_pnl.abs().sort_values(ascending=False).index
            )
        else:
            df_for_heatmap = df_for_heatmap.sort_values(by='count', ascending=False)

        # 2. Pagination Logic
        total_symbols = len(df_for_heatmap)
        start_idx = (map_page - 1) * map_limit
        end_idx = start_idx + map_limit
        df_page = df_for_heatmap.iloc[start_idx:end_idx]

        # 3. Navigation Flags
        has_next_map = end_idx < total_symbols
        has_prev_map = map_page > 1

        # --- Housekeeping: Remove old heatmap images ---
        import glob
        image_dir = os.path.join(app.root_path, 'static', 'images')
        for old_file in glob.glob(os.path.join(image_dir, "symbol_heatmap_*.png")):
            try:
                os.remove(old_file)
            except Exception:
                pass # Ignore if file is currently being accessed

        # 4. Generate Unique Filename to avoid caching
        safe_name = map_sort.replace(' ', '_')
        # Using "symbol" in filename to distinguish from "monthly"
        heatmap_filename = f"symbol_heatmap_{safe_name}_p{map_page}.png"
        
        # 5. Draw the chart using the sliced data (df_page)
        draw_symbol_treemap(
            app, 
            df_page, 
            filename=heatmap_filename, 
            sort_by=map_sort
        )
        
        # 6. Generate URL with cache-buster
        heatmap_url = url_for('static', filename=f'charts/{heatmap_filename}') + f"?v={datetime.datetime.now().timestamp()}"
        
    elif df_stats.empty:
        chart_dir = os.path.join(app.static_folder, 'charts')
        _save_no_data_chart(app)
        no_data_for_chart = True

    return render_template(
        'reports/symbol.html', 
        trade_stats_list=trade_stats_list,
        all_trades=all_trades,
        # symbol_labels_json=json.dumps(symbol_labels),
        # symbol_values_json=json.dumps(symbol_values),
        # Pass the 4 split chunks expected by the HTML template
        symbol_data_1=symbol_data_1,
        symbol_data_2=symbol_data_2,
        symbol_data_3=symbol_data_3,
        symbol_data_4=symbol_data_4,
        has_data=len(trade_stats_list) > 0,
        chart_url=chart_url,
        heatmap_url=heatmap_url,
        map_sort=map_sort,          
        map_page=map_page,          
        has_next_map=has_next_map,  
        has_prev_map=has_prev_map,  
        cache_buster=cache_buster,
        **filters 
    )

@app.route('/reports/symbol_detail', methods=['GET'])
@login_required
def reports_symbol_detail():
    # 1. Capture the symbol and page from the URL
    symbol = request.args.get('symbol') or request.args.get('underlying_filter')
    chart_metric = request.args.get('metric', 'Return Gross $')
    page = request.args.get('page', 1, type=int)
    per_page = 50  # Matches Dashboard consistency

    # 2. Filter query - Allow everything except the "Hidden" merged rows 
    # but ensure we keep rows that have a parent relationship.
    query = db.select(Trade).filter(
        db.or_(
            Trade.status != 'Merged',                # Keep normal trades
            Trade.merged_children_ids.like('PARENT:%') # Keep child executions
        )
    )
    
    if symbol and symbol.lower() != 'all':
        query = query.filter(Trade.underlying == symbol)

    # 3. Apply Global Filters (Date range, Account, etc.)
    query, filters = apply_global_filters(query)

    # Apply Dashboard-style sorting for Hierarchy
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    query = query.order_by(
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        db.case((Trade.merged_children_ids.like('PARENT:%'), 1), else_=0),
        Trade.id.asc()
    )

    # --- 🟢 PAGINATION INTEGRATION (MATCHES DASHBOARD) ---
    pagination_result = db.paginate(
        select=query, 
        page=page, 
        per_page=per_page, 
        error_out=False
    )
    
    # We keep all_trades for stats, but use pagination_result.items for the table
    all_trades = db.session.execute(query).scalars().all()
    
    # --- DATA TRANSFORMATION (USING PAGINATED ITEMS) ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        db_action = t.action or ""
        db_strategy = t.strategy or ""
        display_action = 'MERGED' if is_parent_summary else db_action

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': display_action,
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                                                                                                                                                
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': db_strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': raw_ids 
        })

    # --- 4. DATA PROCESSING (STATISTICS) ---
    if all_trades:
        # 1. Get stats for the grid (using all_trades)
        stats = get_detailed_performance_stats(
            all_trades, chart_metric, filters.get('start_date'), filters.get('end_date')
        )
        
        # 2. Create the daily data for the chart from ALL closed trades
        closed_symbol_trades = [t for t in all_trades if t.net_pnl is not None and t.exit_date is not None]
        
        if closed_symbol_trades:
            # Create DataFrame, converting to datetime first to ensure Pandas methods work
            df_chart = pd.DataFrame([{
                'exit_date': pd.to_datetime(t.exit_date).normalize(), 
                'net_pnl': t.net_pnl 
            } for t in closed_symbol_trades])
            
            # GROUP BY DATE to get daily sums
            df_daily = df_chart.groupby('exit_date')['net_pnl'].sum().reset_index()
            df_daily.sort_values('exit_date', inplace=True)
            
            # Prep labels and values
            df_daily['date_str'] = df_daily['exit_date'].dt.strftime('%Y-%m-%d')
            
            stats['daily_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['daily_values_json'] = json.dumps(df_daily['net_pnl'].tolist())
            
            # Cumulative PnL
            df_daily['Cumulative PnL'] = df_daily['net_pnl'].cumsum()
            stats['equity_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['equity_values_json'] = json.dumps(df_daily['Cumulative PnL'].tolist())
            
            stats['has_data'] = True
            stats['daily_chart_url'] = True 
        else:
            stats['has_data'] = False

    else:
        stats = {
            'has_data': False, 'total_net_pnl': 0.0, 'total_gross_pnl': 0.0,
            'total_costs': 0.0, 'total_trades_value': 0, 'win_percentage': "0.00%",
            'profit_factor': "0.00", 'avg_win': 0.0, 'pnl_std_dev': 0.0,
            'avg_loss': 0.0, 'biggest_win': 0.0, 'biggest_loss': 0.0,
            'gross_profit': 0.0, 'gross_loss': 0.0, 'sharpe_ratio': 0.0,
            'expectancy': 0.0, 'sqn': 0.0, 'kelly': 0.0, 'r_multiple': 0.0,
            'max_drawdown_val': 0.0, 'recovery_factor': 0.0, 'max_win_streak': 0,
            'max_loss_streak': 0, 'chart_url': url_for('static', filename='charts/no_data.png'),
            'cache_buster': str(int(time.time()))
        }

    # 5. Get Dropdowns for the Sidebar
    unique_underlyings = db.session.execute(db.select(Trade.underlying).distinct().order_by(Trade.underlying)).scalars().all()
    unique_strategies = db.session.execute(db.select(Trade.strategy).distinct().filter(Trade.strategy != None).order_by(Trade.strategy)).scalars().all()

    # --- 5. HEADERS ---
    headers = get_table_headers(trade_data)

    # 6. Render
    return render_template(
        'reports/symbol_detail.html',
        symbol=symbol,
        headers=headers,    
        journal=trade_data,   
        pagination=pagination_result, 
        all_trades=all_trades,
        chart_metric=chart_metric,
        time_stamp=str(int(time.time())),  # Forces browser cache bypass
        **stats,
        **filters
    )

@app.route('/reports/daily', methods=['GET'])
@login_required
def reports_daily():
    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    daily_labels = []
    daily_values = []

    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # filters contains 'start_date' and 'end_date'
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 2. EXECUTE & DATA PREP ---
    closed_trades = db.session.execute(query).scalars().all()
    # Filter for closed trades with valid dates
    closed_trades = [t for t in closed_trades if t.net_pnl is not None and t.exit_date is not None]

    trade_stats_list = []
    time_stamp = str(int(time.time()))

    if closed_trades:
        data = [{
            'exit_date': t.exit_date,
            'net_pnl': t.net_pnl, 
            'commission': t.commission or 0,
            'fees': t.fees or 0,
            'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
            'is_win': 1 if t.net_pnl > 0 else 0,
            'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
            'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
        } for t in closed_trades]

        df = pd.DataFrame(data)
        
        # --- 3. AGGREGATE BY DAY ---
        # Instead of 'W-SAT', we just normalize to the date
        df['Day_Start'] = df['exit_date'].dt.normalize()

        df_stats = df.groupby('Day_Start').agg({
            'net_pnl': ['sum', 'mean', 'count'], 
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_win': 'sum',
            'gross_profit': 'sum',
            'gross_loss': 'sum'
        })
        
        df_stats.columns = [
            'Return Net PnL', 'Average Return $', '# of Trades', 
            'Return Gross PnL', 'comm_sum', 'fees_sum', '# of Wins', 'gp_sum', 'gl_sum'
        ]
        df_stats.reset_index(inplace=True)

        # --- 4. DERIVED METRICS ---
        df_stats['Commissions & Fees'] = df_stats['comm_sum'] + df_stats['fees_sum']
        df_stats['Win %'] = (df_stats['# of Wins'] / df_stats['# of Trades']) * 100
        df_stats['Profit Factor'] = df_stats.apply(lambda row: row['gp_sum'] / row['gl_sum'] if row['gl_sum'] > 0 else 0.0, axis=1)
        
        # Label for the Table (e.g., "Jan 26, 2026")
        df_stats['Day_Label'] = df_stats['Day_Start'].dt.strftime('%b %d, %Y')
        # URL-friendly date for the link to daily_detail (e.g., "2026-01-26")
        df_stats['Date_Str'] = df_stats['Day_Start'].dt.strftime('%Y-%m-%d')

        # --- 5. CHART GENERATION ---
        # Ensure you have a 'create_daily_pnl_chart' function or reuse a generic one
        create_daily_pnl_chart(
            df_stats, 
            'Return Net PnL', 
            filters.get('start_date'), 
            filters.get('end_date')
        )

        df_stats.sort_values(by='Day_Start', ascending=True, inplace=True)
        trade_stats_list = df_stats.to_dict('records')

        # 1. Extract the data into lists
        daily_labels = [s['Date_Str'] for s in trade_stats_list]
        daily_values = [float(s['Return Net PnL']) for s in trade_stats_list]

    return render_template(
        'reports/daily.html',
        time_stamp=time_stamp,
        **get_summary_card_stats(closed_trades, filters),
        trade_stats_list=trade_stats_list,
        daily_labels_json=json.dumps(daily_labels),
        daily_values_json=json.dumps(daily_values),
        has_data=len(trade_stats_list) > 0,
        **filters 
    )

@app.route('/reports/daily_detail/<trade_date>')
@login_required
def reports_daily_detail(trade_date):
    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # 1. Query the database
    query = db.select(Trade).filter(
        Trade.user_id == current_user.id, 
        Trade.status.in_(['Open', 'Closed', 'Merged']),
    )

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    q_filter = request.args.get('quick_filter', '')
    query, filters = apply_global_filters(query, ignore_dates=True)
    filters['quick_filter'] = q_filter

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends
    
    # 2. Family Sorting logic (Synchronized with Dashboard)
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)

    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
        db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    query = query.order_by(
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        # 1. Force the Parent to the top of the group (Parent is 0, Child is 1)
        db.case(
            (Trade.merged_children_ids.like('PARENT:%'), 1), 
            else_=0
        ),
        # 2. Sort the children by ID (execution order) within that group
        Trade.id.asc()
    )

    # Load only the trades with a row opened or closed on this date, plus the rest
    # of their legs. Loading every trade and picking the day out afterwards took
    # 7+ seconds with 50K trades, and got slower as the journal grew.
    try:
        day_start = datetime.datetime.strptime(trade_date, '%Y-%m-%d')
    except ValueError:
        flash("That isn't a valid date.", "warning")
        return redirect(url_for('reports_daily'))
    day_end = day_start + datetime.timedelta(days=1)
    families_on_date = db.select(family_id).filter(
        Trade.user_id == current_user.id,
        or_(
            and_(Trade.exit_date >= day_start, Trade.exit_date < day_end),
            and_(Trade.entry_date >= day_start, Trade.entry_date < day_end)
        )
    )
    query = query.filter(family_id.in_(families_on_date))

    all_trades_raw = db.session.execute(query).scalars().all()

    # 3. Filter for this specific date
    def on_this_date(t):
        return ((t.exit_date and t.exit_date.strftime('%Y-%m-%d') == trade_date) or
                (t.entry_date and t.entry_date.strftime('%Y-%m-%d') == trade_date))

    def parent_of(t):
        ids = str(t.merged_children_ids or '')
        return ids.split(':', 1)[1] if ids.startswith('PARENT:') else None

    # Pick the main rows (not child legs) that belong to this date, then add
    # ALL the child legs of the merged trades among them, so a merged row can
    # be expanded like on the Dashboard. Child legs are matched by their parent,
    # not their own dates, because a leg opened on another day would be missed.
    # The stats and charts keep using the date's own rows (daily_trades_raw).
    daily_trades_raw = [t for t in all_trades_raw if on_this_date(t)]
    shown_ids = {str(t.id) for t in daily_trades_raw if not parent_of(t)}
    table_trades_raw = [
        t for t in all_trades_raw
        if str(t.id) in shown_ids or parent_of(t) in shown_ids
    ]

    # 4. DATA TRANSFORMATION (Synchronized with Dashboard Logic)
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in table_trades_raw:
        # 1. Standardize the ID string
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        
        # 2. Define Hierarchy Flags (Clean logic)
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        # 3. Status Logic
        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': 'MERGED' if is_parent_summary else (t.action or ""),
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                                                                                                                                                                                                                                                                                       
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else "None",
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary, 
            'merged_children_ids': raw_ids
        })

    # --- 5. HEADERS --- (NEW CENTRALIZED CALL)
    headers = get_table_headers(trade_data)

    # 6. Stats
    closed_here = [t for t in daily_trades_raw if t.exit_date and t.exit_date.strftime('%Y-%m-%d') == trade_date]
    stats = get_detailed_performance_stats(closed_here)

    # Set the dates for the stats grid
    stats['start_date'] = trade_date
    stats['end_date'] = trade_date

    # Remove conflicting keys from filters so render_template doesn't crash
    filters.pop('start_date', None)
    filters.pop('end_date', None)

    # --- 7. CHART DATA AGGREGATION FOR THIS DATE ---
    symbol_pnl_dict = {}
    symbol_options_qty_dict = {}

    # Left chart: Uses your standard daily trades loop (untouched)
    for t in daily_trades_raw:
        sym = t.underlying
        if not sym:
            continue
        symbol_pnl_dict[sym] = symbol_pnl_dict.get(sym, 0.0) + (t.net_pnl or 0)

    # Right chart: Breaks down 'options_quantity' per symbol using your exact stats logic
    for t in closed_here:
        sym = t.underlying
        if not sym:
            continue
        opt_type = str(t.option_type or "").upper()
        if opt_type in ['PUT', 'CALL']:
            qty = abs(t.quantity or 0)
            symbol_options_qty_dict[sym] = symbol_options_qty_dict.get(sym, 0) + qty

    sorted_pnl = sorted(symbol_pnl_dict.items(), key=lambda x: x[1])
    sorted_qty = sorted(symbol_options_qty_dict.items(), key=lambda x: x[1])

    symbol_pnl_data = json.dumps({
        "labels": [item[0] for item in sorted_pnl],
        "values": [round(item[1], 2) for item in sorted_pnl]
    })

    symbol_options_qty_data = json.dumps({
        "labels": [item[0] for item in sorted_qty],
        "values": [item[1] for item in sorted_qty]
    })
    # -----------------------------------------------

    return render_template(
        'reports/daily_detail.html',
        journal=trade_data,   # Changed from 'all_trades' to 'journal' to match dashboard
        headers=headers,
        trade_date=trade_date,
        all_trades=daily_trades_raw,
        symbol_pnl_data=symbol_pnl_data,
        symbol_options_qty_data=symbol_options_qty_data,
        **stats,
        **filters
    )

@app.route('/reports/weekly', methods=['GET'])
@login_required
def reports_weekly():

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    # Start with base query (Matching your Monthly setup)
    weekly_labels = []
    weekly_values = []

    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # filters contains 'start_date' and 'end_date'
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 2. EXECUTE & DATA PREP ---
    closed_trades = db.session.execute(query).scalars().all()
    closed_trades = [t for t in closed_trades if t.net_pnl is not None and t.exit_date is not None]

    trade_stats_list = []
    time_stamp = str(int(time.time()))

    if closed_trades:
        # Create initial list of dictionaries
        data = [{
            'exit_date': t.exit_date,
            'net_pnl': t.net_pnl, 
            'commission': t.commission or 0,
            'fees': t.fees or 0,
            'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
            'is_win': 1 if t.net_pnl > 0 else 0,
            'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
            'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
        } for t in closed_trades]

        df = pd.DataFrame(data)
        # Week ending Saturday logic
        df['Week_Start'] = df['exit_date'].dt.to_period('W-SAT').dt.start_time

        # --- 3. AGGREGATE (Matching your Monthly Engine keys) ---
        df_stats = df.groupby('Week_Start').agg({
            'net_pnl': ['sum', 'mean', 'count'], 
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_win': 'sum',
            'gross_profit': 'sum',
            'gross_loss': 'sum'
        })
        
        # Flatten columns to match your template expectations
        df_stats.columns = [
            'Return Net PnL', 'Average Return $', '# of Trades', 
            'Return Gross PnL', 'comm_sum', 'fees_sum', '# of Wins', 'gp_sum', 'gl_sum'
        ]
        df_stats.reset_index(inplace=True)

        # --- 4. DERIVED METRICS ---
        df_stats['Commissions & Fees'] = df_stats['comm_sum'] + df_stats['fees_sum']
        df_stats['Win %'] = (df_stats['# of Wins'] / df_stats['# of Trades']) * 100
        df_stats['Profit Factor'] = df_stats.apply(lambda row: row['gp_sum'] / row['gl_sum'] if row['gl_sum'] > 0 else 0.0, axis=1)
        
        # SATURDAY LABEL for Table
        df_stats['Week_Label'] = (df_stats['Week_Start'] + pd.Timedelta(days=6)).dt.strftime('%b %d, %Y')

        # --- 5. CHART GENERATION (Inside the IF block, exactly like Monthly) ---
        # We pass df_stats and the metric name to your existing function pattern
        create_weekly_pnl_chart(
            df_stats, 
            'Return Net PnL', 
            filters.get('start_date'), 
            filters.get('end_date')
        )

        # Sort for the Table (Newest first)
        df_stats.sort_values(by='Week_Start', ascending=True, inplace=True)
        trade_stats_list = df_stats.to_dict('records')

    if trade_stats_list:
        # Assuming stats list contains 'Week_Label' and 'Return Net PnL'
        weekly_labels = [s['Week_Label'] for s in trade_stats_list]
        weekly_values = [float(s['Return Net PnL']) for s in trade_stats_list]

    # --- 6. RENDER ---
    return render_template(
        'reports/weekly.html',
        time_stamp=time_stamp,
        **get_summary_card_stats(closed_trades, filters),
        trade_stats_list=trade_stats_list,
        weekly_labels_json=json.dumps(weekly_labels),
        weekly_values_json=json.dumps(weekly_values),
        has_data=len(trade_stats_list) > 0,
        **filters 
    )

@app.route('/reports/weekly/<int:year>/<int:month>/<int:day>', methods=['GET'], endpoint='weekly_report_detail')
@login_required
def weekly_report_detail(year, month, day):
    # --- 1. SETUP WEEK DATE RANGE (Sunday to Saturday) ---
    try:
        # 1. Establish the clean start date at midnight
        start_date = datetime.datetime(year, month, day, 0, 0, 0)
        
        # 2. Advance exactly 6 calendar days to get to Saturday
        saturday_date = start_date + datetime.timedelta(days=6)
        
        # 3. Apply the hardcoded end-of-day timestamp, matching your monthly route
        end_date = datetime.datetime(saturday_date.year, saturday_date.month, saturday_date.day, 23, 59, 59)
        
        # Format the title for charts and headers
        week_label = f"Week Ending {end_date.strftime('%b %d, %Y')}"

    except ValueError:
        flash("Invalid week date selected.", 'danger')
        return redirect(url_for('reports_weekly'))

    # --- 2. CAPTURE PARAMETERS ---
    chart_metric = request.args.get('metric', 'Return Net $')
    page = request.args.get('page', 1, type=int)
    per_page = 50

    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 3. THE "SILVER BULLET" QUERY ---
    query = db.select(Trade).filter(
        db.or_(
            Trade.status != 'Merged',
            Trade.merged_children_ids.like('PARENT:%')
        )
    )

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # 1. Let the global filters build their query (Accounts, Symbols, Strategies, and the bad dates)
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # 2. STRIP THE DATES OUT OF THE COMPILED SQL SUBQUERY
    # We look inside the query's WHERE clauses and remove the subquery filtering by global dates
    if hasattr(query, '_where_criteria') and len(query._where_criteria) > 0:
        clean_criteria = []
        for criterion in query._where_criteria:
            criterion_str = str(criterion)
            # If this criterion contains the subquery constraining by date(trade.exit_date), skip it!
            if 'date(trade.exit_date)' in criterion_str or 'date_1' in criterion_str:
                continue
            clean_criteria.append(criterion)
        query._where_criteria = tuple(clean_criteria)

    # 3. Clean up the filters dictionary so the template gets the right values
    filters.pop('start_date', None)
    filters.pop('end_date', None)
    filters.pop('quick_filter', None)

    # 4. Now safely apply ONLY the specific 7-day week constraints (using Exit Date)
    query = query.filter(
        Trade.exit_date >= start_date,
        Trade.exit_date <= end_date
    )

    # --- 4. HIERARCHY SORTING (Consistent with Dashboard/Monthly) ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    query = query.order_by(
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        db.case((Trade.merged_children_ids.like('PARENT:%'), 1), else_=0),
        Trade.id.asc()
    )

    # --- 5. PAGINATION & DATA FETCHING ---
    pagination_result = db.paginate(
        select=query, 
        page=page, 
        per_page=per_page, 
        error_out=False
    )
    
    all_trades = db.session.execute(query).scalars().all()

    # --- STATISTICS: Filter for Closed Trades ---
    closed_trades = get_valid_closed_trades(all_trades)

    # --- 6. DATA TRANSFORMATION (The Journal for the table) ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        db_action = t.action or ""
        display_action = 'MERGED' if is_parent_summary else db_action

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': display_action,
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                                                                                                                                                
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': raw_ids 
        })

    # --- 7. STATISTICS HELPER ---
    stats = get_detailed_performance_stats(
        closed_trades, 
        chart_metric=chart_metric,
        start_date_str=start_date.strftime('%Y-%m-%d'),
        end_date_str=end_date.strftime('%Y-%m-%d')
    )

    # --- HEADERS ---
    headers = get_table_headers(trade_data)

    # --- 8. DAILY BAR CHART GENERATION ---
    daily_chart_url = None

    if all_trades:
        # 1. Create a date range covering exactly this 7-day week
        all_dates = pd.date_range(start=start_date.date(), end=end_date.date())
        
        # 2. Convert the full range into a Series so we can easily filter out weekends
        week_series = pd.Series(all_dates)
        
        # 3. Keep only Monday (0) through Friday (4) -> Removes Sat (5) and Sun (6)
        weekday_dates = week_series[week_series.dt.dayofweek < 5]
        
        df_trades = pd.DataFrame([{
            'exit_date': pd.to_datetime(t.exit_date),
            'pnl': float(t.net_pnl or 0)
        } for t in all_trades if t.status == 'Closed' and t.exit_date])

        if not df_trades.empty:
            df_trades['exit_date'] = df_trades['exit_date'].dt.normalize()
            daily_pnl = df_trades.groupby('exit_date')['pnl'].sum()
            
            # 4. Reindex using only the 5 business weekdays
            full_week_series = daily_pnl.reindex(weekday_dates, fill_value=0.0)
            
            # Format labels as Day Names (e.g., "Mon May 18")
            labels = [d.strftime('%a %b %d') for d in full_week_series.index]
            values = full_week_series.values.astype(float)

            # Unique filename prefix for this week
            base_filename = f"weekly_detail_{year}_{month}_{day}"
            
            # 1. Generate Light Version
            draw_bar_chart(
                app, 
                labels=np.array(labels), 
                values=np.array(values), 
                title=f"Daily Net PnL: {week_label}",
                xlabel="Day of Week", 
                ylabel="Net PnL ($)", 
                filename=f"{base_filename}_light.png", 
                figsize=(10,6),
                is_dark=False
            )

            # 2. Generate Dark Version
            draw_bar_chart(
                app, 
                labels=np.array(labels), 
                values=np.array(values), 
                title=f"Daily Net PnL: {week_label}",
                xlabel="Day of Week", 
                ylabel="Net PnL ($)", 
                filename=f"{base_filename}_dark.png", 
                figsize=(10,6),
                is_dark=True
            )
            
            daily_chart_url = url_for('static', filename=f'charts/{base_filename}.png')

    daily_labels_json = json.dumps(list(labels))
    daily_values_json = json.dumps(list(values))

    # --- 9. EQUITY CURVE GENERATION (Replacing the old logic) ---
    # 1. Filter and create DataFrame
    df_equity = pd.DataFrame([{
        'date': pd.to_datetime(t.exit_date).date(),
        'pnl': float(t.net_pnl or 0)
    } for t in all_trades if t.status == 'Closed' and t.exit_date])

    if not df_equity.empty:
        # 2. Group by date to get 1 point per day
        df_equity = df_equity.groupby('date')['pnl'].sum().reset_index()
        
        # 3. Sort chronologically (fixes your descending axis issue)
        df_equity = df_equity.sort_values('date')
        
        # 4. Calculate cumulative sum
        df_equity['cumulative'] = df_equity['pnl'].cumsum()
        
        equity_labels = df_equity['date'].apply(lambda x: x.strftime('%Y-%m-%d')).tolist()
        cumulative_equity = df_equity['cumulative'].tolist()
    else:
        equity_labels = []
        cumulative_equity = []

    # --- 9. RENDER ---
    return render_template(
        'reports/weekly_detail.html',
        time_stamp=int(time.time()),
        equity_labels_json=json.dumps(equity_labels),
        equity_values_json=json.dumps(cumulative_equity),
        daily_labels_json=daily_labels_json,
        daily_values_json=daily_values_json,
        # Keep daily_chart_url as True so _stats_grid.html knows to show the canvas
        daily_chart_url=True,
        year=year,
        month=month,
        day=day,
        week_label=week_label,
        journal=trade_data,
        pagination=pagination_result,
        headers=headers,
        all_trades=all_trades,
        chart_metric=chart_metric,
        **stats,
        **filters
    )

@app.route('/reports/monthly', methods=['GET'])
@login_required
def reports_monthly():
    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # filters contains 'start_date' and 'end_date'
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 2. DROPDOWN LISTS (Sidebar Consistency) ---
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    unique_strategies = db.session.execute(
        db.select(Trade.strategy)
        .distinct()
        .filter(Trade.strategy != None, Trade.strategy != '')
    ).scalars().all()
    unique_strategies.sort()

    # --- 3. EXECUTE & DATA PREP ---
    # 1. Fetch the data first
    all_trades = db.session.execute(query).scalars().all()
    
    # 2. Now pass that data into your helper function
    closed_trades = get_valid_closed_trades(all_trades)
    # closed_trades = db.session.execute(query).scalars().all()
    # closed_trades = [t for t in closed_trades if t.net_pnl is not None and t.exit_date is not None]

    trade_stats_list = []
    time_stamp = str(int(time.time()))
    chart_url = url_for('static', filename='charts/reports_monthly_pnl_bar.png', t=time_stamp)

    # Data container for Pandas
    data = []
    if closed_trades:
        data = [
            {
                'Month': t.exit_date.strftime('%Y-%m'), 
                'net_pnl': t.net_pnl, 
                'commission': t.commission or 0,
                'fees': t.fees or 0,
                'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
                'is_win': 1 if t.net_pnl > 0 else 0, 
                'is_trade': 1, 
                'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
                'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
            } for t in closed_trades
        ]

    # --- 4. DATAFRAME PROCESSING ---
    if data:
        df = pd.DataFrame(data)
        aggregations = {
            'net_pnl': ['sum', 'mean'], 
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_trade': 'sum', 
            'is_win': 'sum', 
            'gross_profit': 'sum', 
            'gross_loss': 'sum',   
        }
        df_stats = df.groupby('Month').agg(aggregations)
        df_stats.columns = ['_'.join(col).strip() for col in df_stats.columns.values]
        df_stats.reset_index(inplace=True)

        # Map to final dictionary format
        for _, row in df_stats.iterrows():
            trade_stats_list.append({
                'Month': row['Month'],
                'Return Net PnL': row['net_pnl_sum'],
                'Average Return $': row['net_pnl_mean'],
                'Return Gross PnL': row['gross_pnl_sum'],
                '# of Trades': int(row['is_trade_sum']),
                'Win %': (row['is_win_sum'] / row['is_trade_sum']) * 100 if row['is_trade_sum'] else 0,
                'Profit Factor': row['gross_profit_sum'] / row['gross_loss_sum'] if row['gross_loss_sum'] else 0.0,
                'Commissions & Fees': row['commission_sum'] + row['fees_sum'],
                'Year': int(row['Month'].split('-')[0]),
                'Month_Num': int(row['Month'].split('-')[1]),
                'Is_Historical': False
            })

    # --- 3.5 HISTORICAL DATA MERGE (Merge-Aware Version) ---
    s_str = filters.get('start_date') or '2000-01-01'
    e_str = filters.get('end_date') or '2099-12-31'

    try:
        f_start = dt.strptime(s_str, '%Y-%m-%d').date()
        f_end = dt.strptime(e_str, '%Y-%m-%d').date()
    except:
        f_start = datetime.date(2000, 1, 1)
        f_end = datetime.date(2099, 12, 31)

    hist_query = db.select(HistoricalSummary).filter_by(user_id=current_user.id)
    historical_records = db.session.execute(hist_query).scalars().all()

    for h in historical_records:
        h_date = datetime.date(h.year, h.month, 1)
        
        if f_start <= h_date <= f_end:
            formatted_month = f"{h.year}-{h.month:02d}"
            
            # Look for an existing entry in the list (from live trades)
            existing_item = next((item for item in trade_stats_list if item['Month'] == formatted_month), None)
            
            if existing_item:
                # MERGE: Add the historical values to the live values
                existing_item['Return Net PnL'] += h.net_pnl
                existing_item['Return Gross PnL'] += h.gross_pnl
                existing_item['# of Trades'] += h.trade_count
                existing_item['Commissions & Fees'] += h.fees
                
                # --- ADD THESE TWO LINES ---
                existing_item['Win %'] = h.win_pct # Or a weighted avg if you prefer
                existing_item['Profit Factor'] = h.profit_factor # Use the historical value
                # ---------------------------

                existing_item['Is_Historical'] = True 
                
                if existing_item['# of Trades'] > 0:
                    existing_item['Average Return $'] = existing_item['Return Net PnL'] / existing_item['# of Trades']
            else:
                # ADD NEW: Standard append if no live trades existed
                trade_stats_list.append({
                    'Month': formatted_month,
                    'Return Net PnL': h.net_pnl,
                    'Average Return $': h.avg_return,
                    'Return Gross PnL': h.gross_pnl,
                    '# of Trades': h.trade_count,
                    'Win %': h.win_pct,
                    'Profit Factor': h.profit_factor,
                    'Commissions & Fees': h.fees,
                    'Year': h.year,
                    'Month_Num': h.month,
                    'Is_Historical': True
                })

    # Sort descending so newest is at the top or bottom
    trade_stats_list.sort(key=lambda x: x['Month'], reverse=False)

    # --- 5. CHART GENERATION & JSON PREP ---
    # We build the JSON from the processed list, not the raw DataFrame columns
    if trade_stats_list:
        # Generate the images using your existing helper
        # Note: Ensure you are passing the correct data to your helper
        # Since 'trade_stats_list' is already the processed data, 
        # this matches your weekly pattern perfectly.
        
        # Sort ascending for the chart (Left to Right)
        trade_stats_list.sort(key=lambda x: x['Month'], reverse=False)
        
        # Extract labels and values directly from the list of dicts
        monthly_labels = [s['Month'] for s in trade_stats_list]
        monthly_values = [float(s['Return Net PnL']) for s in trade_stats_list]
        
        # Convert back to descending for the table display if needed
        trade_stats_list.sort(key=lambda x: x['Month'], reverse=False)
    else:
        monthly_labels = []
        monthly_values = []

    # --- 6. RENDER ---
    return render_template(
        'reports/monthly.html',
        time_stamp=time_stamp,
        **get_summary_card_stats(closed_trades, filters),
        chart_url=chart_url,
        trade_stats_list=trade_stats_list,
        monthly_labels_json=json.dumps(monthly_labels),
        monthly_values_json=json.dumps(monthly_values),
        has_data=len(trade_stats_list) > 0,
        **filters 
    )

def get_recap_filters():
    """Read the filter bar's Symbol and Strategy choices for the recap pages.

    Returns (underlying_f, strategy_f), each either 'ALL' or a list of names,
    matching how apply_global_filters reads them.
    """
    strategy_f = request.args.getlist('strategy_filter')
    underlying_f = request.args.getlist('underlying_filter')
    if not strategy_f or 'ALL' in strategy_f:
        strategy_f = 'ALL'
    if not underlying_f or 'ALL' in underlying_f:
        underlying_f = 'ALL'
    return underlying_f, strategy_f


def apply_recap_filters(query, underlying_f, strategy_f):
    """Apply the recap pages' Symbol and Strategy choices to a Trade query."""
    if underlying_f != 'ALL':
        query = query.filter(Trade.underlying.in_(underlying_f))
    if strategy_f != 'ALL':
        query = query.filter(Trade.strategy.in_(strategy_f))
    return query


def exclude_recap_dividends(query):
    """Recap pages show trading results only: drop Dividends-strategy and DIV rows.
    NULL strategy / option_type rows are kept (a plain != would drop them in SQL)."""
    return query.filter(
        or_(Trade.strategy.is_(None), Trade.strategy != 'Dividends'),
        or_(Trade.option_type.is_(None), Trade.option_type != 'DIV'),
    )


def green_days_label(green_days, trading_days):
    """Whole percent, except near 100% (or 0%), where it shows one decimal cut
    down (not rounded), so 232 of 233 days reads 99.5% instead of 100%."""
    if not trading_days:
        return "N/A"
    pct = green_days / trading_days * 100
    if green_days < trading_days and pct >= 99.5:
        return f"{math.floor(pct * 10) / 10:.1f}%"
    if green_days > 0 and pct < 0.5:
        return f"{max(math.floor(pct * 10) / 10, 0.1):.1f}%"
    return f"{pct:.0f}%"


def get_recap_breakdown(closed_trades):
    """Top 5 strategies, top 5 symbols and up to 5 losing symbols by net PnL,
    for the _recap_breakdown.html cards (recap pages and Overview)."""
    strat_perf = {}
    sym_perf = {}

    for t in closed_trades:
        # Aggregate by Strategy (Fallback to 'Uncategorized' if blank)
        strat = t.strategy.strip() if (t.strategy and t.strategy.strip()) else 'Uncategorized'
        if strat not in strat_perf:
            strat_perf[strat] = {'pnl': 0.0, 'win': 0, 'total': 0}
        strat_perf[strat]['pnl'] += t.net_pnl
        strat_perf[strat]['total'] += 1
        if t.net_pnl > 0:
            strat_perf[strat]['win'] += 1

        # Aggregate by Symbol/Ticker
        if t.symbol:
            # Strip out the "Merged " prefix if it exists, then clean whitespace
            sym = t.symbol.upper().replace('MERGED ', '').strip()
        else:
            sym = 'UNKNOWN'
        if sym not in sym_perf:
            sym_perf[sym] = {'pnl': 0.0, 'win': 0, 'total': 0}
        sym_perf[sym]['pnl'] += t.net_pnl
        sym_perf[sym]['total'] += 1
        if t.net_pnl > 0:
            sym_perf[sym]['win'] += 1

    # Sort and slice the datasets
    top_strategies = sorted(strat_perf.items(), key=lambda x: x[1]['pnl'], reverse=True)[:5]
    top_symbols = sorted(sym_perf.items(), key=lambda x: x[1]['pnl'], reverse=True)[:5]
    bottom_symbols = sorted(sym_perf.items(), key=lambda x: x[1]['pnl'])[:5]
    bottom_symbols = [item for item in bottom_symbols if item[1]['pnl'] < 0]
    return top_strategies, top_symbols, bottom_symbols


def get_recap_day_stats(closed_trades):
    """Green days, trading days and best day for the recap cards (net PnL per exit date)."""
    day_pnl = {}
    for t in closed_trades:
        if t.exit_date:
            d = t.exit_date.date() if hasattr(t.exit_date, 'date') else t.exit_date
            day_pnl[d] = day_pnl.get(d, 0.0) + (t.net_pnl or 0.0)
    trading_days = len(day_pnl)
    green_days = sum(1 for v in day_pnl.values() if v > 0)
    best_day_date, best_day_pnl = (max(day_pnl.items(), key=lambda kv: kv[1]) if day_pnl else (None, 0.0))
    return {
        'trading_days': trading_days,
        'green_days': green_days,
        'green_days_pct': (green_days / trading_days * 100) if trading_days else 0.0,
        'green_days_label': green_days_label(green_days, trading_days),
        'best_day_date': best_day_date,
        'best_day_pnl': best_day_pnl,
    }


def get_summary_card_stats(closed_trades, filters):
    """Everything _summary_cards.html needs (Gross PnL, Costs, Net PnL,
    Avg PnL / Day, Green Days), for the report pages that show those cards."""
    closed = get_valid_closed_trades(closed_trades)
    stats = get_detailed_performance_stats(
        closed,
        start_date_str=filters.get('start_date'),
        end_date_str=filters.get('end_date')
    )
    cards = {k: stats.get(k, 0.0) for k in
             ('total_gross_pnl', 'total_costs', 'total_net_pnl', 'avg_pnl_per_day')}
    cards.update(get_recap_day_stats(closed))
    return cards


def get_recap_filter_context(underlying_f, strategy_f):
    """Values base.html's filter bar needs to show the current choices."""
    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(
            Trade.user_id == current_user.id, Trade.strategy != None, Trade.strategy != ''
        ).order_by(Trade.strategy)
    ).scalars().all()
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().filter(
            Trade.user_id == current_user.id, Trade.underlying != None, Trade.underlying != ''
        ).order_by(Trade.underlying)
    ).scalars().all()
    return {
        'current_underlying': underlying_f,
        'current_strategy': strategy_f,
        'unique_strategies': unique_strategies,
        'unique_underlyings': unique_underlyings,
        'recap_filters_active': underlying_f != 'ALL' or strategy_f != 'ALL',
    }


@app.route('/reports/monthly-recap', methods=['GET', 'POST'])
@login_required
def reports_monthly_recap():
    # 1. ESTABLISH THE SELECTED MONTH & YEAR
    local_tz = pytz.timezone('US/Eastern')
    today_local = datetime.datetime.now(local_tz).date()
    
    selected_year = request.args.get('year', default=today_local.year, type=int)
    selected_month = request.args.get('month', default=today_local.month, type=int)

    # 1. ESTABLISH THE SELECTED MONTH & YEAR
    start_date_obj = datetime.date(selected_year, selected_month, 1)

    # Calculate the first day of the NEXT month for the query boundary
    if selected_month == 12:
        next_month_start = datetime.date(selected_year + 1, 1, 1)
    else:
        next_month_start = datetime.date(selected_year, selected_month + 1, 1)

    # UI Display: The actual last day of the current month
    end_date_obj = next_month_start - datetime.timedelta(days=1)
        
    start_date_str = start_date_obj.strftime('%Y-%m-%d')
    end_date_str = end_date_obj.strftime('%Y-%m-%d')

    # 2. STRICTLY FILTER TRADES BY THIS MONTH ONLY
    # Using < next_month_start captures everything up to 23:59:59 on the 30th
    query = db.select(Trade).filter(
        Trade.user_id == current_user.id,
        Trade.status != 'Merged',
        Trade.exit_date >= start_date_obj,
        Trade.exit_date < next_month_start
    )
    
    # Optional: Apply account-level isolation filters if you track them via session
    # The session holds account NAMES (one, or several comma-separated); map them to ids
    active_account_ids = get_active_account_ids(current_user.id)
    if active_account_ids:
        query = query.filter(Trade.account_id.in_(active_account_ids))

    # Trading results only: dividends are never part of the recap
    query = exclude_recap_dividends(query)

    # Symbol / Strategy choices from the filter bar at the top of the page
    underlying_f, strategy_f = get_recap_filters()
    query = apply_recap_filters(query, underlying_f, strategy_f)
        
    all_trades = db.session.execute(query.order_by(Trade.entry_date)).scalars().all()
    closed_trades = [t for t in all_trades if t.net_pnl is not None]

    # "Symbols Traded This Month" (dividends are already filtered out above)
    traded_symbols = sorted({t.underlying for t in all_trades if t.underlying})

    # 3. COMPUTE STATS & GENERATE THE MONTHLY LINE/BAR CHARTS
    stats = get_detailed_performance_stats(
        closed_trades, 
        chart_metric='Return Net $',
        start_date_str=start_date_str, 
        end_date_str=end_date_str      
    )

    # 4. COMPUTE DAILY HEATMAP STATS FOR THE RECAP CALENDAR
    daily_stats = {}
    for t in closed_trades:
        if t.exit_date:
            exit_date_str = t.exit_date.strftime('%Y-%m-%d')
            if exit_date_str not in daily_stats:
                daily_stats[exit_date_str] = {'pnl': 0.0, 'count': 0}
            daily_stats[exit_date_str]['pnl'] += t.net_pnl
            daily_stats[exit_date_str]['count'] += 1

    # =========================================================================
    # 4b. COMPUTE STRATEGY & SYMBOL BREAKDOWNS FOR TOP/BOTTOM TABLES
    # =========================================================================
    top_strategies, top_symbols, bottom_symbols = get_recap_breakdown(closed_trades)

    # 4c. GREEN DAYS / BEST DAY CARDS
    day_stats = get_recap_day_stats(closed_trades)

    # 5. GENERATE CALENDAR GRID FOR THIS MONTH
    month_name = start_date_obj.strftime('%B %Y')
    month_prefix = f"{selected_year}-{selected_month:02d}"
    calendar_grid = get_calendar_days_for_month(selected_year, selected_month)

    weeks_with_totals = []
    for week_num, week in enumerate(calendar_grid, start=1):
        week_pnl = 0.0
        week_count = 0
        for day_date in week:
            if day_date.month == selected_month: 
                date_str = day_date.strftime('%Y-%m-%d')
                day_data = daily_stats.get(date_str, {'pnl': 0.0, 'count': 0})
                week_pnl += day_data['pnl']
                week_count += day_data['count']
        
        weeks_with_totals.append({
            'days': week,
            'weekly_pnl': week_pnl,
            'weekly_count': week_count,
            'month_id': selected_month
        })

    recap_month_data = {
        'name': month_name,
        'pnl': sum(stats['pnl'] for date_str, stats in daily_stats.items()),
        'weeks': weeks_with_totals
    }

    # Available years/months for the selector dropdown navigation
    available_years = [today_local.year, today_local.year - 1]
    months_pool = [(i, datetime.date(2000, i, 1).strftime('%B')) for i in range(1, 13)]

    # Map dates key for stats grid chart compatibility
    stats['chart_labels_json'] = stats.get('chart_dates_json', '[]')

    return render_template(
        'reports/monthly_recap.html',
        time_stamp=int(time.time()),
        start_date_obj=start_date_obj,
        end_date_obj=end_date_obj,
        daily_stats=daily_stats,
        month_data=recap_month_data,
        selected_year=selected_year,
        selected_month=selected_month,
        available_years=available_years,
        months_pool=months_pool,
        top_strategies=top_strategies,
        top_symbols=top_symbols,
        bottom_symbols=bottom_symbols,
        all_trades=all_trades,
        traded_symbols=traded_symbols,
        **day_stats,
        **get_recap_filter_context(underlying_f, strategy_f),
        **stats
    )


@app.route('/historical/add', methods=['POST'])
@login_required
def add_historical_data():
    try:
        year = int(request.form.get('year'))
        month = int(request.form.get('month'))

        # Check for existing
        entry = HistoricalSummary.query.filter_by(user_id=current_user.id, year=year, month=month).first()

        if not entry:
            entry = HistoricalSummary(user_id=current_user.id, year=year, month=month)
            db.session.add(entry)

        # Force convert inputs to numbers
        entry.net_pnl = float(request.form.get('net_pnl') or 0)
        entry.fees = float(request.form.get('fees') or 0)
        entry.gross_pnl = float(request.form.get('gross_pnl') or 0)
        entry.avg_return = float(request.form.get('avg_return') or 0)
        entry.profit_factor = float(request.form.get('profit_factor') or 1.0)
        entry.win_pct = float(request.form.get('win_pct') or 0)
        entry.trade_count = int(request.form.get('trade_count') or 0)
        
        db.session.commit()
        flash(f"Data for {month}/{year} saved successfully!", "success")
    except Exception as e:
        db.session.rollback()
        print(f"SAVE ERROR: {e}") # This shows in your terminal
        flash(f"Error: {str(e)}", "danger")
        
    return redirect(url_for('reports_monthly'))

@app.route('/historical/delete/<int:year>/<int:month>', methods=['POST'])
@login_required
def delete_historical_data(year, month):
    entry = HistoricalSummary.query.filter_by(
        user_id=current_user.id, 
        year=year, 
        month=month
    ).first()

    if entry:
        db.session.delete(entry)
        db.session.commit()
        flash(f'Historical data for {month}/{year} deleted.', 'info')
    
    return redirect(url_for('reports_monthly'))

@app.route('/reports/monthly/<int:year>/<int:month>', methods=['GET'], endpoint='monthly_report_detail')
@login_required
def monthly_report_detail(year, month):
    # --- 1. SETUP DATE RANGE ---
    try:
        last_day = calendar.monthrange(year, month)[1]
        start_date = datetime.datetime(year, month, 1, 0, 0, 0)
        end_date = datetime.datetime(year, month, last_day, 23, 59, 59)       
        month_name = calendar.month_name[month]

    except ValueError:
        flash("Invalid month or year selected.", 'danger')
        return redirect(url_for('reports_monthly'))

    # --- 2. CAPTURE PARAMETERS ---
    chart_metric = request.args.get('metric', 'Return Net $')
    page = request.args.get('page', 1, type=int)
    per_page = 50

    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 3. THE "SILVER BULLET" QUERY (Consistent with Symbol Detail) ---
    # We include 'PARENT:%' children and exclude 'Merged' standalone rows
    query = db.select(Trade).filter(
        db.or_(
            Trade.status != 'Merged',
            Trade.merged_children_ids.like('PARENT:%')
        )
    )

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # Apply global filters first
    query, filters = apply_global_filters(query)

    # The month/year constraint (using Exit Date)
    in_month = db.and_(
        Trade.exit_date >= start_date,
        Trade.exit_date <= end_date
    )

    # Rows for the trade table: every trade closed this month, plus ALL the
    # child legs of any merged trade closed this month, so the merged row can
    # be expanded like on the Dashboard. Child legs often have no exit date of
    # their own, so the plain month filter would drop them.
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'),
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )
    families_in_month = (
        db.select(Trade.id)
        .filter(in_month, Trade.status != 'Merged')
        .scalar_subquery()
    )
    table_query = query.filter(family_id.in_(families_in_month))

    # Everything else on the page (stats, charts) uses only the month's own rows
    query = query.filter(in_month)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    # --- 4. HIERARCHY SORTING (Consistent with Dashboard/Symbol Detail) ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    family_order = (
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        db.case((Trade.merged_children_ids.like('PARENT:%'), 1), else_=0),
        Trade.id.asc()
    )

    query = query.order_by(*family_order)
    table_query = table_query.order_by(*family_order)

    # --- 5. PAGINATION & DATA FETCHING ---
    pagination_result = db.paginate(
        select=table_query, 
        page=page, 
        per_page=per_page, 
        error_out=False
    )
    
    # Still need all_trades for the performance statistics at the top
    all_trades = db.session.execute(query).scalars().all()

    # --- STATISTICS: Use the Standardized Helper to verify Closed Trades ---
    closed_trades = get_valid_closed_trades(all_trades)

    # --- 6. DATA TRANSFORMATION (The "Journal" for the table) ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        # Status Logic
        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        db_action = t.action or ""
        display_action = 'MERGED' if is_parent_summary else db_action

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': display_action,
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                        
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': raw_ids 
        })

    # --- 7. STATISTICS HELPER ---
    # Sum them manually here to see what Python sees
    manual_gross = sum((t.net_pnl + (t.commission or 0) + (t.fees or 0)) for t in closed_trades if t.net_pnl is not None)
    manual_net = sum(t.net_pnl for t in closed_trades if t.net_pnl is not None)

    # Check for 'sneaky' open trades that might have ended up in all_trades
    open_trades = [t for t in all_trades if t.status == 'Open']
    stats = get_detailed_performance_stats(
        closed_trades, 
        chart_metric=chart_metric,
        start_date_str=start_date.strftime('%Y-%m-%d'),
        end_date_str=end_date.strftime('%Y-%m-%d')
    )

    # --- 8. SIDEBAR DROPDOWNS ---
    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(Trade.strategy != None, Trade.strategy != '').order_by(Trade.strategy)
    ).scalars().all()

    # --- HEADERS --- (NEW CENTRALIZED CALL)
    headers = get_table_headers(trade_data)

    # --- 8b. DAILY BAR CHART GENERATION ---
    daily_chart_url = None

    if all_trades:
        # Use the start_date and end_date already calculated in Section 1 of your route
        all_dates = pd.date_range(start=start_date, end=end_date)
        
        # Create the DataFrame from trades
        df_trades = pd.DataFrame([{
            'exit_date': pd.to_datetime(t.exit_date),
            'pnl': float(t.net_pnl or 0)
        } for t in all_trades if t.status == 'Closed' and t.exit_date])

        if not df_trades.empty:
            # Group and sum
            daily_pnl = df_trades.groupby('exit_date')['pnl'].sum()
            
            # Reindex to fill missing days with 0.0
            full_month_series = daily_pnl.reindex(all_dates, fill_value=0.0)
            
            # FIX: Convert to explicitly typed lists
            # We use a string prefix or space to force Matplotlib to treat these as labels (categories)
            labels = [d.strftime('%d') for d in full_month_series.index]
            values = full_month_series.values.astype(float) # Ensure they are floats, not objects

            # --- 8b. DAILY BAR CHART GENERATION (Updated for Dark Mode) ---
            # Define the base name without the extension
            base_filename = f"daily_pnl_{year}_{month}"
            
            # 1. Generate Light Version
            draw_bar_chart(
                app, 
                labels=np.array(labels), 
                values=np.array(values), 
                title=f"Daily Net PnL: {month_name} {year}",
                xlabel="Day of Month", 
                ylabel="Net PnL ($)", 
                filename=f"{base_filename}_light.png", # Added _light
                figsize=(10,6),
                is_dark=False
            )

            # 2. Generate Dark Version
            draw_bar_chart(
                app, 
                labels=np.array(labels), 
                values=np.array(values), 
                title=f"Daily Net PnL: {month_name} {year}",
                xlabel="Day of Month", 
                ylabel="Net PnL ($)", 
                filename=f"{base_filename}_dark.png", # Added _dark
                figsize=(10,6),
                is_dark=True
            )
            
            # Pass the base URL to the template (the HTML will append _light/_dark)
            daily_chart_url = url_for('static', filename=f'charts/{base_filename}.png')

        # --- 8c. SYMBOL HEATMAP GENERATION ---
        heatmap_url = None
        
# --- 8c. SYMBOL HEATMAP GENERATION ---
        heatmap_url = None
        
        # 1. Capture BOTH variables from the URL here
        map_sort = request.args.get('map_sort', 'Trade Count')
        map_limit = request.args.get('map_limit', 25, type=int) 
        map_page = request.args.get('map_page', 1, type=int) # Get current page for heatmap pagination

        if all_trades:
            heat_data = []
            for t in all_trades:
                raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
                if 'PARENT:' not in raw_ids:
                    heat_data.append({
                        'underlying': t.underlying,
                        'net_pnl': float(t.net_pnl or 0)
                    })

            df_for_heat = pd.DataFrame(heat_data)

            if not df_for_heat.empty:
                # 1. Aggregate data by symbol
                df_symbols = df_for_heat.groupby('underlying').agg(
                    net_pnl=('net_pnl', 'sum'),
                    count=('net_pnl', 'size')
                ).reset_index()

                df_symbols.loc[:, 'size_metric'] = df_symbols['count']

                # 2. Sort the entire list first so pagination is consistent
                if map_sort == 'PnL':
                    df_symbols = df_symbols.reindex(df_symbols.net_pnl.abs().sort_values(ascending=False).index)
                else:
                    df_symbols = df_symbols.sort_values(by='count', ascending=False)

                # 3. Pagination Slicing Logic
                map_limit = 25  # Fixed at 25 for better visibility
                total_symbols = len(df_symbols)
                start_idx = (map_page - 1) * map_limit
                end_idx = start_idx + map_limit
                
                # Slice the dataframe for the current page
                df_page = df_symbols.iloc[start_idx:end_idx]

                # 4. Create navigation flags for the HTML template
                has_next_map = end_idx < total_symbols
                has_prev_map = map_page > 1

                # --- Housekeeping: Remove old heatmap images ---
                image_dir = os.path.join(app.root_path, 'static', 'images')
                for old_file in glob.glob(os.path.join(image_dir, "monthly_heatmap_*.png")):
                    try:
                        os.remove(old_file)
                    except Exception:
                        pass # Ignore if file is currently being accessed

                # 5. Define the BASE name (WITHOUT _light or _dark)
                safe_name = map_sort.replace(' ', '_')
                base_heatmap_name = f"monthly_heatmap_{year}_{month}_{safe_name}_p{map_page}"
                
                # 6. Call the drawing function TWICE
                # Generate Light Version
                draw_symbol_treemap(
                    app, 
                    df_page, 
                    filename=f"{base_heatmap_name}_light.png",
                    sort_by=map_sort,
                    is_dark=False
                )
                
                # Generate Dark Version
                draw_symbol_treemap(
                    app, 
                    df_page, 
                    filename=f"{base_heatmap_name}_dark.png",
                    sort_by=map_sort,
                    is_dark=True
                )
                
                # 7. Set the URL using the .png extension so the HTML .replace() works
                heatmap_url = url_for('static', filename=f'charts/{base_heatmap_name}.png')

    daily_labels_json = json.dumps(list(labels))
    daily_values_json = json.dumps(list(values))

    # --- 9. EQUITY CURVE GENERATION (Replacing the old logic) ---
    # 1. Filter and create DataFrame
    df_equity = pd.DataFrame([{
        'date': pd.to_datetime(t.exit_date).date(),
        'pnl': float(t.net_pnl or 0)
    } for t in all_trades if t.status == 'Closed' and t.exit_date])

    if not df_equity.empty:
        # 2. Group by date to get 1 point per day
        df_equity = df_equity.groupby('date')['pnl'].sum().reset_index()
        
        # 3. Sort chronologically (fixes your descending axis issue)
        df_equity = df_equity.sort_values('date')
        
        # 4. Calculate cumulative sum
        df_equity['cumulative'] = df_equity['pnl'].cumsum()
        
        equity_labels = df_equity['date'].apply(lambda x: x.strftime('%Y-%m-%d')).tolist()
        cumulative_equity = df_equity['cumulative'].tolist()
    else:
        equity_labels = []
        cumulative_equity = []

    # --- 9. RENDER ---
    return render_template(
        'reports/monthly_detail.html',
        time_stamp=int(time.time()),
        equity_labels_json=json.dumps(equity_labels),
        equity_values_json=json.dumps(cumulative_equity),
        daily_labels_json=daily_labels_json,
        daily_values_json=daily_values_json,
        daily_chart_url=daily_chart_url,
        heatmap_url=heatmap_url,
        year=year,
        month=month,
        month_name=month_name,
        journal=trade_data,
        pagination=pagination_result,
        headers=headers,
        all_trades=all_trades,
        chart_metric=chart_metric,
        map_sort=map_sort,           # <--- 4. NEW: Pass this so HTML knows which button is active
        map_limit=map_limit,
        map_page=map_page,
        has_next_map=has_next_map,
        has_prev_map=has_prev_map,
        **stats,
        **filters
    )

@app.route('/reports/yearly', methods=['GET'])
@login_required
def reports_yearly():
    # 1. Get Live Trades
    # Read 'y' / 'n' state from the hidden input
    if 'exclude_dividends' in request.args:
        exclude_dividends = request.args.get('exclude_dividends') == 'y'
        session['exclude_dividends'] = exclude_dividends
    else:
        exclude_dividends = session.get('exclude_dividends', False)

    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')

    # Exclude Dividends strategy when checked ('y')
    if exclude_dividends:
        query = query.filter(Trade.strategy != 'Dividends')

    # filters contains 'start_date' and 'end_date'
    query, filters = apply_global_filters(query)

    # Pass state into template context via filters dict
    filters['exclude_dividends'] = exclude_dividends

    closed_trades = db.session.execute(query).scalars().all()
    
    trade_stats_list = []
    data = []
    
    if closed_trades:
        data = [{
            'Year': t.exit_date.year,
            'net_pnl': t.net_pnl,
            'commission': t.commission or 0,
            'fees': t.fees or 0,
            'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
            'is_win': 1 if t.net_pnl > 0 else 0,
            'is_trade': 1,
            'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
            'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
        } for t in closed_trades if t.exit_date]

    # 2. Process with Pandas
    if data:
        df = pd.DataFrame(data)
        df_stats = df.groupby('Year').agg({
            'net_pnl': ['sum', 'mean'],
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_trade': 'sum',
            'is_win': 'sum',
            'gross_profit': 'sum',
            'gross_loss': 'sum'
        })
        df_stats.columns = ['_'.join(col).strip() for col in df_stats.columns.values]
        df_stats.reset_index(inplace=True)

        for _, row in df_stats.iterrows():
            trade_stats_list.append({
                'Year': int(row['Year']),
                'Return Net PnL': row['net_pnl_sum'],
                'Average Return $': row['net_pnl_mean'],
                'Return Gross PnL': row['gross_pnl_sum'],
                '# of Trades': int(row['is_trade_sum']),
                'Win %': (row['is_win_sum'] / row['is_trade_sum']) * 100 if row['is_trade_sum'] else 0,
                'Profit Factor': row['gross_profit_sum'] / row['gross_loss_sum'] if row['gross_loss_sum'] else 0.0,
                'Commissions & Fees': row['commission_sum'] + row['fees_sum'],
                'Is_Historical': False
            })

    # 3. Merge Manual Yearly Historical Data
    hist_years = db.session.execute(db.select(YearlySummary).filter_by(user_id=current_user.id)).scalars().all()
    for h in hist_years:
        existing = next((item for item in trade_stats_list if item['Year'] == h.year), None)
        if existing:
            existing['Return Net PnL'] += h.net_pnl
            existing['Return Gross PnL'] += h.gross_pnl
            existing['# of Trades'] += h.trade_count
            existing['Commissions & Fees'] += h.fees
            existing['Win %'] = h.win_pct
            existing['Profit Factor'] = h.profit_factor
            existing['Is_Historical'] = True
        else:
            trade_stats_list.append({
                'Year': h.year,
                'Return Net PnL': h.net_pnl,
                'Average Return $': h.avg_return,
                'Return Gross PnL': h.gross_pnl,
                '# of Trades': h.trade_count,
                'Win %': h.win_pct,
                'Profit Factor': h.profit_factor,
                'Commissions & Fees': h.fees,
                'Is_Historical': True
            })

    trade_stats_list.sort(key=lambda x: x['Year'], reverse=True)
    
    # --- 5. CHART GENERATION ---
    time_stamp = str(int(time.time()))
    # Define it HERE so it is always available to the return statement
    chart_url = url_for('static', filename='charts/reports_yearly_pnl_bar_light.png', t=time_stamp)

    if trade_stats_list:
        df_combined = pd.DataFrame(trade_stats_list)
        df_chart = df_combined[['Year', 'Return Net PnL']].copy()
        df_chart.rename(columns={'Year': 'month'}, inplace=True)

        # Call the helper we just created
        create_yearly_pnl_chart(
            df_chart, 
            'Return Net $', 
            filters['start_date'], 
            filters['end_date']
        )
        has_data = True
    else:
        # If no data, we still need a fallback chart image
        _save_no_data_chart(app)
        has_data = False

    # Prepare data for Chart.js
    # Ensure it's sorted by Year ascending for the chart to read left-to-right
    sorted_stats = sorted(trade_stats_list, key=lambda x: x['Year'])
    chart_years = [str(item['Year']) for item in sorted_stats]
    chart_pnl_values = [item['Return Net PnL'] for item in sorted_stats]

    # Cumulative equity curve, shown beside the bar chart. Uses the same trades
    # and filters as the bars, so it always ends at the total of all the bars.
    # - Years with only live trades: one point per trading day.
    # - Years with a manual yearly summary have no daily detail, so the whole
    #   year (manual total plus any live trades in it) is one point on Dec 31.
    #   The chart draws a straight line to it from the previous year's end,
    #   a gradual slope instead of a flat line and a jump at year end.
    # - If the curve starts with a manual year, it begins at $0 on Jan 1.
    hist_year_set = {h.year for h in hist_years}
    daily_pnl = {}
    for t in closed_trades:
        if t.exit_date:
            day = t.exit_date.date() if hasattr(t.exit_date, 'date') else t.exit_date
            if day.year in hist_year_set:
                day = datetime.date(day.year, 12, 31)
            daily_pnl[day] = daily_pnl.get(day, 0.0) + (t.net_pnl or 0)
    for h in hist_years:
        day = datetime.date(h.year, 12, 31)
        daily_pnl[day] = daily_pnl.get(day, 0.0) + (h.net_pnl or 0)

    equity_dates = []
    equity_values = []
    running_balance = 0.0
    if daily_pnl:
        first_day = min(daily_pnl)
        if first_day.year in hist_year_set:
            equity_dates.append(datetime.date(first_day.year, 1, 1).strftime("%Y-%m-%d"))
            equity_values.append(0.0)
    for day in sorted(daily_pnl):
        running_balance += daily_pnl[day]
        equity_dates.append(day.strftime("%Y-%m-%d"))
        equity_values.append(round(running_balance, 2))

    # --- 6. RENDER ---
    return render_template(
        'reports/yearly.html',
        equity_dates_json=json.dumps(equity_dates),
        equity_values_json=json.dumps(equity_values),
        trade_stats_list=trade_stats_list,
        time_stamp=time_stamp,
        chart_years_json=json.dumps(chart_years),
        chart_pnl_values_json=json.dumps(chart_pnl_values),
        has_data=has_data,
        **filters 
    )

@app.route('/historical-yearly/add', methods=['POST'])
@login_required
def add_historical_yearly():
    try:
        year = int(request.form.get('year'))
        entry = YearlySummary.query.filter_by(user_id=current_user.id, year=year).first()
        if not entry:
            entry = YearlySummary(user_id=current_user.id, year=year)
            db.session.add(entry)

        entry.net_pnl = float(request.form.get('net_pnl') or 0)
        entry.fees = float(request.form.get('fees') or 0)
        entry.gross_pnl = float(request.form.get('gross_pnl') or 0)
        entry.avg_return = float(request.form.get('avg_return') or 0)
        entry.profit_factor = float(request.form.get('profit_factor') or 1.0)
        entry.win_pct = float(request.form.get('win_pct') or 0)
        entry.trade_count = int(request.form.get('trade_count') or 0)
        
        db.session.commit()
        flash(f"Yearly data for {year} saved!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error: {str(e)}", "danger")
    
    return redirect(request.form.get('next_url') or url_for('reports_yearly'))

@app.route('/historical-yearly/delete/<int:year>', methods=['POST'])
@login_required
def delete_historical_yearly(year):
    entry = YearlySummary.query.filter_by(
        user_id=current_user.id, 
        year=year
    ).first()

    if entry:
        db.session.delete(entry)
        db.session.commit()
        flash(f'Manual yearly data for {year} deleted.', 'info')
    
    # Respects the filter persistence
    return redirect(request.form.get('next_url') or url_for('reports_yearly'))

@app.route('/reports/annual-recap', methods=['GET', 'POST'])
@login_required
def reports_annual_recap():
    # 1. ESTABLISH THE SELECTED YEAR
    local_tz = pytz.timezone('US/Eastern')
    today_local = datetime.datetime.now(local_tz).date()
    
    selected_year = request.args.get('year', default=today_local.year, type=int)

    # Set boundaries for the entire year
    start_date_obj = datetime.date(selected_year, 1, 1)
    next_year_start = datetime.date(selected_year + 1, 1, 1)
    end_date_obj = datetime.date(selected_year, 12, 31)
        
    start_date_str = start_date_obj.strftime('%Y-%m-%d')
    end_date_str = end_date_obj.strftime('%Y-%m-%d')

    # 2. STRICTLY FILTER TRADES BY THIS YEAR ONLY
    query = db.select(Trade).filter(
        Trade.user_id == current_user.id,
        Trade.status != 'Merged',
        Trade.exit_date >= start_date_obj,
        Trade.exit_date < next_year_start
    )
    
    # Apply account-level isolation filters if tracked via session
    # The session holds account NAMES (one, or several comma-separated); map them to ids
    active_account_ids = get_active_account_ids(current_user.id)
    if active_account_ids:
        query = query.filter(Trade.account_id.in_(active_account_ids))

    # Trading results only: dividends are never part of the recap
    query = exclude_recap_dividends(query)

    # Symbol / Strategy choices from the filter bar at the top of the page
    underlying_f, strategy_f = get_recap_filters()
    query = apply_recap_filters(query, underlying_f, strategy_f)
        
    all_trades = db.session.execute(query.order_by(Trade.entry_date)).scalars().all()
    closed_trades = [t for t in all_trades if t.net_pnl is not None]

    # 3. COMPUTE STATS & GENERATE THE ANNUAL LINE/BAR CHARTS
    stats = get_detailed_performance_stats(
        closed_trades, 
        chart_metric='Return Net $',
        start_date_str=start_date_str, 
        end_date_str=end_date_str       
    )

    # 4. COMPUTE MONTHLY BREAKDOWN STATS FOR THE 12-CELL ANNUAL CALENDAR
    monthly_breakdown = {}
    for m in range(1, 13):
        m_name = calendar.month_name[m]
        monthly_breakdown[m] = {
            'name': m_name,
            'pnl': 0.0,
            'count': 0
        }

    for t in closed_trades:
        if t.exit_date:
            m_num = t.exit_date.month
            if m_num in monthly_breakdown:
                monthly_breakdown[m_num]['pnl'] += t.net_pnl
                monthly_breakdown[m_num]['count'] += 1

    # =========================================================================
    # 4b. COMPUTE STRATEGY & SYMBOL BREAKDOWNS FOR ANNUAL TOP/BOTTOM TABLES
    # =========================================================================
    top_strategies, top_symbols, bottom_symbols = get_recap_breakdown(closed_trades)

    # 4c. GREEN DAYS / BEST MONTH CARDS
    day_stats = get_recap_day_stats(closed_trades)
    traded_months = [m for m in monthly_breakdown.values() if m['count'] > 0]
    best_month = max(traded_months, key=lambda m: m['pnl']) if traded_months else None

    # Available years for the dropdown filter navigation
    available_years = [today_local.year, today_local.year - 1, today_local.year - 2]

    # Map stats date key to what annual_recap.html expects
    stats['chart_labels_json'] = stats.get('chart_dates_json', '[]')

    return render_template(
        'reports/annual_recap.html',
        time_stamp=int(time.time()),
        start_date_obj=start_date_obj,
        end_date_obj=end_date_obj,
        monthly_breakdown=monthly_breakdown,
        selected_year=selected_year,
        available_years=available_years,
        top_strategies=top_strategies,
        top_symbols=top_symbols,
        bottom_symbols=bottom_symbols,
        all_trades=all_trades,
        best_month=best_month,
        **day_stats,
        **get_recap_filter_context(underlying_f, strategy_f),
        **stats  # stats dictionary unpacks everything else (including has_data, total_net_pnl, etc.)
    )

@app.route('/reports/strategy', methods=['GET'])
@login_required
def reports_strategy():
    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')
    query, filters = apply_global_filters(query)

    # --- 2. DROPDOWN LISTS ---
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    unique_strategies = db.session.execute(
        db.select(Trade.strategy).distinct().filter(Trade.strategy != None, Trade.strategy != '')
    ).scalars().all()
    unique_strategies.sort()
    
    strategy_options = ['All Strategies'] + unique_strategies

    # --- 3. EXECUTE QUERY ---
    all_trades = db.session.execute(query).scalars().all()
    closed_trades = [t for t in all_trades if t.status == 'Closed' and t.net_pnl is not None]

    trade_stats_list = []
    chart_filename = 'reports_strategy_pnl_bar.png'
    time_stamp = str(int(time.time()))
    chart_url = url_for('static', filename=f'charts/{chart_filename}', t=time_stamp)
    chart_dir = os.path.join(app.root_path, 'static', 'charts')
    pnl_metric = 'Return Net $'

    # --- 4. DATA PROCESSING ---
    if closed_trades:
        data = [{
            'strategy': t.strategy if t.strategy else 'TBD',
            'net_pnl': t.net_pnl, 
            'commission': t.commission or 0,
            'fees': t.fees or 0,
            'gross_pnl': t.net_pnl + (t.commission or 0) + (t.fees or 0),
            'is_win': 1 if t.net_pnl > 0 else 0, 
            'is_trade': 1, 
            'gross_profit': t.net_pnl if t.net_pnl > 0 else 0,
            'gross_loss': abs(t.net_pnl) if t.net_pnl < 0 else 0
        } for t in closed_trades]

        df = pd.DataFrame(data)

        aggregations = {
            'net_pnl': ['sum', 'mean'], 
            'gross_pnl': 'sum',
            'commission': 'sum',
            'fees': 'sum',
            'is_trade': 'sum', 
            'is_win': 'sum', 
            'gross_profit': 'sum', 
            'gross_loss': 'sum',   
        }

        df_stats = df.groupby('strategy').agg(aggregations)
        df_stats.columns = ['_'.join(col).strip() for col in df_stats.columns.values]
        df_stats.reset_index(inplace=True)

        df_stats.rename(columns={
            'strategy': 'Strategy', 
            'net_pnl_sum': 'Return Net PnL',
            'net_pnl_mean': 'Average Return $',
            'gross_pnl_sum': 'Return Gross PnL',
            'is_trade_sum': '# of Trades',
            'is_win_sum': '# of Wins',
        }, inplace=True)

        df_stats['Commissions & Fees'] = df_stats['commission_sum'] + df_stats['fees_sum']
        df_stats['Win %'] = (df_stats['# of Wins'] / df_stats['# of Trades']) * 100
        df_stats['Profit Factor'] = df_stats.apply(
            lambda row: row['gross_profit_sum'] / row['gross_loss_sum'] if row['gross_loss_sum'] else 0.0, 
            axis=1
        )
        
        # Sort by Net PnL descending for the charts
        df_stats.sort_values(by='Return Net PnL', ascending=False, inplace=True)
        trade_stats_list = df_stats.to_dict('records')

        # --- 5. CHART DATA PREPARATION (Chart.js Ready) ---
        top_n = 5
        top_df = df_stats.head(top_n)
        rest_df = df_stats.iloc[top_n:]

        def get_chart_json(df):
            return json.dumps({
                'labels': df['Strategy'].tolist(),
                'values': df['Return Net PnL'].tolist()
            })
    else:
        top_df = rest_df = None
        trade_stats_list = []

    # --- 6. RENDER ---
    return render_template(
        'reports/strategy.html',
        trade_stats_list=trade_stats_list, 
        has_data=len(trade_stats_list) > 0,
        top_data=get_chart_json(top_df) if top_df is not None else None,
        rest_data=get_chart_json(rest_df) if rest_df is not None else None,
        strategy_options=strategy_options,
        **filters 
    )

@app.route('/reports/strategy/<path:strategy_name>', methods=['GET'], endpoint='strategy_detail')
@login_required
def strategy_detail(strategy_name):
    # --- 1. PARAMETERS ---
    chart_metric = request.args.get('metric', 'Return Gross $')
    page = request.args.get('page', 1, type=int)
    per_page = 100

    # --- 2 & 3. COMBINED HIERARCHY & STRATEGY FILTER ---
    if strategy_name and strategy_name.upper() != 'ALL':
        # 1. Get the IDs of valid Closed Parents for this strategy
        parent_ids_query = db.select(Trade.id).filter(
            Trade.strategy == strategy_name,
            Trade.status == 'Closed',
            Trade.user_id == current_user.id
        )

        # 2. Filter for ONLY this strategy's Parents OR their specific Children
        query = db.select(Trade).filter(
            Trade.user_id == current_user.id,
            db.or_(
                # The Parents
                db.and_(
                    Trade.strategy == strategy_name,
                    Trade.status == 'Closed'
                ),
                # ONLY the children belonging to those Parents
                db.and_(
                    Trade.merged_children_ids.like('PARENT:%'),
                    db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer).in_(parent_ids_query)
                )
            )
        )
    else:
        # Fallback for 'ALL' - Show everything visible
        query = db.select(Trade).filter(
            Trade.user_id == current_user.id,
            db.or_(
                Trade.status != 'Merged',
                Trade.merged_children_ids.like('PARENT:%')
            )
        )

    # --- 4. Apply Global Filters (Date, Account, etc.) ---
    query, filters = apply_global_filters(query)

    # --- 3. HIERARCHY SORTING ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    query = query.order_by(
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        db.case((Trade.merged_children_ids.like('PARENT:%'), 1), else_=0),
        Trade.id.asc()
    )

    # --- 4. PAGINATION & DATA FETCHING ---
    pagination_result = db.paginate(
        select=query, 
        page=page, 
        per_page=per_page, 
        error_out=False
    )
    
    all_trades = db.session.execute(query).scalars().all()

    # --- 5. DATA TRANSFORMATION ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        display_action = 'MERGED' if is_parent_summary else (t.action or "")

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': display_action,
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                                                                                                                        
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': raw_ids 
        })

    # --- 6. PERFORMANCE STATS & CHART DATA ---
    stats = get_detailed_performance_stats(all_trades, chart_metric=chart_metric)
    period = request.args.get('period', 'daily') 
    closed_strategy_trades = [t for t in all_trades if t.net_pnl is not None and t.exit_date is not None]
    
    if closed_strategy_trades:
        df_chart = pd.DataFrame([{
            'exit_date': pd.to_datetime(t.exit_date), 
            'net_pnl': t.net_pnl 
        } for t in closed_strategy_trades])
        
        # Determine Grouping
        if period == 'weekly':
            # Use resample to ensure we get all weeks even if no trades occurred in some
            df_daily = df_chart.set_index('exit_date').resample('W')['net_pnl'].sum().fillna(0).reset_index()
            df_daily.columns = ['exit_date', 'net_pnl']
            chart_title = 'Weekly Net PnL Chart'
        else:
            # Group by Day
            df_daily = df_chart.groupby(df_chart['exit_date'].dt.normalize())['net_pnl'].sum().reset_index()
            df_daily.columns = ['exit_date', 'net_pnl']
            chart_title = 'Daily Net PnL Chart'
            
        # Sort and Format
        df_daily.sort_values('exit_date', inplace=True)
        df_daily['date_str'] = df_daily['exit_date'].dt.strftime('%Y-%m-%d')
        
        # --- ENSURE DATA EXISTS BEFORE DUMPING ---
        if not df_daily.empty:
            stats['daily_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['daily_values_json'] = json.dumps(df_daily['net_pnl'].tolist())
            
            df_daily['Cumulative PnL'] = df_daily['net_pnl'].cumsum()
            stats['equity_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['equity_values_json'] = json.dumps(df_daily['Cumulative PnL'].tolist())
            
            stats['has_data'] = True
            stats['daily_chart_url'] = True
            stats['chart_title'] = chart_title
        else:
            stats['has_data'] = False
    else:
        stats['has_data'] = False

    # --- 7. SIDEBAR DROPDOWNS ---
    unique_strategies = db.session.execute(db.select(Trade.strategy).distinct().filter(Trade.strategy != None, Trade.strategy != '').order_by(Trade.strategy)).scalars().all()

    # --- 5. HEADERS --- (NEW CENTRALIZED CALL)
    headers = get_table_headers(trade_data)

    # --- 8. RENDER ---
    return render_template(
        'reports/strategy_detail.html',
        strategy_name=strategy_name,
        journal=trade_data,           # Table Data
        pagination=pagination_result, # Pagination
        headers=headers,              # Table Headers
        all_trades=all_trades,
        chart_metric=chart_metric,
        **stats,
        **filters
    )

@app.route('/manage_strategies', methods=['GET', 'POST'])
@login_required
def manage_strategies():
    if request.method == 'POST':
        old_name = request.form.get('old_name')
        new_name = request.form.get('new_name', '').strip()

        if old_name and new_name:
            # Update all trades matching the old strategy name for this user
            trades_updated = Trade.query.filter_by(
                user_id=current_user.id, 
                strategy=old_name
            ).update({Trade.strategy: new_name}, synchronize_session=False)
            
            db.session.commit()
            flash(f"Updated {trades_updated} trades from '{old_name}' to '{new_name}'.", "success")
            return redirect(url_for('manage_strategies'))

    # Get unique strategy names from your Trade model
    unique_strategies = db.session.query(Trade.strategy).filter(
        Trade.user_id == current_user.id,
        Trade.strategy.isnot(None),
        Trade.strategy != ''
    ).distinct().order_by(Trade.strategy).all()
    
    # Extract strings from the query results
    strategies = [s[0] for s in unique_strategies]

    return render_template('manage_strategies.html', strategies=strategies)

@app.route('/reports/tag', methods=['GET'])
@login_required
def reports_tag():
    # --- 1. INITIALIZE & APPLY GLOBAL FILTERS ---
    query = db.select(Trade).filter(Trade.status != 'Merged')
    query, filters = apply_global_filters(query)

    # --- 2. DROPDOWN LISTS ---
    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    unique_strategies = db.session.execute(
        db.select(Trade.strategy)
        .distinct()
        .filter(Trade.strategy != None, Trade.strategy != '')
    ).scalars().all()
    unique_strategies.sort()
    strategy_options = ['All Strategies'] + unique_strategies

    # Get all possible individual tags for the Tag Filter dropdown
    all_tags_raw = db.session.execute(
        db.select(Trade.tags).filter(Trade.tags != None, Trade.tags != '')
    ).scalars().all()
    
    tag_options_set = set()
    for t_tags in all_tags_raw:
        # Split strictly by comma to preserve multi-word tags
        parts = [tag.strip().upper() for tag in t_tags.split(',') if tag.strip()]
        tag_options_set.update(parts)
    tag_options = sorted(list(tag_options_set))

    # --- 3. EXECUTE QUERY ---
    all_trades = db.session.execute(query).scalars().all()
    closed_trades = [t for t in all_trades if t.status == 'Closed' and t.net_pnl is not None]

    trade_stats_list = []

    # --- 4. DATA PROCESSING ---
    if closed_trades:
        raw_data = []
        for t in closed_trades:
            if t.tags:
                tags_list = [tag.strip().upper() for tag in t.tags.split(',') if tag.strip()]
                for tag in set(tags_list):
                    net_pnl = t.net_pnl or 0.0
                    comm_fees = (t.commission or 0.0) + (t.fees or 0.0)
                    
                    raw_data.append({
                        'Tag': tag,
                        'net_pnl': net_pnl,
                        'fees': comm_fees,
                        'gross_pnl': net_pnl + comm_fees,
                        'is_win': 1 if net_pnl > 0 else 0,
                        'is_trade': 1,
                        'gross_profit': net_pnl if net_pnl > 0 else 0.0,
                        'gross_loss': abs(net_pnl) if net_pnl < 0 else 0.0
                    })
        
        if raw_data:
            df = pd.DataFrame(raw_data)
            aggregations = {
                'net_pnl': ['sum', 'mean'],
                'gross_pnl': 'sum',
                'fees': 'sum',
                'is_trade': 'sum',
                'is_win': 'sum',
                'gross_profit': 'sum',
                'gross_loss': 'sum'
            }
            
            df_stats = df.groupby('Tag').agg(aggregations)
            df_stats.columns = ['_'.join(col).strip() for col in df_stats.columns.values]
            df_stats.reset_index(inplace=True)

            df_stats.rename(columns={
                'net_pnl_sum': 'Return Net PnL',
                'net_pnl_mean': 'Average Return $',
                'gross_pnl_sum': 'Return Gross PnL',
                'fees_sum': 'Commissions & Fees',
                'is_trade_sum': '# of Trades',
                'is_win_sum': '# of Wins'
            }, inplace=True)

            df_stats['Win %'] = (df_stats['# of Wins'] / df_stats['# of Trades']) * 100.0
            df_stats['Profit Factor'] = df_stats.apply(
                lambda row: row['gross_profit_sum'] / row['gross_loss_sum'] if row['gross_loss_sum'] > 0 else 0.0,
                axis=1
            )

            # Sort by Net PnL descending
            df_stats.sort_values(by='Return Net PnL', ascending=False, inplace=True)
            trade_stats_list = df_stats.to_dict('records')

    # --- 5. RENDER ---
    return render_template(
        'reports/tag.html',
        trade_stats_list=trade_stats_list,
        has_data=len(trade_stats_list) > 0,
        strategy_options=strategy_options,
        tag_options=tag_options,
        **filters
    )

@app.route('/reports/tag/<string:tag_name>', methods=['GET'], endpoint='tag_detail')
@login_required
def tag_detail(tag_name):
    # --- 1. PARAMETERS ---
    chart_metric = request.args.get('metric', 'Return Gross $')
    page = request.args.get('page', 1, type=int)
    per_page = 100

    search_tag = f"%{tag_name}%"

    # --- 2 & 3. COMBINED HIERARCHY & TAG FILTER ---
    if tag_name and tag_name.upper() != 'ALL':
        # 1. Get the IDs of valid Closed Parents for this tag
        parent_ids_query = db.select(Trade.id).filter(
            Trade.tags.ilike(search_tag),
            Trade.status == 'Closed',
            Trade.user_id == current_user.id
        )

        # 2. Filter for ONLY this tag's Parents OR their specific Children
        query = db.select(Trade).filter(
            Trade.user_id == current_user.id,
            db.or_(
                # The Parents
                db.and_(
                    Trade.tags.ilike(search_tag),
                    Trade.status == 'Closed'
                ),
                # ONLY the children belonging to those Parents
                db.and_(
                    Trade.merged_children_ids.like('PARENT:%'),
                    db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer).in_(parent_ids_query)
                )
            )
        )
    else:
        # Fallback for 'ALL' - Show everything visible
        query = db.select(Trade).filter(
            Trade.user_id == current_user.id,
            db.or_(
                Trade.status != 'Merged',
                Trade.merged_children_ids.like('PARENT:%')
            )
        )

    # --- 4. APPLY GLOBAL FILTERS (Date, Account, etc.) ---
    query, filters = apply_global_filters(query)

    # --- 5. HIERARCHY SORTING ---
    sort_date = db.func.coalesce(Trade.exit_date, Trade.entry_date)
    family_id = db.case(
        (Trade.merged_children_ids.like('PARENT:%'), 
         db.func.cast(db.func.substr(Trade.merged_children_ids, 8), db.Integer)),
        else_=Trade.id
    )

    query = query.order_by(
        db.func.max(sort_date).over(partition_by=family_id).desc(),  # keep a spread's legs together
        family_id.desc(), 
        db.case((Trade.merged_children_ids.like('PARENT:%'), 1), else_=0),
        Trade.id.asc()
    )

    # --- 6. PAGINATION & DATA FETCHING ---
    pagination_result = db.paginate(
        select=query, 
        page=page, 
        per_page=per_page, 
        error_out=False
    )
    
    all_trades = db.session.execute(query).scalars().all()

    # --- 7. DATA TRANSFORMATION ---
    trade_data = []
    BE_THRESHOLD = 0.01

    for t in pagination_result.items:
        raw_ids = str(t.merged_children_ids) if t.merged_children_ids else ""
        is_child = 'PARENT:' in raw_ids
        is_parent_summary = (raw_ids != "" and 'PARENT:' not in raw_ids)

        pnl = t.net_pnl or 0
        if is_child: 
            status_text = 'Child'
        elif t.status == 'Open': 
            status_text = 'Open'
        else:
            status_text = 'Win' if pnl > BE_THRESHOLD else ('Loss' if pnl < -BE_THRESHOLD else 'BE')

        display_action = 'MERGED' if is_parent_summary else (t.action or "")

        trade_data.append({
            'id': t.id,
            'Account': t.account_rel.name if t.account_rel else "N/A",
            'Underlying': t.underlying,
            'Action': display_action,
            'Quantity': t.quantity if is_parent_summary else (t.num_transactions if t.num_transactions is not None else t.quantity),
            'Strike': t.strike, 
            'Option_Type': t.option_type, 
            'Expiration Date': t.expiration_date,                   
            'Price': f"${t.price:,.2f}" if t.price is not None else "$0.00",
            'Entry Date': t.entry_date.strftime('%Y-%m-%d') if t.entry_date else None, 
            'Exit Date': t.exit_date.strftime('%Y-%m-%d') if t.exit_date else None,                                                                                                                                                                                                                                                                                                                                          
            'Net PnL': f"${t.net_pnl:,.2f}" if t.net_pnl is not None else None,
            'Status': 'CHILD' if is_child else status_text,
            'Strategy': t.strategy or "N/A",
            'is_merged_parent': is_parent_summary,
            'merged_children_ids': raw_ids 
        })

    # --- 8. PERFORMANCE STATS & CHART DATA ---
    stats = get_detailed_performance_stats(all_trades, chart_metric=chart_metric)
    period = request.args.get('period', 'daily') 
    closed_tag_trades = [t for t in all_trades if t.net_pnl is not None and t.exit_date is not None]
    
    if closed_tag_trades:
        df_chart = pd.DataFrame([{
            'exit_date': pd.to_datetime(t.exit_date), 
            'net_pnl': t.net_pnl 
        } for t in closed_tag_trades])
        
        # Determine Grouping
        if period == 'weekly':
            df_daily = df_chart.set_index('exit_date').resample('W')['net_pnl'].sum().fillna(0).reset_index()
            df_daily.columns = ['exit_date', 'net_pnl']
            chart_title = 'Weekly Net PnL Chart'
        else:
            df_daily = df_chart.groupby(df_chart['exit_date'].dt.normalize())['net_pnl'].sum().reset_index()
            df_daily.columns = ['exit_date', 'net_pnl']
            chart_title = 'Daily Net PnL Chart'
            
        # Sort and Format
        df_daily.sort_values('exit_date', inplace=True)
        df_daily['date_str'] = df_daily['exit_date'].dt.strftime('%Y-%m-%d')
        
        # Ensure Data Exists Before Dumping JSON
        if not df_daily.empty:
            stats['daily_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['daily_values_json'] = json.dumps(df_daily['net_pnl'].tolist())
            
            df_daily['Cumulative PnL'] = df_daily['net_pnl'].cumsum()
            stats['equity_labels_json'] = json.dumps(df_daily['date_str'].tolist())
            stats['equity_values_json'] = json.dumps(df_daily['Cumulative PnL'].tolist())
            
            stats['has_data'] = True
            stats['daily_chart_url'] = True
            stats['chart_title'] = chart_title
        else:
            stats['has_data'] = False
    else:
        stats['has_data'] = False

    # --- 9. HEADERS ---
    headers = get_table_headers(trade_data)

    # --- 10. RENDER ---
    return render_template(
        'reports/tag_detail.html',
        tag_name=tag_name,
        journal=trade_data,           # Table Data
        pagination=pagination_result, # Pagination
        headers=headers,              # Table Headers
        all_trades=all_trades,
        chart_metric=chart_metric,
        **stats,
        **filters
    )

@app.route('/trade/<int:trade_id>/delete_tag/<tag_to_delete>')
@login_required
def delete_trade_tag(trade_id, tag_to_delete):
    trade = db.session.get(Trade, trade_id)
    if trade and trade.tags:
        # 1. Convert the string to a list
        tag_list = [t.strip() for t in trade.tags.split(',') if t.strip()]
        
        # 2. Remove the specific tag
        if tag_to_delete in tag_list:
            tag_list.remove(tag_to_delete)
        
        # 3. Rejoin and save
        trade.tags = ",".join(tag_list)
        db.session.commit()
        flash(f"Tag '{tag_to_delete}' removed.", "info")
        
    return redirect(url_for('trade_detail', trade_id=trade_id))

def latest_share_prices(symbols):
    """Latest share price per symbol from Yahoo. Symbols without a price are left out."""
    if not symbols:
        return {}
    try:
        closes = yf.download(symbols, period="5d", interval="1d", progress=False)['Close']
    except Exception:
        return {}

    if isinstance(closes, pd.Series):
        closes = closes.to_frame(symbols[0])

    prices = {}
    for sym in symbols:
        if sym in closes:
            # The newest row can be blank for some symbols, so use the last one with a price
            known = closes[sym].dropna()
            if not known.empty:
                prices[sym] = float(known.iloc[-1])
    return prices

@app.route('/dividend-yield-tracker', methods=['GET'])
@login_required
def dividend_yield_tracker():
    income_trades = Trade.query.filter_by(
        strategy='Income', 
        status='Open',
        user_id=current_user.id
    ).all()

    saved_entries = {dt.symbol: dt for dt in DividendTracker.query.all()}
    tracker_data = []
    
    symbols = sorted(list(set(t.underlying for t in income_trades)))

    prices = latest_share_prices([sym for sym in symbols if sym != 'CASH'])

    for sym in symbols:
        trades_for_sym = [t for t in income_trades if t.underlying == sym]

        if sym == 'CASH':
            curr_price = 1.0
        else:
            curr_price = prices.get(sym, 0.0)
        
        all_legs = []
        for parent in trades_for_sym:
            if parent.merged_children_ids:
                try:
                    child_ids = [int(id.strip()) for id in parent.merged_children_ids.split(',') if id.strip()]
                    children = db.session.execute(
                        db.select(Trade).filter(Trade.id.in_(child_ids))
                    ).scalars().all()
                    all_legs.extend(children)
                except (ValueError, AttributeError):
                    all_legs.append(parent)
            else:
                all_legs.append(parent)

        vol_a = sum(abs(float(t.quantity or 0)) for t in all_legs if "BOT" in (t.action or "").upper())
        vol_b = sum(abs(float(t.quantity or 0)) for t in all_legs if "SLD" in (t.action or "").upper())
        net_position = vol_a - vol_b

        if net_position == 0:
            continue

        opening_side = "BOT" if net_position > 0 else "SLD"
        opening_legs = [t for t in all_legs if opening_side in (t.action or "").upper()]
        calc_total_cost = sum(abs(float(t.quantity or 0)) * float(t.price or 0) for t in opening_legs)
        
        entry = saved_entries.get(sym)
        div_amt = (entry.manual_dividend_amt or 0.0) if entry else 0.0
        freq = entry.frequency if entry else 'Monthly'
        first_mo = entry.first_payment_month if entry else 1
        
        # --- FETCH SAVED STATUS ---
        status = entry.status if entry and entry.status else 'OK'
        
        last_updated = entry.last_updated.strftime("%Y-%m-%d") if entry and entry.last_updated else "N/A"

        # Annual Div ($) is already a full year's dividend, so Freq isn't part of this
        fwd_yield = (div_amt / curr_price) * 100 if curr_price > 0 else None

        yoc = ((net_position * div_amt) / calc_total_cost * 100) if calc_total_cost > 0 else 0

        # --- FETCH YIELD DIRECTION ---
        yield_direction = entry.yield_direction if entry and entry.yield_direction else 'same'
        last_updated_val = entry.last_updated if entry and entry.last_updated else None

        tracker_data.append({
            'symbol': sym,
            'quantity': net_position,
            'total_cost': calc_total_cost,   
            'price': curr_price,
            'fwd_yield': fwd_yield,
            'div_amt': div_amt,
            'frequency': freq,
            'first_payment_month': first_mo,
            'status': status,       # <--- Pass status to template
            'yield_direction': yield_direction,
            'yoc': yoc,
            'last_updated': last_updated_val
        })

    return render_template('dividend_yield_tracker.html', tracker_data=tracker_data)


@app.route('/save-yield', methods=['POST'])
@login_required
def save_yield():
    symbol = request.form.get('symbol')
    m_div = float(request.form.get('manual_dividend_amt', 0.0))
    freq = request.form.get('frequency', 'Monthly')
    first_mo = int(request.form.get('first_payment_month', 1))
    
    status = 'Hold' if request.form.get('status') == 'Hold' else 'OK'

    entry = DividendTracker.query.filter_by(symbol=symbol).first()
    now_utc = dt.now(timezone.utc)
    
    old_div = 0.0
    direction = 'same'

    if entry:
        old_div = entry.manual_dividend_amt if entry.manual_dividend_amt is not None else 0.0
        
        if m_div > old_div:
            direction = 'up'
        elif m_div < old_div:
            direction = 'down'
        else:
            direction = 'same'

        entry.yield_direction = direction
        entry.manual_dividend_amt = m_div
        entry.frequency = freq
        entry.first_payment_month = first_mo
        entry.status = status     
        entry.last_updated = now_utc  
    else:
        direction = 'up'
        new_entry = DividendTracker(
            symbol=symbol, 
            manual_dividend_amt=m_div,
            frequency=freq,
            first_payment_month=first_mo,
            status=status,
            yield_direction=direction,
            last_updated=now_utc
        )
        db.session.add(new_entry)
        
    db.session.commit()
    
    flash(f"Updated {symbol}", "success")
    return redirect(url_for('dividend_yield_tracker'))

@app.route('/reports/dividend', methods=['GET'])
@login_required
def reports_dividend():
    include_cash = request.args.get('include_cash', 'n') == 'y'
    
    # --- 1. & 2. Query & Filter logic ---
    query = db.select(Trade).filter(Trade.option_type == 'DIV')
    query, filters = apply_global_filters(query)
    all_div_trades = db.session.execute(query).scalars().all()

    # The year-by-year table and the comparison chart always cover every year, so
    # last year doesn't vanish each January when "This Year" (the default) moves on.
    # The other filters (account, symbol, ...) still apply to them.
    every_year_query, _ = apply_global_filters(
        db.select(Trade).filter(Trade.option_type == 'DIV'), ignore_dates=True)
    every_year_div_trades = db.session.execute(every_year_query).scalars().all()

    open_income_query = db.select(Trade).filter(
        Trade.status == 'Open',
        Trade.strategy == 'Income',
        Trade.user_id == current_user.id
    )
    if filters.get('account_id'):
        open_income_query = open_income_query.filter(Trade.account_id == filters['account_id'])
    
    open_trades = db.session.execute(open_income_query).scalars().all()

    # --- 🟢 FETCH MANUAL DATA ---
    manual_data = {dt.symbol: {
        'yield': dt.manual_yield, 
        'div_amt': dt.manual_dividend_amt,
        'frequency': dt.frequency,
        'first_payment_month': dt.first_payment_month,
        'status': dt.status
    } for dt in DividendTracker.query.all()}

    timestamp = time.time()

    # --- 3b. UNIFIED: INCOME ALLOCATION (Build Full Source of Truth) ---
    income_positions = {}
    if open_trades:
        for t in open_trades:
            sym = t.underlying
            val = abs((t.quantity or 0) * (t.price or 0))
            if val == 0: val = abs(t.amount or 0)
            
            if sym not in income_positions:
                m_info = manual_data.get(sym, {'yield': 0.0, 'div_amt': 0.0, 'frequency': 'Monthly', 'first_payment_month': 1})
                income_positions[sym] = {
                    'symbol': sym, 'shares': 0, 'total_cost': 0,
                    'div_amt': m_info['div_amt'], 'yoc': 0, 'annual_income': 0,
                    'status': m_info.get('status', 'OK')
                }
            income_positions[sym]['shares'] += (t.quantity or 0)
            income_positions[sym]['total_cost'] += val
            income_positions[sym]['frequency'] = m_info.get('frequency') or 'Monthly'

    # --- 3c. FILTERED VIEW (For Top Sections Only) ---
    # Define the specific symbols to toggle
    exclude_symbols = {'FDRXX', 'SPAXX', 'SGOV'}

    display_positions = income_positions.copy()

    if not include_cash: # You may want to rename this variable to 'include_money_markets' or similar
        display_positions = {
            symbol: data 
            for symbol, data in display_positions.items() 
            if symbol not in exclude_symbols
        }

    # 1. Prepare data list and SORT
    pie_data = sorted(
        [{'symbol': sym, 'value': data['total_cost']} for sym, data in display_positions.items() if data['total_cost'] > 0],
        key=lambda x: x['value'], 
        reverse=True
    )

    # 1. Finalize YOC/Income (Keep your original logic exactly as is)
    portfolio_total = 0
    for sym, data in display_positions.items():
        data['annual_income'] = data['shares'] * data['div_amt']
        if data['total_cost'] > 0:
            data['yoc'] = (data['annual_income'] / data['total_cost']) * 100
            portfolio_total += data['total_cost']
        else:
            data['yoc'] = 0.0 # Ensure key exists even if cost is 0

    # 2. Sort the full objects by total_cost (descending)
    # This keeps all the YOC/Income data intact for the table!
    income_table_list = sorted(
        list(display_positions.values()), 
        key=lambda x: x['total_cost'], 
        reverse=True
    )

    # 3. Create arrays for the chart generation using the already-sorted list
    ordered_labels = [item['symbol'] for item in income_table_list if item['total_cost'] > 0]
    ordered_values = [item['total_cost'] for item in income_table_list if item['total_cost'] > 0]

    # # 4. Generate the charts
    # title_with_total = f'Income Portfolio Allocation (${portfolio_total:,.0f})'
    # draw_pie_chart(app, ordered_values, ordered_labels, title_with_total, filename='div_pie_light.png', is_dark=False)
    # draw_pie_chart(app, ordered_values, ordered_labels, title_with_total, filename='div_pie_dark.png', is_dark=True)

    # 4. Generate the charts
    # Build a dictionary of symbol statuses (e.g. {'MOS': 'Hold', 'O': 'OK', ...})
    symbol_statuses = {dt.symbol: dt.status for dt in DividendTracker.query.all()}
    title = 'Income Portfolio Allocation'
    draw_pie_chart(app, ordered_values, ordered_labels, title, filename='div_pie_light.png', is_dark=False)
    draw_pie_chart(app, ordered_values, ordered_labels, title, filename='div_pie_dark.png', is_dark=True)

    # --- 5. AGGREGATE SUMMARY TABLE & TREND CHART (Uses ALL data) ---
    months = ["January", "February", "March", "April", "May", "June", 
              "July", "August", "September", "October", "November", "December"]
    grid = {m: {"Month_Num": i + 1} for i, m in enumerate(months)}

    # 1. Build the base grid from actual database trades (every year, not just the date filter)
    if every_year_div_trades:
        for t in every_year_div_trades:
            income = t.net_pnl or t.amount or t.price or 0
            trade_date = t.exit_date or t.entry_date
            if trade_date and trade_date.strftime('%B') in grid:
                grid[trade_date.strftime('%B')][trade_date.year] = grid[trade_date.strftime('%B')].get(trade_date.year, 0) + income

    # 2. Optional past totals from before you started importing trades.
    #    Put a file named dividend_history.json in your data folder, e.g.
    #    {"2024": {"January": 100.00, "February": 95.50}, "2025": {...}}
    #    Months listed there replace whatever the imported trades show.
    history_cells = set()
    for year, monthly_values in load_dividend_history().items():
        for month, amount in monthly_values.items():
            if month in grid:
                grid[month][year] = amount
                history_cells.add(f"{year}-{month}")

    # Show every year that has data, plus the current year.
    data_years = {y for m in months for y in grid[m] if isinstance(y, int)}
    data_years.add(datetime.datetime.now().year)
    display_years = sorted(data_years)

    chart_data = {m: 0 for m in months}
    for t in all_div_trades:
        trade_date = t.exit_date or t.entry_date
        if trade_date and trade_date.strftime('%B') in chart_data:
            chart_data[trade_date.strftime('%B')] += (t.net_pnl or t.amount or t.price or 0)
    chart_labels, chart_values = months, [chart_data[m] for m in months]

    # --- PROJECTIONS (Uses Full income_positions - Static) ---
    current_month_idx = datetime.datetime.now().month - 1 
    projected_values = [0.0] * 12
    for sym, pos in income_positions.items():
        m_info = manual_data.get(sym, {})
        freq = m_info.get('frequency', 'Monthly')
        start_mo = m_info.get('first_payment_month', 1)
        div_per_share = m_info.get('div_amt', 0)
        shares = pos['shares']
        
        payout_per_check = (div_per_share / 12) if freq == 'Monthly' else (div_per_share / 4 if freq == 'Quarterly' else (div_per_share / 52 if freq == 'Weekly' else 0))
        for month_idx in range(12): 
            month_num = month_idx + 1
            if freq == 'Monthly': payout = payout_per_check * shares
            elif freq == 'Quarterly' and (month_num - start_mo) % 3 == 0: payout = payout_per_check * shares
            elif freq == 'Weekly': payout = (payout_per_check * 4.333) * shares
            else: payout = 0
            projected_values[month_idx] += payout

    for i in range(12):
        if i < current_month_idx: projected_values[i] = 0
        elif i == current_month_idx: projected_values[i] = max(0, projected_values[i] - chart_values[i])

    # Projections are for the rest of the current calendar year, so only show them
    # when the date filter includes this year (no dates = All Years).
    this_year = datetime.datetime.now().year
    # Filter dates are 'YYYY-MM-DD' strings, or '' for All Years.
    has_range = bool(filters['start_date'] and filters['end_date'])
    first_year = int(filters['start_date'][:4]) if has_range else None
    last_year = int(filters['end_date'][:4]) if has_range else None
    show_projected = not has_range or first_year <= this_year <= last_year
    if show_projected:
        trend_title = "Current Year Income Trend"
    elif first_year == last_year:
        trend_title = f"{first_year} Income Trend"
    else:
        trend_title = f"{first_year}-{last_year} Income Trend"

    # Final Sort for Table (Using display_positions)
    income_table_list = sorted(list(display_positions.values()), key=lambda x: x['total_cost'], reverse=True)

    return render_template(
        'reports/dividend.html', 
        time_stamp=timestamp, 
        monthly_labels_json=json.dumps(chart_labels),
        monthly_values_json=json.dumps(chart_values),
        grid=grid, months=months, display_years=display_years, history_cells=history_cells,
        open_trades=open_trades,
        income_positions=income_table_list, # Filtered
        include_cash=include_cash,
        has_data=len(every_year_div_trades) > 0,
        projected_values_json=json.dumps(projected_values),
        show_projected=show_projected, trend_title=trend_title,
        **filters 
    )

@app.route('/reports/dividend/<int:year>/<int:month>', methods=['GET'])
@login_required
def reports_dividend_monthly(year, month):
    # 1. Exact query logic from main dividend report
    query = db.select(Trade).filter(Trade.option_type == 'DIV')
    query, filters = apply_global_filters(query)
    all_div_trades = db.session.execute(query).scalars().all()

    # 2. Exact date evaluation matching the main report grid
    monthly_trades = []
    if all_div_trades:
        for t in all_div_trades:
            trade_date = t.exit_date or t.entry_date
            if trade_date and trade_date.year == year and trade_date.month == month:
                monthly_trades.append(t)
    
    # 3. Aggregation logic for month detail view
    dividend_stats_list = []
    symbol_labels_json = "[]"
    symbol_values_json = "[]"
    
    if monthly_trades:
        data = []
        for t in monthly_trades:
            income = t.net_pnl or t.amount or t.price or 0
            data.append({'symbol': t.underlying, 'amount': income, 'count': 1})
        
        df = pd.DataFrame(data)
        df_stats = df.groupby('symbol').agg({'amount': 'sum', 'count': 'sum'}).reset_index()
        df_stats.rename(columns={'symbol': 'Underlying', 'amount': 'Total Income', 'count': '# Payments'}, inplace=True)
        df_stats.sort_values(by='Total Income', ascending=False, inplace=True)
        
        dividend_stats_list = df_stats.to_dict('records')
        
        symbol_labels_json = json.dumps(df_stats['Underlying'].tolist())
        symbol_values_json = json.dumps(df_stats['Total Income'].tolist())

    return render_template(
        'reports/dividend_monthly.html',
        symbol_labels_json=symbol_labels_json,
        symbol_values_json=symbol_values_json,
        dividend_stats_list=dividend_stats_list,
        year=year,
        month=month,
        month_name=calendar.month_name[month],
        has_data=len(dividend_stats_list) > 0,
        **filters
    )

@app.route('/reports/dividend/<symbol>')
@login_required
def dividend_detail(symbol):
    # 1. Base Query: Filter by the specific symbol and DIV type
    # We use .ilike() for the symbol just in case there are casing mismatches
    query = db.select(Trade).filter(
        Trade.underlying.ilike(symbol),
        Trade.option_type == 'DIV'
    ).order_by(Trade.entry_date.desc())

    # 2. Apply Global Filters with the new YTD flag
    # This will handle the Account filter AND the Year to Date date logic
    query, filters = apply_global_filters(query, is_dividend_detail=True)
    
    # 3. Execute and Calculate
    payments = db.session.execute(query).scalars().all()
    total_income = sum(p.net_pnl or 0 for p in payments)

    # 4. Render Template with filters context
    return render_template(
        'reports/dividend_detail.html',
        symbol=symbol,
        payments=payments,
        total_income=total_income,
        **filters  # This ensures start_date and end_date are available for the UI
    )

@app.route('/trade/<int:trade_id>/detail', methods=['GET', 'POST'])
@login_required
def trade_detail(trade_id):
    
    trade = db.session.get(Trade, trade_id)
    if not trade:
        flash("Trade not found.", "danger")
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        # Journal notes are turned off (form field hidden in trade_detail.html).
        # new_entry = request.form.get('notes', '').strip()
        raw_tags = request.form.get('tags', '').strip()

        # --- TAG SANITIZATION LOGIC ---
        # 1. Replace spaces with commas
        sanitized_input = raw_tags.replace(' ', ',')
        
        # 2. Strip ALL non-alphanumeric/non-comma characters (Removes #, $, @, etc.)
        sanitized_input = re.sub(r'[^a-zA-Z0-9,]', '', sanitized_input)
        
        # 3. Collapse multiple commas into one (Prevents ,,,, between tags)
        sanitized_input = re.sub(r',+', ',', sanitized_input)
        
        # 4. Final list processing: split, strip, uppercase, and drop empty strings
        tag_list = [t.strip().upper() for t in sanitized_input.split(',') if t.strip()]
        
        # 5. Remove duplicates while preserving order
        clean_tag_string = ",".join(dict.fromkeys(tag_list))

        # Update the trade object
        trade.tags = clean_tag_string

        # # Journal Entry Logic
        # if new_entry:
        #     timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        #     formatted_entry = f"[{timestamp}]\n{new_entry}"
        #     if trade.notes:
        #         trade.notes = f"{formatted_entry}\n\n{trade.notes}"
        #     else:
        #         trade.notes = formatted_entry
        
        db.session.commit()
        flash("Tags updated!", "success")
        return redirect(url_for('trade_detail', trade_id=trade_id))

    # --- Global Filter Support ---
    # This ensures your sidebar stays active and populated
    query = db.select(Trade)
    _, filters = apply_global_filters(query)

    unique_underlyings = db.session.execute(
        db.select(Trade.underlying).distinct().order_by(Trade.underlying)
    ).scalars().all()

    # Get Transactions/Children
    transactions = []
    if trade.merged_children_ids:
        try:
            child_ids = [int(id.strip()) for id in trade.merged_children_ids.split(',') if id.strip()]
            transactions = db.session.execute(
                db.select(Trade).filter(Trade.id.in_(child_ids)).order_by(Trade.entry_date.asc())
            ).scalars().all()
        except (ValueError, AttributeError):
            transactions = [trade]
    else:
        transactions = [trade]

    raw_strategies = db.session.execute(db.select(Trade.strategy).distinct()).scalars().all()
    unique_strategies = sorted({s for s in raw_strategies if s})

    # --- Calculate Net Position & Average Entry Price ---
    vol_a = sum(abs(float(t.quantity or 0)) for t in transactions if "BOT" in (t.action or "").upper())
    vol_b = sum(abs(float(t.quantity or 0)) for t in transactions if "SLD" in (t.action or "").upper())
    net_position = vol_a - vol_b

    # Determine which side opened the trade to calculate Average Entry
    # If Long (net > 0), we want avg of BOTs. If Short (net < 0), avg of SLDs.
    opening_side = "BOT" if net_position > 0 else "SLD"
    opening_legs = [t for t in transactions if opening_side in (t.action or "").upper()]
    
    total_cost = sum(abs(float(t.quantity or 0)) * float(t.price or 0) for t in opening_legs)
    opening_volume = sum(abs(float(t.quantity or 0)) for t in opening_legs)
    avg_price = (total_cost / opening_volume) if opening_volume > 0 else 0

    # --- Tags and Accounts (Existing Logic) ---
    all_tags_raw = db.session.execute(db.select(Trade.tags)).scalars().all()
    tag_set = set()
    for t_str in all_tags_raw:
        if t_str:
            tag_set.update([t.strip().upper() for t in t_str.split(',') if t.strip()])
    unique_tags = sorted(list(tag_set))

    all_accounts = db.session.execute(db.select(Account).order_by(Account.name)).scalars().all()

    back_url = request.referrer if request.referrer else url_for('dashboard')

    # Calendar days between entry and exit (or today, while still open)
    held_days = None
    if trade.entry_date:
        end = trade.exit_date or datetime.datetime.now()
        held_days = max((end.date() - trade.entry_date.date()).days, 0)

    return render_template(
        'reports/trade_detail.html',
            held_days=held_days,
            trade=trade, 
            parent_trade=trade,          # This fixes the 'Undefined' error
            user_accounts=all_accounts,   # This makes the dropdown work
            all_accounts=all_accounts,
            transactions=transactions,
            net_position=net_position,
            avg_price=avg_price, 
            unique_tags=unique_tags, 
            back_url=back_url,
            hide_filters=True,
            **filters)

@app.route('/update_trade_strategy/<int:trade_id>', methods=['POST'])
@login_required
def update_trade_strategy(trade_id):
    trade = db.session.get(Trade, trade_id)
    if not trade:
        flash("Trade not found.", "danger")
        return redirect(url_for('dashboard'))

    # 1. Get BOTH values from the form
    new_strategy = request.form.get('strategy', '').strip() # New field
   
    # 2. Update the parent trade columns
    trade.strategy = new_strategy
    
    # 3. Update children for merged trades (Consistency)
    if trade.merged_children_ids:
        child_ids = [int(id.strip()) for id in trade.merged_children_ids.split(',') if id.strip()]
        # Update both columns for all child trades
        Trade.query.filter(Trade.id.in_(child_ids)).update({
            Trade.strategy: new_strategy,
        }, synchronize_session=False)

    db.session.commit()
    
    flash("Trade categorization updated successfully!", "success")
    return redirect(request.referrer)

@app.route('/trade/<int:trade_id>/update_account', methods=['POST'])
@login_required
def update_trade_account(trade_id):
    new_account_name = request.form.get('new_account_name')
    trade = db.session.get(Trade, trade_id)
    
    if trade and new_account_name:
        # 1. Lookup the target account
        target_account = Account.query.filter_by(
            name=new_account_name, 
            user_id=current_user.id
        ).first()

        if target_account:
            old_account_name = trade.account_rel.name if trade.account_rel else "None"
            
            # 2. Update the parent trade column
            trade.account_id = target_account.id
            
            # 3. Update children for merged trades (using your merged_children_ids pattern)
            if trade.merged_children_ids:
                child_ids = [int(id.strip()) for id in trade.merged_children_ids.split(',') if id.strip()]
                Trade.query.filter(Trade.id.in_(child_ids)).update({
                    Trade.account_id: target_account.id
                }, synchronize_session=False)

            db.session.commit()
            
            flash(f"Trade and related executions moved from {old_account_name} to {new_account_name}.", "success")
        else:
            flash("Target account not found.", "danger")
            
    return redirect(url_for('trade_detail', trade_id=trade_id))

@app.route('/trade/<int:trade_id>/delete', methods=['POST'])
@login_required
def delete_single_trade(trade_id):
    trade = db.session.get(Trade, trade_id)
    if not trade:
        flash("Trade not found.", "danger")
        return redirect(url_for('dashboard'))

    try:
        # If it's a merged trade, delete the children first
        if trade.merged_children_ids:
            child_ids = [int(id.strip()) for id in trade.merged_children_ids.split(',') if id.strip()]
            Trade.query.filter(Trade.id.in_(child_ids)).delete(synchronize_session=False)
        
        # Delete the main trade record
        db.session.delete(trade)
        db.session.commit()
        flash("Trade and all associated executions deleted successfully.", "success")
        return redirect(url_for('dashboard'))
        
    except Exception as e:
        db.session.rollback()
        flash(f"Error deleting trade: {str(e)}", "danger")
        return redirect(request.referrer)

@app.route('/update_execution/<int:trade_id>', methods=['POST'])
@login_required
def update_execution(trade_id):
    tx = db.session.get(Trade, trade_id)
    if not tx:
        flash("Execution not found.", "danger")
        return redirect(request.referrer)

    try:
        # 1. Capture and round inputs
        new_price = round(float(request.form.get('new_price', tx.price or 0)), 2)
        new_qty = float(request.form.get('new_qty', tx.quantity or 0))
        
        # Optional new date/time (e.g. move a broker's Monday expiration or
        # assignment back to the Friday it really happened).
        new_date = None
        raw_date = (request.form.get('new_date') or '').strip()
        if raw_date:
            for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d'):
                try:
                    new_date = datetime.datetime.strptime(raw_date, fmt)
                    break
                except ValueError:
                    continue
            if new_date is None:
                raise ValueError(f"'{raw_date}' isn't a valid date.")
        old_minute = tx.entry_date.replace(second=0, microsecond=0) if tx.entry_date else None
        date_changed = new_date is not None and new_date != old_minute

        # 2. Update the individual execution
        tx.price = new_price
        tx.quantity = new_qty
        tx.num_transactions = new_qty # Keep volume tracking in sync
        if date_changed:
            # A standalone row that's already closed (e.g. a dividend) uses
            # the same date for entry and exit.
            if tx.exit_date is not None and tx.exit_date == tx.entry_date \
                    and not str(tx.merged_children_ids or '').startswith('PARENT:'):
                tx.exit_date = new_date
            tx.entry_date = new_date
        
        multiplier = 100 if tx.security_type == 'Option' else 1
        comm_fees = (tx.commission or 0) + (tx.fees or 0)
        
        # Recalculate Cash Flow (Amount)
        if (tx.action or '').upper().startswith('BOT'):
            tx.amount = round(-((new_price * new_qty * multiplier) + comm_fees), 2)
        else:
            tx.amount = round((new_price * new_qty * multiplier) - comm_fees, 2)

        # 3. SYNC THE PARENT (The Merged Trade)
        # Children store "PARENT:<id>"; a text search on the id could match
        # an unrelated trade (e.g. id 12 inside "112,113").
        parent_trade = None
        if tx.merged_children_ids and str(tx.merged_children_ids).startswith('PARENT:'):
            parent_id = str(tx.merged_children_ids).split(':', 1)[1]
            if parent_id.isdigit():
                parent_trade = Trade.query.filter_by(id=int(parent_id), user_id=current_user.id).first()
        
        if parent_trade:
            child_ids = [int(i.strip()) for i in parent_trade.merged_children_ids.split(',') if i.strip()]
            siblings = Trade.query.filter(Trade.id.in_(child_ids)).all()
            
            # Recalculate Parent Totals
            parent_trade.net_pnl = round(sum(s.amount for s in siblings), 2)
            parent_trade.amount = parent_trade.net_pnl 
            
            # Recalculate Parent Quantity based on new sibling volumes
            vol_a = sum(abs(s.quantity) for s in siblings if any(x in (s.action or "").upper() for x in ["BOT", "DRIP"]))
            vol_b = sum(abs(s.quantity) for s in siblings if "SLD" in (s.action or "").upper())
            parent_trade.quantity = round(max(vol_a, vol_b), 3)

            # Keep the parent's dates in step with its executions: it opens on
            # the first one and, once closed, closes on the last one. Reports
            # count a closed trade's P&L on its exit date.
            if date_changed:
                dated = [s.entry_date for s in siblings if s.entry_date]
                if dated:
                    parent_trade.entry_date = min(dated)
                    old_exit = parent_trade.exit_date
                    if old_exit is not None:
                        parent_trade.exit_date = max(dated)
                        for sib in siblings:
                            if sib.exit_date is not None and sib.exit_date == old_exit:
                                sib.exit_date = parent_trade.exit_date

        db.session.commit()
        msg = f"Updated {tx.underlying}: {new_qty} units @ ${new_price:,.2f}"
        if date_changed:
            msg += f", dated {new_date.strftime('%Y-%m-%d %H:%M')}"
        flash(msg, "success")
        
    except Exception as e:
        db.session.rollback()
        flash(f"Error: {str(e)}", "danger")

    return redirect(request.referrer)

@app.route('/account/history/<int:account_id>') # 🟢 Changed to account_id
@login_required
def view_account_history(account_id):
    # 1. Find the account object by ID and verify ownership
    account = Account.query.filter_by(id=account_id, user_id=current_user.id).first_or_404()
    
    active_acc = session.get('active_account', 'ALL')
    
    # Only show accounts belonging to the current user
    all_accounts = [acc.name for acc in Account.query.filter_by(user_id=current_user.id).all()]
    
    # 2. Filter history by the account ID
    history = UploadEvent.query.filter_by(account_id=account.id).order_by(UploadEvent.upload_time.desc()).all()
    
    return render_template('view_account_history.html', 
                           history=history,
                           account=account, 
                           account_name=account.name, # Pass the name to the template for the title
                           active_account=active_acc,
                           all_accounts=all_accounts)

@app.route('/account/delete/<int:account_id>', methods=['POST'])
@login_required
def delete_account(account_id):
    # 🟢 Security: Ensure the account exists AND belongs to the current user
    account = Account.query.filter_by(id=account_id, user_id=current_user.id).first_or_404()
    
    try:
        # 🟢 Clean up associated trades and events first (Cascade)
        Trade.query.filter_by(account_id=account.id).delete()
        UploadEvent.query.filter_by(account_id=account.id).delete()
        
        db.session.delete(account)
        db.session.commit()
        
        # If the deleted account was the active one, reset the filter
        if session.get('active_account') == account.name:
            session['active_account'] = 'ALL'
            
        flash(f"Account '{account.name}' and all its data have been deleted.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Error deleting account: {str(e)}", "danger")
        
    return redirect(url_for('trading_accounts'))

@app.route('/account/delete-batch/<batch_id>')
@login_required
def delete_batch(batch_id):
    # 1. 🟢 Find the record AND ensure it belongs to the current user
    event = UploadEvent.query.filter_by(batch_id=batch_id, user_id=current_user.id).first()
    
    if not event:
        flash("Import record not found or access denied.", "danger")
        return redirect(url_for('trading_accounts'))
    
    target_account_id = event.account_id
    
    try:
        # 3. 🟢 Delete trades (also verifying user_id for safety)
        trades_deleted = Trade.query.filter_by(batch_id=batch_id, user_id=current_user.id).delete()
        
        # 4. Delete the history event record
        db.session.delete(event)
        
        db.session.commit()
        flash(f"Successfully deleted import. {trades_deleted} executions removed.", "success")
        
    except Exception as e:
        db.session.rollback()
        flash(f"Error deleting batch: {str(e)}", "danger")
    
    return redirect(url_for('view_account_history', account_id=target_account_id))

@app.route('/account/manual-execution', methods=['GET', 'POST'])
@login_required
def add_manual_execution():
    # Get all accounts for the dropdown
    user_accounts = Account.query.filter_by(user_id=current_user.id).all()
    
    if request.method == 'POST':
        try:
            # 1. Get the account ID from the form selection
            selected_account_id = request.form.get('account_id')
            acc_info = Account.query.filter_by(id=selected_account_id, user_id=current_user.id).first_or_404()
            
            manual_batch_id = f"manual_{str(uuid.uuid4())[:8]}"
            
            # --- Capture Logic Fields ---
            underlying = request.form.get('Underlying', '').upper().strip()
            sec_type = request.form.get('Security_Type')
            qty = float(request.form.get('Quantity', 1))
            price = float(request.form.get('Price', 0))
            
            # --- Normalize Action to 'BOT' or 'SLD' ---
            form_action = request.form.get('Action', 'YOU BOUGHT')

            is_buy_action = any(kw in form_action.upper() for kw in ['BOUGHT', 'BOT', 'BUY'])
            
            # --- Symbol Generation ---
            generated_symbol = underlying
            if sec_type == 'Option':
                opt_type = (request.form.get('Option_Type') or 'CALL').strip().upper()[0]
                strike = request.form.get('Strike', '0')
                exp = request.form.get('Expiration_Date', '0')
                generated_symbol = f"{underlying}_{exp}_{strike}_{opt_type}"

            # --- Type column (option_type) ---
            # Imports store 'STOCK' for shares and 'CALL'/'PUT' for options; the
            # trade tables show this column as "Type", so match that here.
            if sec_type == 'Option':
                opt_type_val = (request.form.get('Option_Type') or 'CALL').strip().upper()
            else:
                opt_type_val = 'STOCK'

            # --- Net Cash Calculation ---
            commission = float(request.form.get('Commission', 0))
            fees = float(request.form.get('Fees', 0))
            multiplier = 100 if sec_type == 'Option' else 1
            raw_amount = qty * price * multiplier
        

            if is_buy_action:
                final_amount = -(raw_amount + commission + fees)
            else:
                final_amount = (raw_amount - commission - fees)

            # 2. Create the Execution
            new_execution = Trade(
                user_id=current_user.id,
                account_id=acc_info.id,
                batch_id=manual_batch_id,
                broker=acc_info.broker,
                action=form_action,
                underlying=underlying,
                symbol=generated_symbol, 
                security_type=sec_type,
                option_type=opt_type_val,
                strike=request.form.get('Strike') if sec_type == 'Option' else None,
                expiration_date=request.form.get('Expiration_Date') if sec_type == 'Option' else None,
                entry_date=datetime.datetime.strptime(request.form.get('Run Date'), '%Y-%m-%dT%H:%M'),
                quantity=qty,
                num_transactions=qty,
                price=price,
                commission=commission,
                fees=fees,
                amount=final_amount,
                status='Open',
                sort_id=999
            )

            db.session.add(new_execution)
            db.session.commit()

            # --- SMART REDIRECT LOGIC ---
            parent_id = request.form.get('parent_id')
            
            flash(f"Manual execution for {underlying} added.", "success")
            
            if parent_id:
                # Go back to the trade we are currently viewing
                return redirect(url_for('trade_detail', trade_id=parent_id))
            
            # Fallback for the standalone manual form
            return redirect(url_for('trade_detail', trade_id=new_execution.id))

        except Exception as e:
            db.session.rollback()
            flash(f"Error: {str(e)}", "danger")

    return render_template('manual_execution_form.html', user_accounts=user_accounts)

@app.route('/debug')
def debug_performance():
    history = getattr(app, 'perf_history', [])
    rows = "".join([
        f"<tr><td>{item['timestamp']}</td><td>{item['path']}</td><td>{item['time']}s</td></tr>" 
        for item in history
    ])
    
    return f"""
    <html>
        <head>
            <title>Performance Monitor</title>
            <style>
                body {{ font-family: sans-serif; margin: 40px; line-height: 1.6; }}
                table {{ border-collapse: collapse; width: 100%; max-width: 800px; }}
                th, td {{ padding: 12px; border: 1px solid #ddd; text-align: left; }}
                th {{ background-color: #f4f4f4; }}
                .slow {{ color: red; font-weight: bold; }}
            </style>
        </head>
        <body>
            <h1>Live Performance Monitor</h1>
            <p>Showing the last 10 requests. Refresh this page to update.</p>
            <table>
                <tr><th>Time</th><th>Route</th><th>Duration</th></tr>
                {rows if rows else "<tr><td colspan='3'>No data yet. Visit some pages first!</td></tr>"}
            </table>
            <br>
            <h3>Troubleshooting Guide:</h3>
            <ul>
                <li><b>Under 0.5s:</b> Healthy.</li>
                <li><b>0.5s - 2.0s:</b> Getting heavy. Consider filtering your queries.</li>
                <li><b>Over 5.0s:</b> Critical. This usually means a <b>Full Table Scan</b> is happening.</li>
            </ul>
            <p><a href="/">← Back to App</a></p>
        </body>
    </html>
    """

@app.context_processor
def inject_filter_options():
    # 1. Fetch Unique Symbols
    symbols_raw = db.session.execute(db.select(Trade.underlying).distinct()).scalars().all()
    unique_underlyings = sorted([s for s in symbols_raw if s])

    # 2. Fetch Unique Strategies (NEW)
    strategies_raw = db.session.execute(db.select(Trade.strategy).distinct()).scalars().all()
    strategy_options = sorted([st for st in strategies_raw if st])

    # 4. Fetch and Parse Unique Tags
    all_tags_raw = db.session.execute(db.select(Trade.tags).where(Trade.tags != None)).scalars().all()
    tag_set = set()
    for entry in all_tags_raw:
        if entry:
            for t in entry.split(','):
                tag_set.add(t.strip())
    tag_options = sorted(list(tag_set))

    # These variables are now available to EVERY .html file automatically
    return dict(
        unique_underlyings=unique_underlyings,
        strategy_options=strategy_options,  # Added this
        tag_options=tag_options
    )

@app.route('/clear_cache', methods=['GET'])
@login_required
def clear_cache():
    import os
    
    # Define the path to the charts folder
    chart_dir = os.path.join(app.root_path, 'static', 'charts')
    
    files_to_delete = ['equity_curve.png', 'pnl_by_symbol.png']
    
    deleted_count = 0
    for filename in files_to_delete:
        file_path = os.path.join(chart_dir, filename)
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
                deleted_count += 1
            except Exception as e:
                flash(f"Error deleting {filename}: {e}", "error")
                return redirect(url_for('dashboard'))

    flash(f"Successfully cleared {deleted_count} old chart image(s). Please refresh the dashboard now.", "success")
    return redirect(url_for('dashboard'))

from sqlalchemy import text

# --- DATABASE INITIALIZATION ---
with app.app_context():
    db.create_all()

    # Add the yield_direction column to older databases that don't have it yet
    existing_cols = {c['name'] for c in db.inspect(db.engine).get_columns('dividend_tracker')}
    if 'yield_direction' not in existing_cols:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE dividend_tracker ADD COLUMN yield_direction VARCHAR(10)"))
        print("Added yield_direction column to the database.")

    # Add the backup_codes column (two-factor backup codes) to older databases
    user_cols = {c['name'] for c in db.inspect(db.engine).get_columns('user')}
    if 'backup_codes' not in user_cols:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE user ADD COLUMN backup_codes TEXT"))
        print("Added backup_codes column to the database.")

# --- RUNNING THE APP ---
if __name__ == '__main__':
    app.run(debug=False)