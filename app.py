import os
import zipfile
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file, jsonify, Response
from dotenv import load_dotenv
import io

load_dotenv()

# Simple in-memory login attempt tracker
_login_attempts = {}  # {ip: {'count': int, 'locked_until': datetime}}

def _check_login_rate_limit(ip):
    """Returns (is_blocked, seconds_remaining)"""
    entry = _login_attempts.get(ip)
    if not entry:
        return False, 0
    if entry.get('locked_until') and datetime.now() < entry['locked_until']:
        remaining = int((entry['locked_until'] - datetime.now()).total_seconds())
        return True, remaining
    return False, 0

def _record_failed_login(ip):
    entry = _login_attempts.get(ip, {'count': 0, 'locked_until': None})
    entry['count'] += 1
    if entry['count'] >= 5:
        entry['locked_until'] = datetime.now() + timedelta(minutes=15)
        entry['count'] = 0
    _login_attempts[ip] = entry

def _clear_login_attempts(ip):
    _login_attempts.pop(ip, None)

from database import DatabaseManager, init_db, AuditLogger, get_db
from forms import (
    TransactionForm, CategoryForm, CurrencyForm, ExchangeRateForm,
    SettingsForm, ImportForm, LoginForm, UserForm, ReportFilterForm, PaginationForm
)
from utils import (
    get_setting, set_setting, get_currencies, get_all_currencies, get_categories,
    get_exchange_rate, get_currency_symbol, format_currency,
    login_required, admin_required, get_client_ip,
    export_to_csv, export_to_excel, export_to_pdf,
    DateRangePicker, sanitize_input, calculate_pagination, logger,
    format_date, parse_date_input, DATE_FORMATS, get_date_format
)

app = Flask(__name__)
app.jinja_env.filters['format_date'] = format_date

@app.context_processor
def inject_date_format():
    _, fmt = get_date_format()
    return dict(g_date_format=fmt)
# Generate a persistent secret key if not provided
SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    import warnings
    warnings.warn('SECRET_KEY not set! Using a random key. Sessions will be invalidated on restart.')
    SECRET_KEY = os.urandom(24)
app.config['SECRET_KEY'] = SECRET_KEY
app.config['WTF_CSRF_ENABLED'] = True
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 3600  # 1 hour session timeout

DATABASE = os.environ.get('DATABASE', 'LoThone.db')
BASE_CURRENCY = os.environ.get('BASE_CURRENCY', 'MMK')

def get_categories_form_choices():
    categories = get_categories()
    return [(c['id'], f"{c['name']} ({c['type']})") for c in categories]

def get_currencies_form_choices():
    currencies = get_currencies()
    return [(c['code'], f"{c['code']} - {c['name']}") for c in currencies]

def populate_form_choices(form):
    if hasattr(form, 'category_id'):
        form.category_id.choices = [(0, 'Select Category')] + get_categories_form_choices()
    if hasattr(form, 'currency_code'):
        form.currency_code.choices = get_currencies_form_choices()
    if hasattr(form, 'from_currency'):
        form.from_currency.choices = get_currencies_form_choices()
    if hasattr(form, 'to_currency'):
        form.to_currency.choices = get_currencies_form_choices()
    if hasattr(form, 'import_currency'):
        form.import_currency.choices = get_currencies_form_choices()
    if hasattr(form, 'base_currency'):
        form.base_currency.choices = get_currencies_form_choices()

@app.context_processor
def inject_user():
    from flask_wtf.csrf import generate_csrf
    return {
        'logged_in': 'user_id' in session,
        'username': session.get('username', ''),
        'is_admin': session.get('is_admin', False),
        'csrf_token': generate_csrf,
        'current_user_id': session.get('user_id')
    }

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    
    form = LoginForm()
    if form.validate_on_submit():
        ip = get_client_ip()
        is_blocked, wait = _check_login_rate_limit(ip)
        if is_blocked:
            flash(f'Too many failed attempts. Try again in {wait} seconds.', 'error')
            return render_template('login.html', form=form)

        username = sanitize_input(form.username.data)
        result = DatabaseManager.fetch_one(
            'SELECT * FROM users WHERE username = ? AND is_active = 1',
            (username,)
        )
        
        if result:
            from werkzeug.security import check_password_hash
            if check_password_hash(result['password_hash'], form.password.data):
                _clear_login_attempts(ip)
                session.permanent = True
                session['user_id'] = result['id']
                session['username'] = result['username']
                session['is_admin'] = bool(result['is_admin'])
                logger.info(f"User {username} logged in from {ip}")
                if result['must_change_password']:
                    flash('Please change your password before continuing.', 'error')
                    return redirect(url_for('change_password'))
                flash('Login successful!', 'success')
                next_page = request.args.get('next')
                if next_page and next_page.startswith('/'):
                    return redirect(next_page)
                return redirect(url_for('dashboard'))
        
        _record_failed_login(ip)
        flash('Invalid username or password', 'error')
    
    return render_template('login.html', form=form)

@app.route('/logout')
def logout():
    if 'user_id' in session:
        logger.info(f"User {session.get('username')} logged out")
        session.clear()
    return redirect(url_for('login'))


@app.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        from werkzeug.security import check_password_hash, generate_password_hash
        current = request.form.get('current_password', '')
        new_pw = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')

        user = DatabaseManager.fetch_one('SELECT * FROM users WHERE id = ?', (session['user_id'],))

        if not check_password_hash(user['password_hash'], current):
            flash('Current password is incorrect.', 'error')
            return redirect(url_for('change_password'))
        if len(new_pw) < 8:
            flash('New password must be at least 8 characters.', 'error')
            return redirect(url_for('change_password'))
        if new_pw != confirm:
            flash('Passwords do not match.', 'error')
            return redirect(url_for('change_password'))

        DatabaseManager.update(
            'UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?',
            (generate_password_hash(new_pw), session['user_id'])
        )
        logger.info(f"User {session.get('username')} changed password")
        flash('Password changed successfully!', 'success')
        return redirect(url_for('dashboard'))

    must_change = False
    user = DatabaseManager.fetch_one('SELECT must_change_password FROM users WHERE id = ?', (session['user_id'],))
    if user:
        must_change = bool(user['must_change_password'])
    return render_template('change_password.html', must_change=must_change)

