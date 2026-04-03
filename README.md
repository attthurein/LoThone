# LoThone P&L — Income/Expense Manager

[![GitHub](https://img.shields.io/badge/GitHub-attthurein%2FLoThone-blue?logo=github)](https://github.com/attthurein/LoThone)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Vibe Coded](https://img.shields.io/badge/Vibe%20Coded-%E2%9C%A8-purple)](https://github.com/attthurein/LoThone)

Flask-based financial dashboard for tracking income, expenses, and generating reports.

> Built with vibe coding — designed and developed with AI assistance.

---

## Features

- Dashboard with monthly/yearly charts (income, expense, category breakdown)
- Transaction management (add, edit, delete, copy)
- Category management (income / expense)
- Multi-currency support with exchange rates
- Reports with CSV, Excel, PDF export
- CSV import with validate → preview → confirm workflow
- Backup & restore (ZIP download / `.db` upload)
- User management with admin roles
- Audit log (all create/update/delete actions tracked)
- Date format settings (14 formats supported)
- Login rate limiting (locked 15 min after 5 failed attempts)

---

## Screenshots

![Dashboard](static/Dashboard.png)
![Transactions](static/Transactions.png)
![Reports](static/Report.png)

---

## Quick Start (Windows)

Double-click `start.bat` — it will set up the venv, install dependencies, and launch the app automatically.

For Mac/Linux:

```bash
chmod +x start.sh && ./start.sh
```

Open `http://localhost:5000`

Default login: `admin` / check the terminal output for the auto-generated temp password (you will be forced to change it on first login).

---

## Manual Setup

### Requirements

- Python 3.10+
- pip

### Install

```bash
git clone https://github.com/attthurein/LoThone.git
cd LoThone

python -m venv venv

# Windows
venv\Scripts\activate

# Mac/Linux
source venv/bin/activate

pip install -r requirements.txt
```

### Configure

```bash
cp .env.example .env
```

Edit `.env`:

```env
FLASK_APP=app.py
FLASK_ENV=development
SECRET_KEY=your-random-secret-key
DATABASE=LoThone.db
BASE_CURRENCY=MMK
```

Generate a secret key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

### Initialize Database

```bash
python -c "from database import init_db; init_db(); print('Done')"
```

Check terminal output for the auto-generated admin temp password.

### Run

```bash
python app.py
```

Or with Flask CLI:

```bash
flask run
```

> Note: `python app.py` calls `init_db()` automatically. If using `flask run`, run the initialize step above first.

---

## Running Tests

```bash
python -m pytest tests/ -v
```

Or with unittest:

```bash
python -m unittest discover tests/
```

---

## PythonAnywhere Deployment

### 1. Create Account

Sign up at [pythonanywhere.com](https://www.pythonanywhere.com) (free tier available).

### 2. Prepare ZIP

On local machine, create deployment ZIP (excludes venv, db, logs):

```powershell
# Windows PowerShell
python -c "
import zipfile, os
files = ['app.py','database.py','forms.py','utils.py','requirements.txt']
dirs = ['static','templates','tests']
exclude_ext = ['.db','.db-shm','.db-wal','.log','.pyc']
exclude_dirs = ['__pycache__','venv','.vscode']
with zipfile.ZipFile('LoThone_deploy.zip','w',zipfile.ZIP_DEFLATED) as zf:
    for f in files:
        if os.path.exists(f): zf.write(f)
    for d in dirs:
        for root,dirs_,fls in os.walk(d):
            dirs_[:] = [x for x in dirs_ if x not in exclude_dirs]
            for file in fls:
                if not any(file.endswith(e) for e in exclude_ext):
                    zf.write(os.path.join(root,file))
"
```

### 3. Upload ZIP

PythonAnywhere Dashboard → **Files** tab → Upload `LoThone_deploy.zip`

### 4. Extract & Install

Open **Bash console** (click "Open Bash console here"):

```bash
unzip LoThone_deploy.zip -d LoThone
rm LoThone_deploy.zip

cd LoThone
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 5. Initialize Database

```bash
python3 -c "from database import init_db; init_db(); print('Done')"
```

Check the Bash console output for the auto-generated admin temp password.

### 6. Create Web App

Dashboard → **Web** tab → **Add a new web app** → **Manual configuration** → Python **3.13**

### 7. Set Virtualenv

In Web tab → Virtualenv section:

```
/home/<username>/LoThone/venv
```

### 8. Configure WSGI

Click the WSGI file link (`/var/www/<username>_pythonanywhere_com_wsgi.py`), replace all content with:

```python
import sys
import os

path = '/home/<username>/LoThone'
if path not in sys.path:
    sys.path.insert(0, path)

os.environ['SECRET_KEY'] = 'your-generated-secret-key'
os.environ['DATABASE'] = '/home/<username>/LoThone/LoThone.db'
os.environ['BASE_CURRENCY'] = 'MMK'
os.environ['FLASK_ENV'] = 'production'

from app import app as application
```

Replace `<username>` with your PythonAnywhere username.

> Note: No `.env` file is needed on PythonAnywhere — environment variables are set directly in the WSGI file above.

### 9. Static Files

Web tab → Static files section → Add:

| URL | Directory |
|-----|-----------|
| `/static/` | `/home/<username>/LoThone/static` |

### 10. Force HTTPS

Web tab → Security section → **Force HTTPS: On**

### 11. Reload

Click **Reload** button. Visit `https://<username>.pythonanywhere.com`

---

## Security Notes

- Default admin password is randomly generated on first run — check terminal/Bash console log
- Admin must change password on first login
- Login is locked for 15 minutes after 5 failed attempts
- Sessions expire after 1 hour
- CSRF protection enabled on all forms
- All passwords hashed with Werkzeug (pbkdf2/scrypt)
- All create/update/delete actions are recorded in the Audit Log

---

## Reset Admin Password

If locked out, run in Bash console:

```bash
cd ~/LoThone
source venv/bin/activate
python3 -c "
from database import DatabaseManager
from werkzeug.security import generate_password_hash
DatabaseManager.update(
    'UPDATE users SET password_hash=?, must_change_password=0 WHERE username=?',
    (generate_password_hash('NewPassword123'), 'admin')
)
print('Done')
"
```

Then reload the web app to clear any login lockouts.

---

## Free Tier Limits (PythonAnywhere)

- 512 MB disk space
- 1 web app
- Site expires monthly — log in and click **"Run until 1 month from today"** to renew

---

## Contributing

Pull requests are welcome. For major changes, please open an issue first to discuss what you would like to change.

1. Fork the repo
2. Create your branch (`git checkout -b feature/your-feature`)
3. Commit your changes (`git commit -m 'Add some feature'`)
4. Push to the branch (`git push origin feature/your-feature`)
5. Open a Pull Request

---

## Credits

This project uses the following open source libraries:

| Library | Version | License | Author |
|---------|---------|---------|--------|
| [Flask](https://flask.palletsprojects.com) | >=2.0.0 | BSD-3-Clause | Pallets Projects |
| [Werkzeug](https://werkzeug.palletsprojects.com) | >=2.0.0 | BSD-3-Clause | Pallets Projects |
| [Flask-WTF](https://flask-wtf.readthedocs.io) | >=1.0.0 | BSD-3-Clause | WTForms Team |
| [WTForms](https://wtforms.readthedocs.io) | >=3.0.0 | BSD-3-Clause | WTForms Team |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | >=1.0.0 | BSD-3-Clause | Saurabh Kumar |
| [pandas](https://pandas.pydata.org) | >=2.0.0 | BSD-3-Clause | NumFOCUS |
| [openpyxl](https://openpyxl.readthedocs.io) | >=3.0.0 | MIT | Eric Gazoni, Charlie Clark |
| [ReportLab](https://www.reportlab.com) | >=4.0.0 | BSD-3-Clause | ReportLab Inc. |
| [email-validator](https://github.com/JoshData/python-email-validator) | >=2.0.0 | CC0-1.0 | Joshua Tauberer |
| [Chart.js](https://www.chartjs.org) | 4.4.1 | MIT | Chart.js Contributors |

### Chart.js License Notice

Chart.js is bundled in `static/chart.umd.min.js`.

```
MIT License
Copyright (c) 2014-2024 Chart.js Contributors
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:
The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.
```

Full Chart.js license: https://github.com/chartjs/Chart.js/blob/master/LICENSE.md

---

## License

[MIT](LICENSE) © 2026 attthurein

---

## Vibe Coding

This project was designed and developed with AI assistance (vibe coding). Built with [Kiro](https://kiro.dev).
