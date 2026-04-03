import sqlite3
from contextlib import contextmanager
from datetime import datetime
import os
import logging

logger = logging.getLogger(__name__)

DATABASE = os.environ.get('DATABASE', 'LoThone.db')

import threading
_local = threading.local()

def _get_thread_connection():
    """Return a per-thread SQLite connection, creating one if needed."""
    conn = getattr(_local, 'connection', None)
    if conn is None:
        conn = sqlite3.connect(DATABASE, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('PRAGMA journal_mode = WAL')
        _local.connection = conn
    return conn

def close_connection():
    """Close the current thread's SQLite connection if open."""
    conn = getattr(_local, 'connection', None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _local.connection = None

@contextmanager
def get_db():
    conn = _get_thread_connection()
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise

class DatabaseManager:
    @staticmethod
    def execute(query, params=(), fetch_one=False, fetch_all=False, commit=True):
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            result = None
            if fetch_one:
                result = cursor.fetchone()
            elif fetch_all:
                result = cursor.fetchall()
            if commit:
                conn.commit()
            return result

    @staticmethod
    def execute_many(query, params_list, commit=True):
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.executemany(query, params_list)
            if commit:
                conn.commit()
            return cursor.rowcount

    @staticmethod
    def fetch_all(query, params=()):
        return DatabaseManager.execute(query, params, fetch_all=True, commit=False)

    @staticmethod
    def fetch_one(query, params=()):
        return DatabaseManager.execute(query, params, fetch_one=True, commit=False)

    @staticmethod
    def insert(query, params=()):
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            conn.commit()
            return cursor.lastrowid

    @staticmethod
    def update(query, params=()):
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            conn.commit()
            return cursor.rowcount

    @staticmethod
    def delete(query, params=()):
        return DatabaseManager.update(query, params)

def init_db():
    with get_db() as conn:
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                type TEXT NOT NULL CHECK(type IN ('income', 'expense'))
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                category_id INTEGER NOT NULL,
                currency_code TEXT DEFAULT 'MMK',
                exchange_rate REAL DEFAULT 1.0,
                base_amount REAL,
                notes TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (category_id) REFERENCES categories(id)
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS currencies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                symbol TEXT NOT NULL,
                decimal_places INTEGER DEFAULT 2,
                is_active INTEGER DEFAULT 1
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS exchange_rates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_currency TEXT NOT NULL,
                to_currency TEXT NOT NULL,
                rate REAL NOT NULL,
                effective_date TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                table_name TEXT NOT NULL,
                record_id INTEGER,
                old_data TEXT,
                new_data TEXT,
                user_id INTEGER,
                ip_address TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                email TEXT,
                is_admin INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Create indexes for performance
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions(category_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_transactions_currency ON transactions(currency_code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_audit_log_created ON audit_log(created_at)')
        
        conn.commit()

    _migrate_db()
    _seed_default_data()


def _migrate_db():
    """Apply schema migrations for existing databases."""
    with get_db() as conn:
        cursor = conn.cursor()
        # Add is_admin column if it doesn't exist (migration for existing DBs)
        try:
            cursor.execute('ALTER TABLE users ADD COLUMN is_admin INTEGER DEFAULT 0')
            conn.commit()
            logger.info('Migration: added is_admin column to users')
        except Exception:
            pass  # Column already exists

        # Add decimal_places column if it doesn't exist
        try:
            cursor.execute('ALTER TABLE currencies ADD COLUMN decimal_places INTEGER DEFAULT 2')
            conn.commit()
            logger.info('Migration: added decimal_places column to currencies')
        except Exception:
            pass  # Column already exists

        # Add must_change_password column if it doesn't exist
        try:
            cursor.execute('ALTER TABLE users ADD COLUMN must_change_password INTEGER DEFAULT 0')
            conn.commit()
            logger.info('Migration: added must_change_password column to users')
        except Exception:
            pass  # Column already exists

def _seed_default_data():
    # Only seed once — check if already seeded
    already_seeded = DatabaseManager.fetch_one("SELECT value FROM settings WHERE key = 'seeded'")
    if already_seeded:
        create_default_admin()
        return

    default_currencies = [
        ('MMK', 'Myanmar Kyat', 'K', 0, 1),
        ('USD', 'US Dollar', '$', 2, 1),
    ]
    
    for code, name, symbol, decimal_places, active in default_currencies:
        DatabaseManager.execute(
            'INSERT OR IGNORE INTO currencies (code, name, symbol, decimal_places, is_active) VALUES (?, ?, ?, ?, ?)',
            (code, name, symbol, decimal_places, active)
        )
    
    DatabaseManager.execute(
        'INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)',
        ('base_currency', os.environ.get('BASE_CURRENCY', 'MMK'))
    )
    DatabaseManager.execute(
        'INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)',
        ('exchange_rate_usd', os.environ.get('EXCHANGE_RATE_USD', '3650'))
    )
    DatabaseManager.execute(
        'INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)',
        ('date_format', 'YYYY-MM-DD')
    )

    # Seed default exchange rate: 1 USD = 3650 MMK
    from datetime import date as _date
    DatabaseManager.execute(
        'INSERT OR IGNORE INTO exchange_rates (from_currency, to_currency, rate, effective_date) VALUES (?, ?, ?, ?)',
        ('USD', 'MMK', 3650.0, str(_date.today()))
    )

    # Seed sample categories
    sample_categories = [
        ('Sales Revenue',    'income'),
        ('Service Income',   'income'),
        ('Other Income',     'income'),
        ('Salary',           'expense'),
        ('Office Rent',      'expense'),
        ('Utilities',        'expense'),
        ('Marketing',        'expense'),
        ('Software & Tools', 'expense'),
        ('Travel',           'expense'),
        ('Miscellaneous',    'expense'),
    ]
    for name, ctype in sample_categories:
        DatabaseManager.execute(
            'INSERT OR IGNORE INTO categories (name, type) VALUES (?, ?)',
            (name, ctype)
        )

    # Seed sample transactions (last 3 months)
    from datetime import date as _date2, timedelta as _td
    today = _date2.today()

    def _m(months_ago, day):
        d = today.replace(day=1)
        for _ in range(months_ago):
            d = (d - _td(days=1)).replace(day=1)
        try:
            return d.replace(day=day).isoformat()
        except ValueError:
            return (d.replace(day=1) + _td(days=32)).replace(day=1) - _td(days=1)

    def _cat(name):
        r = DatabaseManager.fetch_one('SELECT id FROM categories WHERE name = ?', (name,))
        return r['id'] if r else 1

    sample_transactions = [
        # 3 months ago
        (_m(2,  1),  'Monthly Sales Revenue',     12500000, 'Sales Revenue',    'MMK', 1,    12500000),
        (_m(2,  3),  'Web Design Service',          2800000, 'Service Income',   'MMK', 1,     2800000),
        (_m(2,  5),  'Office Rent - March',         1500000, 'Office Rent',      'MMK', 1,     1500000),
        (_m(2,  7),  'Staff Salary x3',             4500000, 'Salary',           'MMK', 1,     4500000),
        (_m(2, 10),  'Google Ads Campaign',          850000, 'Marketing',        'MMK', 1,      850000),
        (_m(2, 12),  'Electricity & Internet',       320000, 'Utilities',        'MMK', 1,      320000),
        (_m(2, 15),  'Adobe Creative Cloud',            600, 'Software & Tools', 'USD', 3650,  2190000),
        (_m(2, 18),  'Consulting Income',            1200000, 'Service Income',  'MMK', 1,     1200000),
        (_m(2, 22),  'Business Trip - Mandalay',      480000, 'Travel',          'MMK', 1,      480000),
        (_m(2, 25),  'Office Supplies',               145000, 'Miscellaneous',   'MMK', 1,      145000),
        # 2 months ago
        (_m(1,  1),  'Monthly Sales Revenue',     15800000, 'Sales Revenue',    'MMK', 1,    15800000),
        (_m(1,  2),  'App Development Service',    4200000, 'Service Income',   'MMK', 1,     4200000),
        (_m(1,  5),  'Office Rent',                1500000, 'Office Rent',      'MMK', 1,     1500000),
        (_m(1,  7),  'Staff Salary x3',            4500000, 'Salary',           'MMK', 1,     4500000),
        (_m(1,  9),  'Facebook Ads',                650000, 'Marketing',        'MMK', 1,      650000),
        (_m(1, 11),  'Electricity & Internet',      310000, 'Utilities',        'MMK', 1,      310000),
        (_m(1, 14),  'AWS Hosting',                    200, 'Software & Tools', 'USD', 3650,   730000),
        (_m(1, 16),  'Freelance Design Income',     980000, 'Other Income',     'MMK', 1,      980000),
        (_m(1, 20),  'Client Meeting Travel',        220000, 'Travel',          'MMK', 1,      220000),
        (_m(1, 24),  'Zoom & Slack Subscription',      50,  'Software & Tools', 'USD', 3650,   182500),
        (_m(1, 28),  'Stationery & Printing',        95000, 'Miscellaneous',    'MMK', 1,       95000),
        # This month
        (_m(0,  1),  'Monthly Sales Revenue',     18200000, 'Sales Revenue',    'MMK', 1,    18200000),
        (_m(0,  2),  'Office Rent',                1500000, 'Office Rent',      'MMK', 1,     1500000),
        (_m(0,  3),  'Mobile App Service',         3500000, 'Service Income',   'MMK', 1,     3500000),
        (_m(0,  5),  'Staff Salary x3',            4500000, 'Salary',           'MMK', 1,     4500000),
        (_m(0,  7),  'Instagram Ads',               720000, 'Marketing',        'MMK', 1,      720000),
        (_m(0,  8),  'Electricity & Internet',      335000, 'Utilities',        'MMK', 1,      335000),
        (_m(0, 10),  'GitHub Copilot',                  10, 'Software & Tools', 'USD', 3650,    36500),
        (_m(0, 12),  'Referral Commission',          450000, 'Other Income',    'MMK', 1,      450000),
        (_m(0, 15),  'Team Lunch',                   185000, 'Miscellaneous',   'MMK', 1,      185000),
    ]

    for date, desc, amount, cat_name, currency, rate, base_amount in sample_transactions:
        DatabaseManager.execute(
            '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (date, desc, amount, _cat(cat_name), currency, rate, base_amount)
        )

    # Mark as seeded so we never re-seed on restart
    DatabaseManager.execute(
        'INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)',
        ('seeded', '1')
    )

    create_default_admin()

def create_default_admin():
    from werkzeug.security import generate_password_hash
    import secrets
    existing = DatabaseManager.fetch_one('SELECT id FROM users WHERE username = ?', ('admin',))
    if not existing:
        # Generate a random temporary password — admin must change on first login
        temp_password = secrets.token_urlsafe(12)
        password_hash = generate_password_hash(temp_password)
        DatabaseManager.insert(
            'INSERT INTO users (username, password_hash, email, is_admin, is_active, must_change_password) VALUES (?, ?, ?, ?, ?, ?)',
            ('admin', password_hash, 'admin@LoThone.local', 1, 1, 1)
        )
        logger.warning(f"Default admin created. Temporary password: {temp_password} — CHANGE THIS IMMEDIATELY")
    else:
        DatabaseManager.update(
            'UPDATE users SET is_admin = 1 WHERE username = ?', ('admin',)
        )

class AuditLogger:
    @staticmethod
    def log(action, table_name, record_id=None, old_data=None, new_data=None, user_id=None, ip_address=None):
        import json
        DatabaseManager.execute(
            '''INSERT INTO audit_log 
               (action, table_name, record_id, old_data, new_data, user_id, ip_address)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (action, table_name, record_id,
             json.dumps(old_data) if old_data else None,
             json.dumps(new_data) if new_data else None,
             user_id, ip_address)
        )

    @staticmethod
    def get_logs(limit=100):
        return DatabaseManager.fetch_all(
            '''SELECT a.*, COALESCE(u.username, CAST(a.user_id AS TEXT), '-') as username
               FROM audit_log a LEFT JOIN users u ON a.user_id = u.id
               ORDER BY a.created_at DESC LIMIT ?''',
            (limit,)
        )