@app.route('/register', methods=['GET', 'POST'])
@admin_required
def register():
    form = UserForm()
    if form.validate_on_submit():
        username = sanitize_input(form.username.data)
        email = sanitize_input(form.email.data) if form.email.data else None
        
        from werkzeug.security import generate_password_hash
        if not form.password.data:
            flash('Password is required', 'error')
            return render_template('register.html', form=form)
        
        password_hash = generate_password_hash(form.password.data)
        
        try:
            DatabaseManager.insert(
                'INSERT INTO users (username, email, password_hash, is_active, is_admin) VALUES (?, ?, ?, ?, ?)',
                (username, email, password_hash, form.is_active.data, form.is_admin.data)
            )
            AuditLogger.log('CREATE', 'users', None, None, {'username': username}, session.get('user_id'), get_client_ip())
            logger.info(f"User {username} created by {session.get('username')}")
            flash('User created successfully!', 'success')
            return redirect(url_for('settings', tab='users'))
        except Exception as e:
            if 'UNIQUE constraint' in str(e):
                flash('Username already exists!', 'error')
            else:
                flash('Error creating user', 'error')
            logger.error(f"Error creating user: {e}")
    
    return render_template('register.html', form=form)

@app.route('/users')
@admin_required
def users():
    users_list = DatabaseManager.fetch_all('SELECT id, username, email, is_active, is_admin, created_at FROM users ORDER BY created_at DESC')
    return render_template('users.html', users=users_list)

@app.route('/edit-user/<int:id>', methods=['GET', 'POST'])
@admin_required
def edit_user(id):
    user = DatabaseManager.fetch_one('SELECT * FROM users WHERE id = ?', (id,))
    if not user:
        flash('User not found!', 'error')
        return redirect(url_for('users'))

    if request.method == 'POST':
        email = sanitize_input(request.form.get('email', ''))
        is_active = 1 if request.form.get('is_active') else 0
        is_admin = 1 if request.form.get('is_admin') else 0
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        if new_password:
            if len(new_password) < 8:
                flash('Password must be at least 8 characters.', 'error')
                return render_template('edit_user.html', user=user)
            if new_password != confirm_password:
                flash('Passwords do not match.', 'error')
                return render_template('edit_user.html', user=user)
            from werkzeug.security import generate_password_hash
            DatabaseManager.update(
                'UPDATE users SET email=?, is_active=?, is_admin=?, password_hash=? WHERE id=?',
                (email, is_active, is_admin, generate_password_hash(new_password), id)
            )
        else:
            DatabaseManager.update(
                'UPDATE users SET email=?, is_active=?, is_admin=? WHERE id=?',
                (email, is_active, is_admin, id)
            )

        AuditLogger.log('UPDATE', 'users', id, None, {'email': email, 'is_active': is_active}, session.get('user_id'), get_client_ip())
        logger.info(f"User {id} updated by {session.get('username')}")
        flash('User updated successfully!', 'success')
        return redirect(url_for('settings', tab='users'))

    return render_template('edit_user.html', user=user)

@app.route('/delete-user/<int:id>', methods=['POST'])
@admin_required
def delete_user(id):
    if id == session.get('user_id'):
        flash('Cannot delete your own account!', 'error')
        return redirect(url_for('settings', tab='users'))
    DatabaseManager.delete('DELETE FROM users WHERE id = ?', (id,))
    AuditLogger.log('DELETE', 'users', id, None, None, session.get('user_id'), get_client_ip())
    logger.info(f"User {id} deleted by {session.get('username')}")
    flash('User deleted successfully!', 'success')
    return redirect(url_for('settings', tab='users'))

@app.route('/dashboard')
@login_required
def dashboard():
    base_currency = get_setting('base_currency', BASE_CURRENCY)
    
    total_income = DatabaseManager.fetch_one(
        '''SELECT SUM(COALESCE(base_amount, amount)) as total FROM transactions t 
           JOIN categories c ON t.category_id = c.id WHERE c.type = ?''',
        ('income',)
    )['total'] or 0
    
    total_expense = DatabaseManager.fetch_one(
        '''SELECT SUM(COALESCE(base_amount, amount)) as total FROM transactions t 
           JOIN categories c ON t.category_id = c.id WHERE c.type = ?''',
        ('expense',)
    )['total'] or 0
    
    gross_profit = total_income - total_expense
    
    category_summary = DatabaseManager.fetch_all(
        '''SELECT c.name, c.type, SUM(COALESCE(t.base_amount, t.amount)) as total 
           FROM transactions t JOIN categories c ON t.category_id = c.id 
           GROUP BY c.id, c.name, c.type ORDER BY c.type, total DESC''',
    )
    
    monthly_data = DatabaseManager.fetch_all(
        '''SELECT strftime('%Y-%m', date) as month, 
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as income,
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as expense
           FROM transactions t JOIN categories c ON t.category_id = c.id
           GROUP BY month ORDER BY month DESC LIMIT 12''',
        ('income', 'expense')
    )

    yearly_data = DatabaseManager.fetch_all(
        '''SELECT strftime('%Y', date) as year,
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as income,
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as expense
           FROM transactions t JOIN categories c ON t.category_id = c.id
           GROUP BY year ORDER BY year DESC''',
        ('income', 'expense')
    )

    # Expense breakdown by category per month (last 12 months)
    expense_by_category = DatabaseManager.fetch_all(
        '''SELECT strftime('%Y-%m', t.date) as month, c.name as category,
                  SUM(COALESCE(t.base_amount, t.amount)) as total
           FROM transactions t JOIN categories c ON t.category_id = c.id
           WHERE c.type = 'expense'
           GROUP BY month, c.id, c.name ORDER BY month ASC''',
    )
    # Build structured data for chart: {month: {category: total}}
    expense_months = sorted(set(r['month'] for r in expense_by_category))[-12:]
    expense_categories = sorted(set(r['category'] for r in expense_by_category))
    expense_map = {(r['month'], r['category']): float(r['total'] or 0) for r in expense_by_category}
    expense_chart = {
        'months': expense_months,
        'categories': expense_categories,
        'data': {cat: [expense_map.get((m, cat), 0) for m in expense_months] for cat in expense_categories}
    }
    
    recent_transactions = DatabaseManager.fetch_all(
        '''SELECT t.*, c.name as category_name, c.type 
           FROM transactions t JOIN categories c ON t.category_id = c.id 
           ORDER BY t.date DESC, t.id DESC LIMIT 10''',
    )
    
    chart_data = {
        'labels': [m['month'] for m in reversed(monthly_data)],
        'income': [float(m['income'] or 0) for m in reversed(monthly_data)],
        'expense': [float(m['expense'] or 0) for m in reversed(monthly_data)]
    }
    
    return render_template('dashboard.html',
        total_income=total_income,
        total_expense=total_expense,
        gross_profit=gross_profit,
        category_summary=category_summary,
        monthly_data=monthly_data,
        yearly_data=yearly_data,
        recent_transactions=recent_transactions,
        base_currency=base_currency,
        chart_data=chart_data,
        expense_chart=expense_chart
    )

