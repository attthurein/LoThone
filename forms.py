from flask_wtf import FlaskForm
from wtforms import StringField, FloatField, SelectField, TextAreaField, DateField, PasswordField, IntegerField
from wtforms.validators import DataRequired, Length, NumberRange, Optional, Email, ValidationError, EqualTo
import re

class CleanFloatField(FloatField):
    """FloatField that renders without trailing .0 for whole numbers."""
    def _value(self):
        if self.data is None:
            return ''
        if isinstance(self.data, float) and self.data == int(self.data):
            return str(int(self.data))
        return str(self.data)

class TransactionForm(FlaskForm):
    date = DateField('Date', validators=[DataRequired(message='Date is required')])
    description = StringField('Description', validators=[
        DataRequired(message='Description is required'),
        Length(min=1, max=255, message='Description must be 1-255 characters')
    ])
    amount = CleanFloatField('Amount', validators=[
        DataRequired(message='Amount is required'),
        NumberRange(min=0.01, message='Amount must be positive')
    ])
    category_id = SelectField('Category', coerce=int, validators=[DataRequired(message='Category is required')])
    currency_code = SelectField('Currency', coerce=str, validators=[DataRequired()])
    exchange_rate = CleanFloatField('Exchange Rate', validators=[
        Optional(),
        NumberRange(min=0.0001, message='Exchange rate must be positive')
    ], default=1)
    notes = TextAreaField('Notes', validators=[Optional(), Length(max=1000)])

    def validate_description(self, field):
        if field.data:
            field.data = field.data.strip()

class CategoryForm(FlaskForm):
    name = StringField('Name', validators=[
        DataRequired(message='Category name is required'),
        Length(min=1, max=100, message='Name must be 1-100 characters')
    ])
    type = SelectField('Type', choices=[('income', 'Income'), ('expense', 'Expense')], validators=[DataRequired()])

    def validate_name(self, field):
        if field.data:
            field.data = field.data.strip()
            if not re.match(r'^[\w\s\-]+$', field.data):
                raise ValidationError('Name can only contain letters, numbers, spaces, and hyphens')

class CurrencyForm(FlaskForm):
    code = StringField('Code', validators=[
        DataRequired(message='Currency code is required'),
        Length(min=2, max=5, message='Code must be 2-5 characters'),
    ])
    name = StringField('Name', validators=[
        DataRequired(message='Currency name is required'),
        Length(min=2, max=50, message='Name must be 2-50 characters')
    ])
    symbol = StringField('Symbol', validators=[
        DataRequired(message='Symbol is required'),
        Length(min=1, max=10, message='Symbol must be 1-10 characters')
    ])

    def validate_code(self, field):
        if field.data:
            field.data = field.data.upper().strip()
            if not re.match(r'^[A-Z]{2,5}$', field.data):
                raise ValidationError('Code must be 2-5 uppercase letters')

class ExchangeRateForm(FlaskForm):
    from_currency = SelectField('From Currency', coerce=str, validators=[DataRequired()])
    to_currency = SelectField('To Currency', coerce=str, validators=[DataRequired()])
    rate = FloatField('Rate', validators=[
        DataRequired(message='Rate is required'),
        NumberRange(min=0.0001, message='Rate must be positive')
    ])
    effective_date = DateField('Effective Date', validators=[DataRequired(message='Date is required')])

class SettingsForm(FlaskForm):
    base_currency = SelectField('Base Currency', coerce=str, validators=[DataRequired()])

class ImportForm(FlaskForm):
    import_type = SelectField('Import Type', choices=[('csv', 'CSV File'), ('manual', 'Manual Entry')], validators=[DataRequired()])
    file = StringField('File', validators=[Optional()])
    import_currency = SelectField('Currency', coerce=str, validators=[Optional()])
    import_exchange_rate = FloatField('Exchange Rate', validators=[Optional()], default=1.0)

class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(message='Username is required')])
    password = PasswordField('Password', validators=[DataRequired(message='Password is required')])

class UserForm(FlaskForm):
    username = StringField('Username', validators=[
        DataRequired(message='Username is required'),
        Length(min=3, max=50, message='Username must be 3-50 characters')
    ])
    email = StringField('Email', validators=[Optional(), Email(message='Invalid email address')])
    password = PasswordField('Password', validators=[
        Optional(),
        Length(min=8, message='Password must be at least 8 characters')
    ])
    confirm_password = PasswordField('Confirm Password', validators=[
        Optional(),
        EqualTo('password', message='Passwords must match')
    ])
    is_active = SelectField('Status', coerce=int, choices=[(1, 'Active'), (0, 'Inactive')])
    is_admin = SelectField('Role', coerce=int, choices=[(0, 'User'), (1, 'Admin')])

class ReportFilterForm(FlaskForm):
    start_date = DateField('Start Date', validators=[Optional()])
    end_date = DateField('End Date', validators=[Optional()])
    category_id = SelectField('Category', coerce=int, validators=[Optional()])
    export_format = SelectField('Export Format', choices=[
        ('', 'Screen'),
        ('csv', 'CSV'),
        ('excel', 'Excel'),
        ('pdf', 'PDF')
    ], validators=[Optional()])

class PaginationForm(FlaskForm):
    page = IntegerField('Page', validators=[Optional()], default=1)
    per_page = SelectField('Per Page', coerce=int, choices=[(10, '10'), (25, '25'), (50, '50'), (100, '100')], default=25)
