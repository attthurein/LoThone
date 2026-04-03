import os
import io
import csv
import logging
from datetime import datetime, timedelta
from functools import wraps
from flask import request, session, redirect, url_for, flash

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('LoThone.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def get_setting(key, default=''):
    from database import DatabaseManager
    result = DatabaseManager.fetch_one('SELECT value FROM settings WHERE key = ?', (key,))
    return result['value'] if result else default

def set_setting(key, value):
    from database import DatabaseManager
    DatabaseManager.execute(
        'INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)',
        (key, value)
    )

def get_currencies(include_inactive=False):
    from database import DatabaseManager
    query = 'SELECT * FROM currencies'
    if not include_inactive:
        query += ' WHERE is_active = 1'
    query += ' ORDER BY code'
    return DatabaseManager.fetch_all(query)

def get_all_currencies():
    return get_currencies(include_inactive=True)

def get_categories():
    from database import DatabaseManager
    return DatabaseManager.fetch_all('SELECT * FROM categories ORDER BY type, name')

def get_exchange_rate(from_currency, to_currency):
    if from_currency == to_currency:
        return 1.0
    from database import DatabaseManager
    result = DatabaseManager.fetch_one(
        '''SELECT rate FROM exchange_rates 
           WHERE from_currency = ? AND to_currency = ? 
           ORDER BY effective_date DESC LIMIT 1''',
        (from_currency, to_currency)
    )
    return result['rate'] if result else 1.0

def get_currency_symbol(code):
    from database import DatabaseManager
    result = DatabaseManager.fetch_one('SELECT symbol FROM currencies WHERE code = ?', (code,))
    return result['symbol'] if result else code

DATE_FORMATS = {
    'YYYY-MM-DD': '%Y-%m-%d',
    'DD/MM/YYYY': '%d/%m/%Y',
    'MM/DD/YYYY': '%m/%d/%Y',
    'YYYY-DD-MM': '%Y-%d-%m',
    'DD-MM-YYYY': '%d-%m-%Y',
    'MM-DD-YYYY': '%m-%d-%Y',
    'DD/MM/YY':   '%d/%m/%y',
    'DD-MM-YY':   '%d-%m-%y',
    'MM/DD/YY':   '%m/%d/%y',
    'MM-DD-YY':   '%m-%d-%y',
    'DD/MMM/YY':  '%d/%b/%y',
    'DD-MMM-YY':  '%d-%b-%y',
    'DD/MMM/YYYY': '%d/%b/%Y',
    'DD-MMM-YYYY': '%d-%b-%Y',
}

def get_date_format():
    fmt = get_setting('date_format', 'YYYY-MM-DD')
    return DATE_FORMATS.get(fmt, '%Y-%m-%d'), fmt

def format_date(date_str):
    """Format a YYYY-MM-DD string to the configured display format."""
    if not date_str:
        return ''
    py_fmt, _ = get_date_format()
    try:
        return datetime.strptime(str(date_str)[:10], '%Y-%m-%d').strftime(py_fmt)
    except (ValueError, TypeError):
        return date_str

def parse_date_input(date_str):
    """Parse a date string in any known format, return YYYY-MM-DD or raise ValueError."""
    if not date_str:
        raise ValueError('Empty date')
    date_str = date_str.strip()
    # Try ISO first
    for fmt in ['%Y-%m-%d'] + list(DATE_FORMATS.values()):
        try:
            return datetime.strptime(date_str, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date format: {date_str}")

def format_currency(amount, currency_code='MMK'):
    symbol = get_currency_symbol(currency_code)
    return f"{symbol} {amount:,.2f}"

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to access this page.', 'error')
            return redirect(url_for('login', next=request.path))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to access this page.', 'error')
            return redirect(url_for('login', next=request.path))
        if not session.get('is_admin', False):
            flash('Admin access required.', 'error')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function

def get_client_ip():
    if request.headers.get('X-Forwarded-For'):
        return request.headers.get('X-Forwarded-For').split(',')[0].strip()
    return request.remote_addr

def export_to_csv(data, headers, filename='export.csv'):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in data:
        writer.writerow(row)
    output.seek(0)
    return output.getvalue()

def export_to_excel(data, headers, filename='export.xlsx'):
    import pandas as pd
    df = pd.DataFrame(data, columns=headers)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Report')
    output.seek(0)
    return output.getvalue()

def export_to_pdf(data, headers, title='Report'):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT

    # Brand colors
    PRIMARY     = colors.HexColor('#1a73e8')
    PRIMARY_DK  = colors.HexColor('#1557b0')
    SUCCESS     = colors.HexColor('#0d9f4c')
    DANGER      = colors.HexColor('#d93025')
    GRAY_900    = colors.HexColor('#202124')
    GRAY_700    = colors.HexColor('#5f6368')
    GRAY_500    = colors.HexColor('#9aa0a6')
    GRAY_300    = colors.HexColor('#dadce0')
    GRAY_100    = colors.HexColor('#f1f3f4')
    WHITE       = colors.white

    buffer = io.BytesIO()
    page_w, page_h = A4
    margin = 1.8 * cm

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=margin, rightMargin=margin,
        topMargin=margin, bottomMargin=margin,
        title=title
    )

    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'ReportTitle',
        fontName='Helvetica-Bold',
        fontSize=20,
        textColor=GRAY_900,
        spaceAfter=4,
        leading=24,
    )
    style_subtitle = ParagraphStyle(
        'ReportSubtitle',
        fontName='Helvetica',
        fontSize=9,
        textColor=GRAY_500,
        spaceAfter=0,
    )
    style_section = ParagraphStyle(
        'SectionHeader',
        fontName='Helvetica-Bold',
        fontSize=10,
        textColor=GRAY_700,
        spaceBefore=14,
        spaceAfter=6,
        textTransform='uppercase',
    )

    elements = []

    # ── Header block ──
    elements.append(Paragraph(title, style_title))
    elements.append(Paragraph(
        f"Generated: {datetime.now().strftime('%d %b %Y, %H:%M')}",
        style_subtitle
    ))
    elements.append(Spacer(1, 8))
    elements.append(HRFlowable(
        width='100%', thickness=2,
        color=PRIMARY, spaceAfter=16
    ))

    # ── Determine usable width ──
    usable_w = page_w - 2 * margin
    n_cols = len(headers)

    # Auto column widths: first col wider, rest equal
    if n_cols >= 4:
        col_widths = [usable_w * 0.28] + [usable_w * 0.72 / (n_cols - 1)] * (n_cols - 1)
    elif n_cols == 3:
        col_widths = [usable_w * 0.35, usable_w * 0.35, usable_w * 0.30]
    else:
        col_widths = [usable_w / n_cols] * n_cols

    # ── Build table data ──
    table_data = [headers]
    for row in data:
        table_data.append([str(cell) if cell is not None else '' for cell in row])

    # Detect numeric columns (right-align)
    def _is_numeric_col(col_idx):
        for row in data:
            val = str(row[col_idx]).replace(',', '').replace('-', '').strip()
            if val and not val.replace('.', '', 1).lstrip('-').isdigit():
                return False
        return True

    numeric_cols = [i for i in range(1, n_cols) if _is_numeric_col(i)]

    table = Table(table_data, colWidths=col_widths, repeatRows=1)

    # Base style
    ts = [
        # Header row
        ('BACKGROUND',   (0, 0), (-1, 0),  PRIMARY),
        ('TEXTCOLOR',    (0, 0), (-1, 0),  WHITE),
        ('FONTNAME',     (0, 0), (-1, 0),  'Helvetica-Bold'),
        ('FONTSIZE',     (0, 0), (-1, 0),  9),
        ('TOPPADDING',   (0, 0), (-1, 0),  10),
        ('BOTTOMPADDING',(0, 0), (-1, 0),  10),
        ('LEFTPADDING',  (0, 0), (-1, 0),  10),
        ('RIGHTPADDING', (0, 0), (-1, 0),  10),
        ('ALIGN',        (0, 0), (-1, 0),  'LEFT'),
        # Body rows
        ('FONTNAME',     (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE',     (0, 1), (-1, -1), 8.5),
        ('TOPPADDING',   (0, 1), (-1, -1), 8),
        ('BOTTOMPADDING',(0, 1), (-1, -1), 8),
        ('LEFTPADDING',  (0, 1), (-1, -1), 10),
        ('RIGHTPADDING', (0, 1), (-1, -1), 10),
        ('TEXTCOLOR',    (0, 1), (-1, -1), GRAY_900),
        ('ALIGN',        (0, 1), (-1, -1), 'LEFT'),
        ('VALIGN',       (0, 0), (-1, -1), 'MIDDLE'),
        # Grid
        ('LINEBELOW',    (0, 0), (-1, -1), 0.5, GRAY_300),
        ('LINEAFTER',    (0, 0), (-1, -1), 0,   WHITE),
        # Alternating rows
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [WHITE, GRAY_100]),
    ]

    # Right-align numeric columns (header + body)
    for ci in numeric_cols:
        ts.append(('ALIGN', (ci, 0), (ci, -1), 'RIGHT'))

    # Color negative values in Net column (last col usually)
    last_col = n_cols - 1
    for ri, row in enumerate(data, start=1):
        val_str = str(row[last_col]).replace(',', '').strip()
        try:
            val = float(val_str)
            if val < 0:
                ts.append(('TEXTCOLOR', (last_col, ri), (last_col, ri), DANGER))
            elif val > 0 and last_col in numeric_cols:
                ts.append(('TEXTCOLOR', (last_col, ri), (last_col, ri), SUCCESS))
        except (ValueError, IndexError):
            pass

    table.setStyle(TableStyle(ts))
    elements.append(table)

    # ── Footer ──
    elements.append(Spacer(1, 20))
    elements.append(HRFlowable(width='100%', thickness=0.5, color=GRAY_300))
    elements.append(Spacer(1, 6))
    elements.append(Paragraph(
        'LoThone Financial System  •  Confidential',
        ParagraphStyle('Footer', fontName='Helvetica', fontSize=7.5,
                       textColor=GRAY_500, alignment=TA_CENTER)
    ))

    doc.build(elements)
    buffer.seek(0)
    return buffer.getvalue()

class DateRangePicker:
    @staticmethod
    def get_presets():
        today = datetime.now().date()
        last_month_end = today.replace(day=1) - timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        presets = [
            {'label': 'Today',      'start': str(today),             'end': str(today)},
            {'label': 'Yesterday',  'start': str(today - timedelta(days=1)), 'end': str(today - timedelta(days=1))},
            {'label': 'This Week',  'start': str(today - timedelta(days=today.weekday())), 'end': str(today)},
            {'label': 'This Month', 'start': str(today.replace(day=1)), 'end': str(today)},
            {'label': 'Last Month', 'start': str(last_month_start),  'end': str(last_month_end)},
            {'label': 'This Year',  'start': str(today.replace(month=1, day=1)), 'end': str(today)},
        ]
        # Wrap as simple objects for template attribute access
        class Preset:
            def __init__(self, d): self.__dict__.update(d)
        return [Preset(p) for p in presets]

def sanitize_input(text):
    """Strip and clean input text. Do NOT html.escape here — Jinja2 auto-escapes on render."""
    if not text:
        return ''
    return str(text).strip()

def calculate_pagination(total, page, per_page):
    total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0
    has_prev = page > 1
    has_next = page < total_pages
    start = max(1, page - 2)
    end = min(total_pages, page + 2)
    if end - start < 4:
        if start == 1:
            end = min(total_pages, start + 4)
        else:
            start = max(1, end - 4)
    return {
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages,
        'has_prev': has_prev,
        'has_next': has_next,
        'start': start,
        'end': end
    }