@app.route('/transactions')
@login_required
def transactions():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 25, type=int)
    filter_type = request.args.get('type', '')
    filter_category = request.args.get('category', '')
    filter_month = request.args.get('month', '')
    
    query = '''SELECT t.*, c.name as category_name, c.type 
               FROM transactions t JOIN categories c ON t.category_id = c.id WHERE 1=1'''
    count_query = '''SELECT COUNT(*) as count FROM transactions t 
                     JOIN categories c ON t.category_id = c.id WHERE 1=1'''
    params = []
    
    if filter_type:
        query += ' AND c.type = ?'
        count_query += ' AND c.type = ?'
        params.append(filter_type)
    if filter_category:
        query += ' AND c.id = ?'
        count_query += ' AND c.id = ?'
        params.append(filter_category)
    if filter_month:
        query += ' AND strftime("%Y-%m", t.date) = ?'
        count_query += ' AND strftime("%Y-%m", t.date) = ?'
        params.append(filter_month)
    
    total = DatabaseManager.fetch_one(count_query, params)['count']
    pagination = calculate_pagination(total, page, per_page)
    
    query += ' ORDER BY t.date DESC, t.id DESC LIMIT ? OFFSET ?'
    params.extend([per_page, (page - 1) * per_page])
    
    transactions_list = DatabaseManager.fetch_all(query, params)
    categories = get_categories()
    
    return render_template('transactions.html',
        transactions=transactions_list,
        categories=categories,
        filter_type=filter_type,
        filter_category=filter_category,
        filter_month=filter_month,
        pagination=pagination
    )

@app.route('/add', methods=['GET', 'POST'])
@login_required
def add_transaction():
    form = TransactionForm()
    populate_form_choices(form)
    
    if request.method == 'GET':
        base_currency = get_setting('base_currency', BASE_CURRENCY)
        form.currency_code.data = base_currency
        form.exchange_rate.data = 1
    
    if request.method == 'POST' and form.validate():
        base_currency = get_setting('base_currency', BASE_CURRENCY)
        currency_code = form.currency_code.data
        exchange_rate = form.exchange_rate.data if form.exchange_rate.data else 1.0
        base_amount = form.amount.data * exchange_rate if currency_code != base_currency else form.amount.data
        
        record_id = DatabaseManager.insert(
            '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (form.date.data.isoformat(), form.description.data, form.amount.data,
             form.category_id.data, currency_code, exchange_rate, base_amount, form.notes.data)
        )
        
        AuditLogger.log('CREATE', 'transactions', record_id, None, 
            {'amount': form.amount.data, 'description': form.description.data},
            session.get('user_id'), get_client_ip())
        logger.info(f"Transaction {record_id} created by {session.get('username')}")
        
        flash('Transaction added successfully!', 'success')
        return redirect(url_for('transactions'))
    
    today = datetime.now().strftime('%Y-%m-%d')
    return render_template('add_transaction.html', form=form, today=today, base_currency=get_setting('base_currency', BASE_CURRENCY))

@app.route('/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_transaction(id):
    old_data = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (id,))
    if not old_data:
        flash('Transaction not found!', 'error')
        return redirect(url_for('transactions'))
    
    form = TransactionForm()
    populate_form_choices(form)
    
    if request.method == 'POST' and form.validate():
        base_currency = get_setting('base_currency', BASE_CURRENCY)
        currency_code = form.currency_code.data
        exchange_rate = form.exchange_rate.data if form.exchange_rate.data else 1.0
        base_amount = form.amount.data * exchange_rate if currency_code != base_currency else form.amount.data
        
        DatabaseManager.update(
            '''UPDATE transactions SET date=?, description=?, amount=?, category_id=?, 
               currency_code=?, exchange_rate=?, base_amount=?, notes=? WHERE id=?''',
            (form.date.data.isoformat(), form.description.data, form.amount.data,
             form.category_id.data, currency_code, exchange_rate, base_amount, form.notes.data, id)
        )
        
        AuditLogger.log('UPDATE', 'transactions', id, dict(old_data),
            {'amount': form.amount.data, 'description': form.description.data},
            session.get('user_id'), get_client_ip())
        logger.info(f"Transaction {id} updated by {session.get('username')}")
        
        flash('Transaction updated successfully!', 'success')
        return redirect(url_for('transactions'))
    
    if request.method == 'GET':
        form.date.data = datetime.strptime(old_data['date'], '%Y-%m-%d').date()
        form.description.data = old_data['description']
        raw_amount = old_data['amount'] or 0.0
        form.amount.data = int(raw_amount) if raw_amount == int(raw_amount) else raw_amount
        form.category_id.data = old_data['category_id']
        form.currency_code.data = old_data['currency_code']
        # Format exchange rate — remove trailing .0 if whole number
        raw_rate = old_data['exchange_rate'] or 1.0
        form.exchange_rate.data = int(raw_rate) if raw_rate == int(raw_rate) else raw_rate
        form.notes.data = old_data['notes']
    
    return render_template('edit_transaction.html', form=form, transaction=old_data, base_currency=get_setting('base_currency', BASE_CURRENCY))

