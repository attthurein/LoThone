import os
import sys
import unittest
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ['DATABASE'] = ':memory:'
os.environ['SECRET_KEY'] = 'test-secret-key'
os.environ['BASE_CURRENCY'] = 'MMK'

from app import app
from database import DatabaseManager, init_db, AuditLogger, _local

def _reset_db_connection():
    """Force a new DB connection for the current thread (used in tests)."""
    if hasattr(_local, 'connection'):
        try:
            _local.connection.close()
        except Exception:
            pass
        del _local.connection

class TestApp(unittest.TestCase):
    def setUp(self):
        self.app = app
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False
        self.client = self.app.test_client()
        init_db()
        
    def tearDown(self):
        pass

    def test_index_redirects_to_login(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)

    def test_login_page_loads(self):
        response = self.client.get('/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Login', response.data)

    def test_dashboard_requires_login(self):
        response = self.client.get('/dashboard')
        self.assertEqual(response.status_code, 302)

    def test_transactions_requires_login(self):
        response = self.client.get('/transactions')
        self.assertEqual(response.status_code, 302)

    def test_categories_requires_login(self):
        response = self.client.get('/categories')
        self.assertEqual(response.status_code, 302)

    def test_reports_requires_login(self):
        response = self.client.get('/reports')
        self.assertEqual(response.status_code, 302)

    def test_settings_requires_login(self):
        response = self.client.get('/settings')
        self.assertEqual(response.status_code, 302)

    def test_import_requires_login(self):
        response = self.client.get('/import')
        self.assertEqual(response.status_code, 302)


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix='.db')
        os.environ['DATABASE'] = self.db_path
        _reset_db_connection()  # Force new connection pointing to temp file
        
    def tearDown(self):
        _reset_db_connection()
        os.close(self.db_fd)
        os.unlink(self.db_path)

    def test_init_db_creates_tables(self):
        init_db()
        tables = DatabaseManager.fetch_all(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        table_names = [t['name'] for t in tables]
        self.assertIn('categories', table_names)
        self.assertIn('transactions', table_names)
        self.assertIn('currencies', table_names)
        self.assertIn('settings', table_names)
        self.assertIn('users', table_names)
        self.assertIn('audit_log', table_names)

    def test_default_categories_created(self):
        init_db()
        categories = DatabaseManager.fetch_all('SELECT * FROM categories')
        self.assertGreater(len(categories), 0)

    def test_default_currencies_created(self):
        init_db()
        currencies = DatabaseManager.fetch_all('SELECT * FROM currencies')
        self.assertGreater(len(currencies), 0)

    def test_insert_and_fetch_transaction(self):
        init_db()
        category = DatabaseManager.fetch_one('SELECT id FROM categories LIMIT 1')
        
        record_id = DatabaseManager.insert(
            '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            ('2026-01-01', 'Test Transaction', 1000.0, category['id'], 'MMK', 1.0, 1000.0)
        )
        
        transaction = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (record_id,))
        self.assertIsNotNone(transaction)
        self.assertEqual(transaction['description'], 'Test Transaction')

    def test_update_transaction(self):
        init_db()
        category = DatabaseManager.fetch_one('SELECT id FROM categories LIMIT 1')
        
        record_id = DatabaseManager.insert(
            '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            ('2026-01-01', 'Original', 1000.0, category['id'], 'MMK', 1.0, 1000.0)
        )
        
        DatabaseManager.update(
            'UPDATE transactions SET description = ? WHERE id = ?',
            ('Updated', record_id)
        )
        
        transaction = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (record_id,))
        self.assertEqual(transaction['description'], 'Updated')

    def test_delete_transaction(self):
        init_db()
        category = DatabaseManager.fetch_one('SELECT id FROM categories LIMIT 1')
        
        record_id = DatabaseManager.insert(
            '''INSERT INTO transactions (date, description, amount, category_id, currency_code, exchange_rate, base_amount)
               VALUES (?, ?, ?, ?, ?, ?, ?)''',
            ('2026-01-01', 'To Delete', 1000.0, category['id'], 'MMK', 1.0, 1000.0)
        )
        
        DatabaseManager.delete('DELETE FROM transactions WHERE id = ?', (record_id,))
        transaction = DatabaseManager.fetch_one('SELECT * FROM transactions WHERE id = ?', (record_id,))
        self.assertIsNone(transaction)

    def test_settings_crud(self):
        init_db()
        DatabaseManager.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', ('test_key', 'test_value'))
        
        setting = DatabaseManager.fetch_one('SELECT * FROM settings WHERE key = ?', ('test_key',))
        self.assertEqual(setting['value'], 'test_value')
        
        DatabaseManager.update('UPDATE settings SET value = ? WHERE key = ?', ('new_value', 'test_key'))
        setting = DatabaseManager.fetch_one('SELECT * FROM settings WHERE key = ?', ('test_key',))
        self.assertEqual(setting['value'], 'new_value')

    def test_audit_log_creation(self):
        init_db()
        from database import AuditLogger
        AuditLogger.log('TEST', 'test_table', 1, {'old': 'data'}, {'new': 'data'}, 1, '127.0.0.1')
        
        logs = AuditLogger.get_logs(1)
        self.assertGreater(len(logs), 0)

    def test_admin_password_uses_werkzeug(self):
        init_db()
        from werkzeug.security import check_password_hash
        admin = DatabaseManager.fetch_one('SELECT password_hash FROM users WHERE username = ?', ('admin',))
        self.assertIsNotNone(admin)
        # Password is randomly generated — just verify it's a valid Werkzeug hash format
        self.assertTrue(admin['password_hash'].startswith(('pbkdf2:', 'scrypt:')))

    def test_admin_has_is_admin_flag(self):
        init_db()
        admin = DatabaseManager.fetch_one('SELECT is_admin FROM users WHERE username = ?', ('admin',))
        self.assertIsNotNone(admin)
        self.assertEqual(admin['is_admin'], 1)


