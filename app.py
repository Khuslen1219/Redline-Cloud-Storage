import os
import re
import secrets
import hashlib
import hmac
import sqlite3
import socket
import uuid
from pathlib import Path
from contextlib import asynccontextmanager, contextmanager
from urllib.parse import quote
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get('REDLINE_DATA', BASE / 'data')).resolve()
FILES = DATA / 'files'
DB = DATA / 'redline.sqlite3'
INSTANCE = socket.gethostname()
MAX_FILE = 50 * 1024 * 1024
QUOTA = 250 * 1024 * 1024
SECRET = os.environ.get('REDLINE_SECRET') or secrets.token_hex(32)

@contextmanager
def db():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

@asynccontextmanager
async def lifespan(app):
    FILES.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS files (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL, size INTEGER NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS files_owner ON files(owner);''')
    yield

app = FastAPI(title='Redline Cloud', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET, same_site='lax', https_only=os.environ.get('REDLINE_HTTPS') == '1', max_age=86400)
app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')
templates = Jinja2Templates(directory=BASE / 'templates')

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()
    return salt + ':' + digest

def verify(password, encoded):
    return hmac.compare_digest(password_hash(password, encoded.split(':')[0]), encoded)

def csrf(request):
    if 'csrf' not in request.session:
        request.session['csrf'] = secrets.token_urlsafe(32)
    return request.session['csrf']

def check_csrf(request, token):
    expected = request.session.get('csrf', '')
    if not expected or not hmac.compare_digest(expected, token):
        raise HTTPException(403, 'Invalid form token. Refresh the page and try again.')

def redirect(path='/', message=None):
    return RedirectResponse(path + ('?message=' + quote(message, safe='') if message else ''), status_code=303)

def render(request, template, **kw):
    return templates.TemplateResponse(request=request, name=template, context={'csrf': csrf(request), 'message': request.query_params.get('message', ''), **kw})

def user(request):
    uid = request.session.get('uid')
    if not uid:
        return None
    with db() as c:
        return c.execute('SELECT id, username FROM users WHERE id=?', (uid,)).fetchone()

def human(n):
    if n >= 1024**2: return f'{n/1024**2:.1f} MB'
    if n >= 1024: return f'{n/1024:.1f} KB'
    return f'{n} B'

templates.env.filters['human'] = human

@app.get('/health')
def health():
    try:
        with db() as c:
            c.execute('SELECT 1 FROM users LIMIT 1').fetchall()
        return {'status': 'ok', 'instance': INSTANCE}
    except (sqlite3.Error, OSError):
        return JSONResponse({'status': 'unhealthy'}, status_code=503)

@app.get('/login', response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, 'auth.html', mode='login')

@app.get('/register', response_class=HTMLResponse)
def register_page(request: Request):
    return render(request, 'auth.html', mode='register')

@app.post('/register')
def register(request: Request, username: str=Form(...), password: str=Form(...), token: str=Form(...)):
    check_csrf(request, token)
    username = username.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.-]{3,32}', username) or not 8 <= len(password) <= 128:
        return redirect('/register', 'Use 3–32 letters/numbers/._- and a password of 8–128 characters.')
    encoded = password_hash(password)
    try:
        with db() as c:
            c.execute('INSERT INTO users(username,password) VALUES (?,?)', (username, encoded))
    except sqlite3.IntegrityError:
        return redirect('/register', 'Username already exists.')
    return redirect('/login', 'Account created. Please sign in.')

@app.post('/login')
def login(request: Request, username: str=Form(...), password: str=Form(...), token: str=Form(...)):
    check_csrf(request, token)
    with db() as c:
        row = c.execute('SELECT * FROM users WHERE username=?', (username.strip().lower(),)).fetchone()
    if not row or len(password)>128 or not verify(password, row['password']):
        return redirect('/login', 'Invalid username or password.')
    request.session.clear()
    request.session['uid'] = row['id']
    csrf(request)
    return redirect()

@app.post('/logout')
def logout(request: Request, token: str=Form(...)):
    check_csrf(request, token)
    request.session.clear()
    return redirect('/login')

@app.get('/', response_class=HTMLResponse)
def dashboard(request: Request):
    u = user(request)
    if not u: return redirect('/login')
    with db() as c:
        records = c.execute('SELECT * FROM files WHERE owner=? ORDER BY created DESC,id', (u['id'],)).fetchall()
    used = sum(r['size'] for r in records)
    return render(request, 'dashboard.html', user=u, files=records, used=used, quota=QUOTA, pct=min(100, round(100*used/QUOTA, 1)), instance=INSTANCE, max_file=MAX_FILE)

@app.post('/upload')
def upload(request: Request, file: UploadFile=File(...), token: str=Form(...)):
    u = user(request)
    if not u: return redirect('/login')
    check_csrf(request, token)
    name = (file.filename or '').replace('\\', '/').split('/')[-1].strip()
    if not name or len(name)>255 or any(ord(ch)<32 or ord(ch)==127 for ch in name):
        return redirect('/', 'Invalid file name.')
    fid = uuid.uuid4().hex
    path = FILES / fid
    size = 0
    saved = False
    try:
        with path.open('xb') as dest:
            while chunk := file.file.read(1024*1024):
                size += len(chunk)
                if size > MAX_FILE: return redirect('/', 'File exceeds 50 MB limit.')
                dest.write(chunk)
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            used = c.execute('SELECT COALESCE(SUM(size),0) FROM files WHERE owner=?', (u['id'],)).fetchone()[0]
            if used + size > QUOTA: return redirect('/', 'Storage quota exceeded.')
            c.execute('INSERT INTO files(id,owner,name,size) VALUES (?,?,?,?)', (fid,u['id'],name,size))
        saved = True
    finally:
        file.file.close()
        if not saved: path.unlink(missing_ok=True)
    return redirect('/', 'File uploaded.')

@app.get('/download/{fid}')
def download(request: Request, fid: str):
    u = user(request)
    if not u: return redirect('/login')
    with db() as c:
        row = c.execute('SELECT * FROM files WHERE id=? AND owner=?', (fid,u['id'])).fetchone()
    if not row or not (FILES / row['id']).is_file(): raise HTTPException(404, 'File not found.')
    return FileResponse(FILES / row['id'], filename=row['name'], media_type='application/octet-stream', headers={'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store'})

@app.post('/delete/{fid}')
def delete(request: Request, fid: str, token: str=Form(...)):
    u = user(request)
    if not u: return redirect('/login')
    check_csrf(request, token)
    with db() as c:
        row = c.execute('SELECT id FROM files WHERE id=? AND owner=?', (fid,u['id'])).fetchone()
        if not row: raise HTTPException(404, 'File not found.')
        c.execute('DELETE FROM files WHERE id=? AND owner=?', (fid,u['id']))
    (FILES / row['id']).unlink(missing_ok=True)
    return redirect('/', 'File deleted.')