@app.route('/copy/<int:id>', methods=['POST'])
@login_required
def copy_transaction(id):
    original = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (id,))
    if not original:
        flash('Transaction not found!', 'error')
        return redirect(url_for('transactions'))

    new_date = request.form.get('new_date')
    if not new_date:
        flash('Date is required to copy transaction.', 'error')
        return redirect(url_for('transactions'))

    new_id = DatabaseManager.insert(
        '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount, notes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
        (new_date, original['description'], original['amount'], original['category_id'],
         original['currency_code'], original['exchange_rate'], original['base_amount'], original['notes'])
    )

    AuditLogger.log('CREATE', 'transactions', new_id, None,
        {'copied_from': id, 'description': original['description']},
        session.get('user_id'), get_client_ip())
    logger.info(f"Transaction {id} copied to {new_id} by {session.get('username')}")

    flash(f'Transaction copied successfully to {new_date}!', 'success')
    return redirect(url_for('transactions'))


@app.route('/delete/<int:id>', methods=['POST'])
@login_required
def delete_transaction(id):
    old_data = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (id,))
    if old_data:
        DatabaseManager.delete('DELETE FROM transactions WHERE id = ?', (id,))
        AuditLogger.log('DELETE', 'transactions', id, dict(old_data), None, session.get('user_id'), get_client_ip())
        logger.info(f"Transaction {id} deleted by {session.get('username')}")
        flash('Transaction deleted successfully!', 'success')
    else:
        flash('Transaction not found!', 'error')
    return redirect(url_for('transactions'))

