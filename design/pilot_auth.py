"""Local invitation credentials and same-origin session cookies."""

import hashlib
import re
import secrets
import sqlite3
from datetime import timedelta
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from demo_workflows import ApiError, conflict, invalid

COOKIE_NAME = 'skillpath_session'
SESSION_LIFETIME = timedelta(hours=8)
NAME = re.compile(r'[a-z][a-z0-9_-]{2,31}')
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
HASH_ROUNDS = 600_000


def validate_public_origin(value):
    """Require one canonical HTTPS origin as sent by browsers, with no URL path."""
    if not isinstance(value, str) or not value.isascii() or not value.startswith('https://'):
        raise ValueError('Expected https://host or https://host:port')
    parts = urlsplit(value)
    host, port = parts.hostname or '', parts.port
    if not host or len(host) > 253 or any(
            not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
            for label in host.split('.')):
        raise ValueError('Expected a DNS hostname or IPv4 address')
    canonical = 'https://' + host + (f':{port}' if port not in (None, 443) else '')
    if port == 0 or value != canonical:
        raise ValueError('Use a lowercase HTTPS origin without credentials, default port, path, query or fragment')
    return canonical


def init_auth(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pilot_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        salt BLOB NOT NULL, password_hash BLOB NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS pilot_sessions (
        token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES pilot_accounts(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL
    )""")
    db.execute('CREATE INDEX IF NOT EXISTS pilot_session_owner ON pilot_sessions(account_id)')
    db.execute('CREATE INDEX IF NOT EXISTS pilot_session_expiry ON pilot_sessions(expires_at)')


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8', errors='surrogatepass'), salt, HASH_ROUNDS)


def invite(db, username, password):
    if not isinstance(username, str) or not NAME.fullmatch(username):
        raise invalid('邀请码账户名须为 3 至 32 个小写英文字母、数字、短横线或下划线，并以字母开头。')
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise invalid('邀请口令须为 12 至 128 个字符。')
    salt = secrets.token_bytes(16)
    digest = password_hash(password, salt)
    try:
        return db.execute('INSERT INTO pilot_accounts(username,salt,password_hash) VALUES (?,?,?)',
                          (username, salt, digest)).lastrowid
    except sqlite3.IntegrityError as error:
        if 'pilot_accounts.username' not in str(error):
            raise
        raise conflict('该账户名已受邀。') from None


def check_credentials(db, username, password):
    if not isinstance(username, str) or not NAME.fullmatch(username) or not isinstance(password, str) or len(password) > 128:
        raise ApiError(401, 'invalid_credentials', '账户名或口令无效。')
    row = db.execute('SELECT id,salt,password_hash FROM pilot_accounts WHERE username = ?', (username,)).fetchone()
    account_id, salt, expected = row or (None, bytes(16), bytes(32))
    if not secrets.compare_digest(password_hash(password, salt), expected) or account_id is None:
        raise ApiError(401, 'invalid_credentials', '账户名或口令无效。')
    return account_id, expected


def token_digest(token):
    if isinstance(token, str) and TOKEN.fullmatch(token):
        return hashlib.sha256(token.encode('ascii')).hexdigest()
    return None


def read_cookie(value):
    if not value:
        return None
    try:
        item = SimpleCookie(value).get(COOKIE_NAME)
    except CookieError:
        return None
    return item.value if item else None


def session_cookie(token):
    ttl = int(SESSION_LIFETIME.total_seconds()) if token else 0
    return f'{COOKIE_NAME}={token or ""}; Path=/api; Max-Age={ttl}; HttpOnly; SameSite=Strict'


def session_owner(db, token, now):
    return db.execute("""SELECT account.id, account.username FROM pilot_sessions AS session
        JOIN pilot_accounts AS account ON session.account_id = account.id
        WHERE session.token_hash = ? AND session.expires_at > ?""", (token_digest(token), now.isoformat())).fetchone()


def start_session(db, account_id, now):
    token = secrets.token_urlsafe(32)
    db.execute('INSERT INTO pilot_sessions VALUES (?,?,?)',
               (token_digest(token), account_id, (now + SESSION_LIFETIME).isoformat()))
    return token


def revoke_session(db, token):
    db.execute('DELETE FROM pilot_sessions WHERE token_hash = ?', (token_digest(token),))