class TestForms(unittest.TestCase):
    def setUp(self):
        self.app = app
        self.app.config['TESTING'] = True
        self.app.config['WTF_CSRF_ENABLED'] = False

    def test_transaction_form_validation(self):
        from forms import TransactionForm
        
        with self.app.app_context():
            form = TransactionForm()
            # Populate choices to avoid TypeError
            form.category_id.choices = [(1, 'Test Category')]
            form.currency_code.choices = [('MMK', 'MMK - Myanmar Kyat')]
            
            form.date.data = '2026-01-01'
            form.description.data = 'Test'
            form.amount.data = -100  # Negative amount should fail validation
            form.category_id.data = 1
            form.currency_code.data = 'MMK'
            
            self.assertFalse(form.validate())
            self.assertIn('amount', form.errors)


class TestUtils(unittest.TestCase):
    def setUp(self):
        self.app = app
        self.app.config['TESTING'] = True

    def test_sanitize_input(self):
        from utils import sanitize_input
        
        # sanitize_input strips whitespace only; Jinja2 handles HTML escaping at render time
        self.assertEqual(sanitize_input('  normal text  '), 'normal text')
        self.assertEqual(sanitize_input(None), '')
        self.assertEqual(sanitize_input('<script>alert(1)</script>'), '<script>alert(1)</script>')

    def test_calculate_pagination(self):
        from utils import calculate_pagination
        
        result = calculate_pagination(100, 1, 10)
        self.assertEqual(result['total_pages'], 10)
        self.assertFalse(result['has_prev'])
        self.assertTrue(result['has_next'])
        
        result = calculate_pagination(100, 10, 10)
        self.assertTrue(result['has_prev'])
        self.assertFalse(result['has_next'])


if __name__ == '__main__':
    unittest.main()