@app.route('/reports', methods=['GET', 'POST'])
@login_required
def reports():
    form = ReportFilterForm()
    form.category_id.choices = [(0, 'All Categories')] + get_categories_form_choices()
    
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    category_id = request.args.get('category_id', type=int)
    export_format = request.args.get('export_format', '')
    
    where_clause = ''
    params = []
    if start_date:
        where_clause += ' AND t.date >= ?'
        params.append(start_date)
    if end_date:
        where_clause += ' AND t.date <= ?'
        params.append(end_date)
    if category_id:
        where_clause += ' AND t.category_id = ?'
        params.append(category_id)
    
    total_income = DatabaseManager.fetch_one(
        '''SELECT SUM(COALESCE(base_amount, amount)) as total FROM transactions t 
            JOIN categories c ON t.category_id = c.id WHERE c.type = ? ''' + where_clause, 
        ['income'] + params
    )['total'] or 0
    
    total_expense = DatabaseManager.fetch_one(
        '''SELECT SUM(COALESCE(base_amount, amount)) as total FROM transactions t 
            JOIN categories c ON t.category_id = c.id WHERE c.type = ? ''' + where_clause,
        ['expense'] + params
    )['total'] or 0
    
    monthly_data = DatabaseManager.fetch_all(
        '''SELECT strftime('%Y-%m', date) as month,
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as income,
                  SUM(CASE WHEN c.type = ? THEN COALESCE(t.base_amount, t.amount) ELSE 0 END) as expense
           FROM transactions t JOIN categories c ON t.category_id = c.id
           WHERE 1=1 ''' + where_clause + ''' GROUP BY month ORDER BY month DESC''',
        ['income', 'expense'] + params
    )
    
    category_totals = DatabaseManager.fetch_all(
        f'''SELECT c.name, c.type, SUM(COALESCE(t.base_amount, t.amount)) as total
            FROM transactions t JOIN categories c ON t.category_id = c.id
            WHERE 1=1 {where_clause} GROUP BY c.id ORDER BY c.type, total DESC''',
        params
    )
    
    currency_summary = DatabaseManager.fetch_all(
        f'''SELECT currency_code, SUM(amount) as total, COUNT(*) as count
            FROM transactions t WHERE 1=1 {where_clause}
            GROUP BY currency_code ORDER BY total DESC''',
        params
    )
    
    base_currency = get_setting('base_currency', BASE_CURRENCY)
    gross_profit = total_income - total_expense

    # Auto-detect actual date range from filtered data
    date_range = DatabaseManager.fetch_one(
        f'''SELECT MIN(t.date) as min_date, MAX(t.date) as max_date
            FROM transactions t JOIN categories c ON t.category_id = c.id
            WHERE 1=1 {where_clause}''',
        params
    )
    actual_start = date_range['min_date'] if date_range else None
    actual_end   = date_range['max_date'] if date_range else None

    # Use filter values if provided, otherwise fall back to actual DB range
    display_start = start_date or actual_start
    display_end   = end_date   or actual_end
    
    if export_format:
        headers = ['Month/Category', 'Income', 'Expense', 'Net']
        data = []
        for m in monthly_data:
            net = float(m['income'] or 0) - float(m['expense'] or 0)
            data.append([m['month'], f"{m['income']:.2f}", f"{m['expense']:.2f}", f"{net:.2f}"])
        
        for cat in category_totals:
            data.append([f"{cat['name']} ({cat['type']})", f"{cat['total']:.2f}", '', f"{cat['total']:.2f}"])
        
        if export_format == 'csv':
            output = export_to_csv(data, headers)
            return send_file(io.BytesIO(output.encode()), mimetype='text/csv', as_attachment=True, download_name='report.csv')
        elif export_format == 'excel':
            output = export_to_excel(data, headers)
            return send_file(io.BytesIO(output), mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', as_attachment=True, download_name='report.xlsx')
        elif export_format == 'pdf':
            output = export_to_pdf(data, headers, 'Financial Report')
            return send_file(io.BytesIO(output), mimetype='application/pdf', as_attachment=True, download_name='report.pdf')
    
    return render_template('reports.html',
        total_income=total_income, total_expense=total_expense,
        gross_profit=gross_profit, monthly_data=monthly_data,
        category_totals=category_totals, currency_summary=currency_summary,
        base_currency=base_currency, form=form, presets=DateRangePicker.get_presets(),
        today=datetime.now().strftime('%Y-%m-%d'),
        display_start=display_start, display_end=display_end
    )

@app.route('/categories')
@login_required
def categories():
    form = CategoryForm()
    categories_list = get_categories()
    return render_template('categories.html', categories=categories_list, form=form)

@app.route('/add-category', methods=['POST'])
@login_required
def add_category():
    form = CategoryForm()
    if form.validate_on_submit():
        try:
            record_id = DatabaseManager.insert(
                'INSERT INTO categories (name, type) VALUES (?, ?)',
                (form.name.data, form.type.data)
            )
            AuditLogger.log('CREATE', 'categories', record_id, None, {'name': form.name.data, 'type': form.type.data}, session.get('user_id'), get_client_ip())
            logger.info(f"Category {form.name.data} created by {session.get('username')}")
            flash('Category added successfully!', 'success')
        except Exception as e:
            flash('Category already exists!', 'error')
    return redirect(url_for('settings', tab='categories'))

@app.route('/edit-category/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_category(id):
    category = DatabaseManager.fetch_one('SELECT * FROM categories WHERE id = ?', (id,))
    if not category:
        flash('Category not found!', 'error')
        return redirect(url_for('categories'))
    
    form = CategoryForm()
    if form.validate_on_submit():
        try:
            DatabaseManager.update('UPDATE categories SET name = ?, type = ? WHERE id = ?',
                (form.name.data, form.type.data, id))
            AuditLogger.log('UPDATE', 'categories', id, dict(category), {'name': form.name.data, 'type': form.type.data}, session.get('user_id'), get_client_ip())
            logger.info(f"Category {id} updated by {session.get('username')}")
            flash('Category updated successfully!', 'success')
        except Exception as e:
            flash('Category already exists!', 'error')
        return redirect(url_for('settings', tab='categories'))
    
    if request.method == 'GET':
        form.name.data = category['name']
        form.type.data = category['type']
    
    return render_template('edit_category.html', form=form, category=category)

@app.route('/delete-category/<int:id>', methods=['POST'])
@login_required
def delete_category(id):
    count = DatabaseManager.fetch_one('SELECT COUNT(*) as count FROM transactions WHERE category_id = ?', (id,))['count']
    if count > 0:
        flash(f'Cannot delete! {count} transaction(s) linked to this category.', 'error')
    else:
        DatabaseManager.delete('DELETE FROM categories WHERE id = ?', (id,))
        AuditLogger.log('DELETE', 'categories', id, None, None, session.get('user_id'), get_client_ip())
        logger.info(f"Category {id} deleted by {session.get('username')}")
        flash('Category deleted successfully!', 'success')
    return redirect(url_for('settings', tab='categories'))

@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    currencies = get_all_currencies()
    exchange_rates = DatabaseManager.fetch_all('SELECT * FROM exchange_rates ORDER BY effective_date DESC LIMIT 50')
    base_currency = get_setting('base_currency', BASE_CURRENCY)
    audit_logs = AuditLogger.get_logs(50)
    categories_list = get_categories()
    users_list = DatabaseManager.fetch_all('SELECT * FROM users ORDER BY created_at DESC')

    currency_form = CurrencyForm()
    populate_form_choices(currency_form)

    exchange_form = ExchangeRateForm()
    populate_form_choices(exchange_form)

    settings_form = SettingsForm()
    settings_form.base_currency.choices = get_currencies_form_choices()
    if request.method == 'GET':
        settings_form.base_currency.data = base_currency

    category_form = CategoryForm()

    active_tab = request.args.get('tab', 'currencies')
    import_form = ImportForm()
    populate_form_choices(import_form)
    import_categories = get_categories()
    import_today = datetime.now().strftime('%Y-%m-%d')
    
    if 'update_base_currency' in request.form:
        base_currency_val = request.form.get('base_currency')
        if base_currency_val:
            set_setting('base_currency', base_currency_val)
            logger.info(f"Base currency changed to {base_currency_val} by {session.get('username')}")
            flash('Base currency updated successfully!', 'success')
            return redirect(url_for('settings'))

    if 'update_date_format' in request.form:
        date_fmt = request.form.get('date_format', 'YYYY-MM-DD')
        if date_fmt in DATE_FORMATS or date_fmt == 'custom':
            custom_fmt = request.form.get('custom_date_format', '').strip()
            if date_fmt == 'custom' and custom_fmt:
                set_setting('date_format', custom_fmt)
            elif date_fmt != 'custom':
                set_setting('date_format', date_fmt)
            logger.info(f"Date format changed to {date_fmt} by {session.get('username')}")
            flash('Date format updated successfully!', 'success')
        return redirect(url_for('settings', tab='general'))

    if 'edit_exchange_rate' in request.form:
        rate_id = request.form.get('rate_id')
        from_cur = request.form.get('from_currency', '').upper().strip()
        to_cur = request.form.get('to_currency', '').upper().strip()
        rate_val = request.form.get('rate', '')
        eff_date = request.form.get('effective_date', '')
        if rate_id and from_cur and to_cur and rate_val and eff_date:
            try:
                DatabaseManager.update(
                    'UPDATE exchange_rates SET from_currency=?, to_currency=?, rate=?, effective_date=? WHERE id=?',
                    (from_cur, to_cur, float(rate_val), eff_date, int(rate_id))
                )
                AuditLogger.log('UPDATE', 'exchange_rates', int(rate_id), None,
                    {'from': from_cur, 'to': to_cur, 'rate': rate_val},
                    session.get('user_id'), get_client_ip())
                flash('Exchange rate updated successfully!', 'success')
            except Exception as e:
                flash(f'Error updating exchange rate: {str(e)}', 'error')
        return redirect(url_for('settings'))

    if 'add_exchange_rate' in request.form:
        from_cur = request.form.get('from_currency', '').upper().strip()
        to_cur = request.form.get('to_currency', '').upper().strip()
        rate_val = request.form.get('rate', '')
        eff_date = request.form.get('effective_date', '')
        if from_cur and to_cur and rate_val and eff_date:
            try:
                DatabaseManager.insert(
                    'INSERT INTO exchange_rates (from_currency, to_currency, rate, effective_date) VALUES (?, ?, ?, ?)',
                    (from_cur, to_cur, float(rate_val), eff_date)
                )
                AuditLogger.log('CREATE', 'exchange_rates', None, None,
                    {'from': from_cur, 'to': to_cur, 'rate': rate_val},
                    session.get('user_id'), get_client_ip())
                logger.info(f"Exchange rate added by {session.get('username')}")
                flash('Exchange rate added successfully!', 'success')
            except Exception as e:
                flash(f'Error adding exchange rate: {str(e)}', 'error')
        else:
            flash('All exchange rate fields are required.', 'error')
        return redirect(url_for('settings'))
    
    _, current_date_format = get_date_format()

    return render_template('settings.html',
        currencies=currencies, exchange_rates=exchange_rates,
        base_currency=base_currency, audit_logs=audit_logs,
        currency_form=currency_form, exchange_form=exchange_form,
        settings_form=settings_form, categories=categories_list,
        users=users_list, category_form=category_form,
        active_tab=active_tab, current_user_id=session.get('user_id'),
        import_form=import_form, import_categories=import_categories,
        import_today=import_today,
        date_format=current_date_format, date_formats=list(DATE_FORMATS.keys())
    )

@app.route('/add-currency', methods=['POST'])
@login_required
def add_currency():
    code = request.form.get('code', '').upper()
    name = request.form.get('name', '')
    symbol = request.form.get('symbol', '')
    decimal_places = int(request.form.get('decimal_places', 2))
    is_active = 1 if request.form.get('is_active') else 0
    
    if code and name and symbol:
        try:
            DatabaseManager.insert(
                'INSERT INTO currencies (code, name, symbol, decimal_places, is_active) VALUES (?, ?, ?, ?, ?)',
                (code, name, symbol, decimal_places, is_active)
            )
            AuditLogger.log('CREATE', 'currencies', None, None, {'code': code, 'name': name}, session.get('user_id'), get_client_ip())
            logger.info(f"Currency {code} created by {session.get('username')}")
            flash('Currency added successfully!', 'success')
        except Exception as e:
            flash('Currency code already exists!', 'error')
    else:
        flash('All fields are required!', 'error')
    return redirect(url_for('settings'))

@app.route('/toggle-currency/<int:id>')
@login_required
def toggle_currency(id):
    DatabaseManager.execute('UPDATE currencies SET is_active = NOT is_active WHERE id = ?', (id,))
    logger.info(f"Currency {id} toggled by {session.get('username')}")
    flash('Currency status updated!', 'success')
    return redirect(url_for('settings'))

@app.route('/edit-currency/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_currency(id):
    currency = DatabaseManager.fetch_one('SELECT * FROM currencies WHERE id = ?', (id,))
    if not currency:
        flash('Currency not found!', 'error')
        return redirect(url_for('settings'))
    
    if request.method == 'POST':
        code = request.form.get('code', '').upper()
        name = request.form.get('name', '')
        symbol = request.form.get('symbol', '')
        decimal_places = int(request.form.get('decimal_places', 2))
        is_active = 1 if request.form.get('is_active') else 0
        
        DatabaseManager.update('UPDATE currencies SET code = ?, name = ?, symbol = ?, decimal_places = ?, is_active = ? WHERE id = ?',
            (code, name, symbol, decimal_places, is_active, id))
        AuditLogger.log('UPDATE', 'currencies', id, dict(currency), {'code': code, 'decimal_places': decimal_places}, session.get('user_id'), get_client_ip())
        logger.info(f"Currency {id} updated by {session.get('username')}")
        flash('Currency updated successfully!', 'success')
        return redirect(url_for('settings'))
    
    return render_template('edit_currency.html', currency=currency)

@app.route('/delete-currency/<int:id>', methods=['POST'])
@login_required
def delete_currency(id):
    count = DatabaseManager.fetch_one(
        'SELECT COUNT(*) as count FROM transactions WHERE currency_code = (SELECT code FROM currencies WHERE id = ?)', (id,)
    )['count']
    if count > 0:
        flash(f'Cannot delete! {count} transaction(s) using this currency.', 'error')
    else:
        DatabaseManager.delete('DELETE FROM currencies WHERE id = ?', (id,))
        AuditLogger.log('DELETE', 'currencies', id, None, None, session.get('user_id'), get_client_ip())
        logger.info(f"Currency {id} deleted by {session.get('username')}")
        flash('Currency deleted successfully!', 'success')
    return redirect(url_for('settings'))

@app.route('/delete-exchange-rate/<int:id>', methods=['POST'])
@login_required
def delete_exchange_rate(id):
    DatabaseManager.delete('DELETE FROM exchange_rates WHERE id = ?', (id,))
    AuditLogger.log('DELETE', 'exchange_rates', id, None, None, session.get('user_id'), get_client_ip())
    logger.info(f"Exchange rate {id} deleted by {session.get('username')}")
    flash('Exchange rate deleted successfully!', 'success')
    return redirect(url_for('settings'))

@app.route('/backup/restore', methods=['POST'])
@login_required
@admin_required
def backup_restore():
    db_file = request.files.get('db_file')
    if not db_file or not db_file.filename.endswith('.db'):
        flash('Please upload a valid .db file.', 'error')
        return redirect(url_for('settings', tab='backup'))
    db_path = os.environ.get('DATABASE', 'LoThone.db')
    tmp_path = db_path + '.tmp_restore'
    try:
        db_file.save(tmp_path)
        import sqlite3 as _sqlite3
        # Validate uploaded file
        src_conn = _sqlite3.connect(tmp_path)
        result = src_conn.execute('PRAGMA integrity_check').fetchone()
        if result[0] != 'ok':
            src_conn.close()
            os.remove(tmp_path)
            flash(f'Restore aborted: uploaded database failed integrity check ({result[0]}).', 'error')
            return redirect(url_for('settings', tab='backup'))
        # Backup current DB before overwriting
        if os.path.exists(db_path):
            import shutil
            shutil.copy2(db_path, db_path + '.pre_restore_bak')
        # Use SQLite backup API to overwrite the live DB in-place.
        # This avoids any file rename/replace, so Windows file locks are not an issue.
        from database import get_db
        with get_db() as live_conn:
            src_conn.backup(live_conn)
        src_conn.close()
        os.remove(tmp_path)
        logger.info(f"Database restored by {session.get('username')}")
        flash('Database restored successfully. Please restart the app if needed.', 'success')
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        flash(f'Restore failed: {str(e)}', 'error')
    return redirect(url_for('settings', tab='backup'))


@app.route('/backup/download')
@login_required
@admin_required
def backup_download():
    db_path = os.environ.get('DATABASE', 'LoThone.db')
    transactions = DatabaseManager.fetch_all(
        '''SELECT t.*, c.name as category_name, c.type as category_type
           FROM transactions t
           LEFT JOIN categories c ON t.category_id = c.id
           ORDER BY t.date DESC'''
    )
    categories = DatabaseManager.fetch_all('SELECT * FROM categories ORDER BY name')

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Database file
        if os.path.exists(db_path):
            zf.write(db_path, 'LoThone.db')

        # Transactions CSV
        import csv as csv_lib
        tx_buf = io.StringIO()
        tx_writer = csv_lib.writer(tx_buf)
        tx_writer.writerow(['id', 'date', 'description', 'amount', 'type', 'category', 'currency', 'exchange_rate', 'notes'])
        for t in transactions:
            tx_writer.writerow([t['id'], t['date'], t['description'], t['amount'],
                                 t['category_type'] if t['category_type'] else '',
                                 t['category_name'] if t['category_name'] else '',
                                 t['currency_code'] if t['currency_code'] else '',
                                 t['exchange_rate'] if t['exchange_rate'] else 1,
                                 t['notes'] if t['notes'] else ''])
        zf.writestr('transactions.csv', tx_buf.getvalue())

        # Categories CSV
        cat_buf = io.StringIO()
        cat_writer = csv_lib.writer(cat_buf)
        cat_writer.writerow(['id', 'name', 'type'])
        for c in categories:
            cat_writer.writerow([c['id'], c['name'], c['type']])
        zf.writestr('categories.csv', cat_buf.getvalue())

    zip_buffer.seek(0)
    filename = f"LoThone_backup_{datetime.now().strftime('%Y-%m-%d')}.zip"
    logger.info(f"Backup downloaded by {session.get('username')}")
    return send_file(zip_buffer, mimetype='application/zip', as_attachment=True, download_name=filename)


@app.route('/import/template')
@login_required
def import_template():
    py_fmt, _ = get_date_format()
    import csv as csv_lib
    output = io.StringIO()
    writer = csv_lib.writer(output)
    writer.writerow(['date', 'description', 'amount', 'category', 'currency', 'exchange_rate', 'notes'])
    d1 = datetime(2026, 1, 1).strftime(py_fmt)
    d2 = datetime(2026, 1, 5).strftime(py_fmt)
    d3 = datetime(2026, 1, 10).strftime(py_fmt)
    writer.writerow([d1, 'Sample Revenue', '100000', 'Revenue 1', 'MMK', '1', 'January sales'])
    writer.writerow([d2, 'Staff Salary', '50000', 'Salary', 'MMK', '1', 'Monthly salary'])
    writer.writerow([d3, 'Coding Tools', '73000', 'Coding Tools', 'MMK', '1', 'Subscription'])
    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode('utf-8-sig')),
        mimetype='text/csv',
        as_attachment=True,
        download_name='import_template.csv'
    )


@app.route('/import/csv-template')
@login_required
def download_csv_template():
    categories = get_categories()
    base_currency = get_setting('base_currency', BASE_CURRENCY)
    py_fmt, _ = get_date_format()
    import csv as csv_lib
    output = io.StringIO()
    writer = csv_lib.writer(output)
    writer.writerow(['date', 'description', 'amount', 'category', 'currency', 'exchange_rate', 'notes'])
    today = datetime.now().strftime(py_fmt)
    cat_name = categories[0]['name'] if categories else 'Revenue'
    writer.writerow([today, 'Example Transaction', '100000', cat_name, base_currency, '1', 'Sample note'])
    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=import_template.csv'}
    )

@app.route('/import/create-categories', methods=['POST'])
@login_required
def create_import_categories():
    cat_names = request.form.getlist('cat_name')
    created = []
    for name in cat_names:
        cat_type = request.form.get(f'type_{name}', '').strip()
        if not name or cat_type not in ('income', 'expense'):
            continue
        existing = DatabaseManager.fetch_one('SELECT id FROM categories WHERE LOWER(name) = LOWER(?)', (name,))
        if not existing:
            DatabaseManager.insert('INSERT INTO categories (name, type) VALUES (?, ?)', (name, cat_type))
            AuditLogger.log('CREATE', 'categories', None, None, {'name': name, 'type': cat_type}, session.get('user_id'), get_client_ip())
            created.append(name)

    if created:
        flash(f"Created {len(created)} categor{'y' if len(created)==1 else 'ies'}: {', '.join(created)}", 'success')

    # Reprocess session records with newly created categories
    base_currency = get_setting('base_currency', BASE_CURRENCY)
    raw_rows = session.pop('import_raw_rows', None)
    if raw_rows is None:
        flash('Please re-upload your CSV to re-validate.', 'warning')
        return redirect(url_for('import_data'))

    records = []
    skipped_rows = []
    missing_categories = set()
    row_num = 0

    for row in raw_rows:
        row_num += 1
        date = row.get('date', '')
        description = row.get('description', '')
        amount_str = row.get('amount', '0').strip()
        category_name = row.get('category', '')
        notes = row.get('notes', '')
        currency_code = (row.get('currency', base_currency) or base_currency).upper()
        rate_str = row.get('exchange_rate', '1').strip()

        if not date or not description or not amount_str:
            skipped_rows.append({'row': row_num, 'reason': 'Missing required fields', 'data': f"{date} | {description}", 'status': 'fail'})
            continue
        try:
            amount = float(amount_str.replace(',', '').replace(' ', ''))
        except:
            skipped_rows.append({'row': row_num, 'reason': f"Invalid amount: {amount_str}", 'data': description, 'status': 'fail'})
            continue
        try:
            exchange_rate = float(rate_str) if rate_str else 1.0
        except:
            exchange_rate = 1.0
        try:
            parsed_date = parse_date_input(date)
        except ValueError:
            skipped_rows.append({'row': row_num, 'reason': f"Invalid date: {date}", 'data': description, 'status': 'fail'})
            continue

        cat_result = DatabaseManager.fetch_one('SELECT id FROM categories WHERE LOWER(name) = LOWER(?)', (category_name,))
        if not cat_result:
            missing_categories.add(category_name)
            skipped_rows.append({'row': row_num, 'reason': f"Category not found: '{category_name}'", 'data': description, 'status': 'fail'})
            continue

        base_amount = amount * exchange_rate if currency_code != base_currency else amount
        records.append([parsed_date, description, amount, cat_result['id'], currency_code, exchange_rate, base_amount, notes])
        skipped_rows.append({'row': row_num, 'reason': '', 'data': description, 'status': 'pass'})

    session['import_records'] = records
    session['import_raw_rows'] = raw_rows

    form = ImportForm()
    populate_form_choices(form)
    categories = get_categories()
    today = datetime.now().strftime('%Y-%m-%d')

    return render_template('import.html',
        form=form, categories=categories,
        base_currency=base_currency, today=today,
        validation_done=True,
        valid_count=len(records),
        skipped_rows=skipped_rows,
        missing_categories=sorted(missing_categories)
    )


@app.route('/import', methods=['GET', 'POST'])
@login_required
def import_data():
    form = ImportForm()
    populate_form_choices(form)
    categories = get_categories()
    today = datetime.now().strftime('%Y-%m-%d')

    # Step 2: confirmed import from session
    if request.method == 'POST' and request.form.get('confirm_import'):
        records = session.pop('import_records', None)
        if not records:
            flash('Session expired. Please upload again.', 'error')
            return redirect(url_for('import_data'))

        try:
            with get_db() as conn:
                cursor = conn.cursor()
                cursor.executemany(
                    'INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    [tuple(r) for r in records]
                )
                conn.commit()
            AuditLogger.log('BULK_CREATE', 'transactions', None, None, {'count': len(records)}, session.get('user_id'), get_client_ip())
            logger.info(f"Bulk import of {len(records)} transactions by {session.get('username')}")
            flash(f'Successfully imported {len(records)} transactions!', 'success')
        except Exception as e:
            logger.error(f"Import failed: {e}")
            flash(f'Import failed: {str(e)}', 'error')
        return redirect(url_for('transactions'))

    if form.validate_on_submit():
        import_type = form.import_type.data

        if import_type == 'csv' and 'file' in request.files:
            file = request.files['file']
            if file and file.filename.endswith('.csv'):
                import csv as csv_lib
                stream = io.StringIO(file.stream.read().decode('UTF8'))
                reader = csv_lib.DictReader(stream)
                base_currency = get_setting('base_currency', BASE_CURRENCY)

                records = []
                skipped_rows = []
                missing_categories = set()
                row_num = 1
                raw_rows = []

                for row in reader:
                    row_num += 1
                    raw_rows.append(dict(row))
                    date = sanitize_input(row.get('date', ''))
                    description = sanitize_input(row.get('description', ''))
                    amount_str = row.get('amount', '0').strip()
                    category_name = sanitize_input(row.get('category', ''))
                    notes = sanitize_input(row.get('notes', ''))
                    currency_code = sanitize_input(row.get('currency', base_currency)).upper() or base_currency
                    rate_str = row.get('exchange_rate', '1').strip()

                    if not date or not description or not amount_str:
                        skipped_rows.append({'row': row_num, 'reason': 'Missing required fields', 'data': f"{date} | {description} | {amount_str}", 'status': 'fail'})
                        continue
                    try:
                        amount = float(amount_str.replace(',', '').replace(' ', ''))
                    except:
                        skipped_rows.append({'row': row_num, 'reason': f"Invalid amount: {amount_str}", 'data': description, 'status': 'fail'})
                        continue

                    try:
                        exchange_rate = float(rate_str) if rate_str else 1.0
                    except:
                        exchange_rate = 1.0

                    try:
                        parsed_date = parse_date_input(date)
                    except ValueError:
                        skipped_rows.append({'row': row_num, 'reason': f"Invalid date: {date}", 'data': description, 'status': 'fail'})
                        continue

                    cat_result = DatabaseManager.fetch_one('SELECT id FROM categories WHERE LOWER(name) = LOWER(?)', (category_name,))
                    if not cat_result:
                        missing_categories.add(category_name)
                        skipped_rows.append({'row': row_num, 'reason': f"Category not found: '{category_name}'", 'data': description, 'status': 'fail'})
                        continue

                    base_amount = amount * exchange_rate if currency_code != base_currency else amount
                    records.append([parsed_date, description, amount, cat_result['id'], currency_code, exchange_rate, base_amount, notes])
                    skipped_rows.append({'row': row_num, 'reason': '', 'data': description, 'date': date, 'amount': amount_str, 'category': category_name, 'status': 'pass'})

                # If there are valid records, show validation summary before importing
                if records or skipped_rows:
                    session['import_records'] = records
                    session['import_raw_rows'] = raw_rows
                    return render_template('import.html',
                        form=form, categories=categories,
                        base_currency=base_currency, today=today,
                        validation_done=True,
                        valid_count=len(records),
                        skipped_rows=skipped_rows,
                        missing_categories=sorted(missing_categories)
                    )
                else:
                    flash('No valid rows found in CSV.', 'error')
            else:
                flash('Please upload a valid CSV file!', 'error')

    return render_template('import.html', form=form, categories=categories, base_currency=get_setting('base_currency', BASE_CURRENCY), today=today)

@app.route('/api/transactions')
@login_required
def api_transactions():
    limit = request.args.get('limit', 10, type=int)
    transactions = DatabaseManager.fetch_all(
        '''SELECT t.*, c.name as category_name, c.type
           FROM transactions t JOIN categories c ON t.category_id = c.id
           ORDER BY t.date DESC, t.id DESC LIMIT ?''',
        (limit,)
    )
    return jsonify([dict(t) for t in transactions])

@app.route('/api/categories')
@login_required
def api_categories():
    categories = get_categories()
    return jsonify([dict(c) for c in categories])

@app.route('/api/currency-decimals')
@login_required
def api_currency_decimals():
    currencies = get_all_currencies()
    return jsonify({c['code']: c['decimal_places'] for c in currencies})

@app.route('/api/exchange-rate')
@login_required
def api_exchange_rate():
    from_cur = request.args.get('from', '')
    to_cur = request.args.get('to', '')
    rate = get_exchange_rate(from_cur, to_cur)
    return jsonify({'rate': rate})

if __name__ == '__main__':
    init_db()
    logger.info("Starting LoThone Application")
    app.run(debug=os.environ.get('FLASK_ENV') != 'production', host='0.0.0.0', port=5000)
