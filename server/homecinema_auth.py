#!/usr/bin/env python3
"""HomeCinema login and scoped links for players that use a separate HTTP client."""

import base64
import hashlib
import hmac
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, unquote, urlencode, urlsplit, urlunsplit


from homecinema_config import ORIGIN, request_origin, require_origin
LOGIN = "/homecinema-login"
LOGOUT = "/homecinema-logout"
MEDIA = "/homecinema-media"
COOKIE = "__Host-HomeCinema"
SESSION_LIFETIME = 12 * 3600
DEVICE_COOKIE_AGE = 365 * 86400
REMEMBER_AGENT = "homecinema_remember"
STREAM_LIFETIME = 24 * 3600
DOWNLOAD_LIFETIME = 7 * 86400
HASH = re.compile(r"[0-9a-f]{40}", re.I)
SESSION = re.compile(r"([0-9]{10})\.([A-Za-z0-9_-]{43})")
DEVICE_SESSION = re.compile(r"app\.[A-Za-z0-9_-]{43}")
SIGNATURE = re.compile(r"[0-9a-f]{40}")
INDEX = re.compile(r"[0-9]{1,6}")
SIZE = re.compile(r"[0-9]{1,16}")
STREAM_PREFIX = "/torrserver/stream/"
DOWNLOAD_PREFIX = "/torrserver-download/"
COOKIE_OPTIONS = "Path=/; Secure; HttpOnly; SameSite=Lax"
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>HomeCinema</title><style>
:root{color-scheme:dark;font:18px system-ui,sans-serif;background:#141517;color:#f5f5f5}
body{margin:0;min-height:100vh;display:grid;place-items:center}
main{width:min(calc(100% - 3rem),24rem);box-sizing:border-box;padding:2rem;background:#222428;border:1px solid #383b42;border-radius:.9rem}
h1{font-size:1.55rem;margin:0 0 .4rem}label{display:block;margin-bottom:.4rem}
.origin{color:#bfc7d4;margin:0 0 1.4rem;overflow-wrap:anywhere}
input,button{box-sizing:border-box;width:100%;font:inherit;border:1px solid #575c68;border-radius:.4rem;padding:.65rem .85rem}
input{background:#191a1d;color:#fff}button{margin-top:1rem;background:#e1e9fa;color:#17233a;cursor:pointer;font-weight:600}
a{color:#dbe7ff;display:inline-block;margin-top:1rem}
#show-password{background:transparent;color:#dbe7ff}
:focus-visible{outline:3px solid #b5caff;outline-offset:3px}.error{color:#ffc1ba;margin:.6rem 0 0}
</style></head><body><main><h1>HomeCinema</h1>{content}</main></body></html>"""


def parse_resource(target, kind, with_ticket=False):
    if not isinstance(target, str) or not target.startswith("/") or len(target) > 3072:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in target):
        return None
    try:
        parts = urlsplit(target)
        path = unquote(parts.path, errors="strict")
        fields = parse_qs(parts.query, keep_blank_values=True, max_num_fields=6, strict_parsing=False)
    except (ValueError, UnicodeError):
        return None
    if parts.netloc or parts.scheme or parts.fragment or any(len(values) != 1 for values in fields.values()):
        return None
    prefix = STREAM_PREFIX if kind == "stream" else DOWNLOAD_PREFIX
    if not path.startswith(prefix):
        return None
    filename = path[len(prefix):]
    if not filename or filename in {".", ".."} or any(char in filename for char in "/\\"):
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in filename):
        return None

    args = {key: values[0] for key, values in fields.items()}
    keys = {"link", "index", "play"} if kind == "stream" else {"hash", "index", "size"}
    if with_ticket and kind == "stream":
        keys.add("hc_access")
    if set(args) != keys or not INDEX.fullmatch(args["index"]):
        return None
    file_hash = args["link"] if kind == "stream" else args["hash"]
    if not HASH.fullmatch(file_hash):
        return None
    file_hash = file_hash.lower()
    index = str(int(args["index"]))
    if kind == "stream":
        if args["play"] not in {"", "1"}:
            return None
        return parts, args, (file_hash, index)
    if not SIZE.fullmatch(args["size"]) or int(args["size"]) <= 0:
        return None
    return parts, args, (file_hash, index, str(int(args["size"])))


def return_path(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(char) < 32 for char in value):
        return "/"
    try:
        parts = urlsplit(value)
    except ValueError:
        return "/"
    if parts.scheme or parts.netloc or parts.path not in {"/", "/index.html"}:
        return "/"
    return urlunsplit(("", "", parts.path, parts.query, ""))


class DownloadTickets:
    def __init__(self, database):
        self.database = database
        with sqlite3.connect(database) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS downloads (
                token TEXT PRIMARY KEY, hash TEXT NOT NULL, file_index TEXT NOT NULL,
                size TEXT NOT NULL, expires INTEGER NOT NULL,
                UNIQUE (hash, file_index, size))""")
            db.execute("CREATE INDEX IF NOT EXISTS downloads_expiry ON downloads(expires)")

    def download(self, parsed):
        parts, args, scope = parsed
        now = int(time.time())
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM downloads WHERE expires <= ?", (now,))
            row = db.execute("""INSERT INTO downloads VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(hash, file_index, size) DO UPDATE SET expires = excluded.expires
                RETURNING token""", (secrets.token_hex(20), *scope, now + DOWNLOAD_LIFETIME)).fetchone()
        args["hash"] = row[0]
        return urlunsplit(("", "", parts.path, urlencode(args), ""))

    def download_hash(self, scope):
        token, index, size = scope
        if not SIGNATURE.fullmatch(token):
            return ""
        with sqlite3.connect(self.database) as db:
            row = db.execute("""SELECT hash FROM downloads
                WHERE token=? AND file_index=? AND size=? AND expires>?""",
                (token, index, size, int(time.time()))).fetchone()
        return row[0] if row else ""


class Access(DownloadTickets):
    def __init__(self, credential, database):
        super().__init__(database)
        self.key = bytes.fromhex(credential["key"])
        self.salt = bytes.fromhex(credential["salt"])
        self.digest = bytes.fromhex(credential["digest"])
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS device_sessions (token_hash TEXT PRIMARY KEY)")

    def password_ok(self, password):
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), self.salt, 310000)
        return hmac.compare_digest(digest, self.digest)

    def signed(self, purpose, scope, expires):
        message = "\n".join((purpose, *scope, str(expires))).encode()
        raw = hmac.digest(self.key, message, "sha256")
        return f"{expires}.{base64.urlsafe_b64encode(raw).decode().rstrip('=')}"

    def accepts(self, token, purpose, scope, lifetime):
        match = SESSION.fullmatch(token)
        if not match:
            return False
        expires = int(match[1])
        now = int(time.time())
        return now < expires <= now + lifetime and hmac.compare_digest(token, self.signed(purpose, scope, expires))

    @staticmethod
    def session_token(headers):
        raw = headers.get("Cookie", "")
        if len(raw) > 8192:
            return ""
        values = SimpleCookie()
        try:
            values.load(raw)
        except CookieError:
            return ""
        entry = values.get(COOKIE)
        return entry.value if entry else ""

    def session(self, headers):
        return self.valid_session(self.session_token(headers))

    def valid_session(self, token):
        if not DEVICE_SESSION.fullmatch(token):
            return self.accepts(token, "session", (), SESSION_LIFETIME)
        with sqlite3.connect(self.database) as db:
            return db.execute("SELECT 1 FROM device_sessions WHERE token_hash=?",
                              (self.device_hash(token),)).fetchone() is not None

    def device_hash(self, token):
        message = b"device-session\0" + self.digest + b"\0" + token.encode("ascii")
        return hmac.digest(self.key, message, "sha256").hex()

    def remember_device(self):
        token = "app." + secrets.token_urlsafe(32)
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO device_sessions VALUES (?)", (self.device_hash(token),))
        return token

    def forget_device(self, token):
        if DEVICE_SESSION.fullmatch(token):
            with sqlite3.connect(self.database) as db:
                db.execute("DELETE FROM device_sessions WHERE token_hash=?", (self.device_hash(token),))

    def stream(self, parsed):
        parts, args, scope = parsed
        args["play"] = "1"
        args["hc_access"] = self.signed("stream", scope, int(time.time()) + STREAM_LIFETIME)
        return urlunsplit(("", "", parts.path, urlencode(args), ""))



class Handler(BaseHTTPRequestHandler):
    server_version = "HomeCinema"
    sys_version = ""

    def log_message(self, *_):
        pass

    def send(self, status, body=b"", content_type=None, **headers):
        try:
            self.send_response(status)
            for name, value in {**HEADERS, **headers}.items():
                self.send_header(name, value)
            if content_type:
                self.send_header("Content-Type", content_type)
            if status != 204:
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def page(self, status, content, nonce=None, **headers):
        script = f"; script-src 'nonce-{nonce}'" if nonce else ""
        self.send(status, PAGE.replace("{content}", content).encode(), "text/html; charset=utf-8", **{
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'" + script,
            # Chromium can send Origin: null for a POST navigation from a no-referrer document.
            "Referrer-Policy": "same-origin",
            "X-Frame-Options": "DENY",
            **headers,
        })

    def login_page(self, next_path, error=False):
        access = self.server.access
        token = access.session_token(self.headers)
        signed_in = access.valid_session(token)
        nonce = None
        if signed_in and not error:
            content = (f'<form method="post" action="{LOGOUT}"><button type="submit">Выйти</button></form>'
                       f'<a href="{escape(next_path, quote=True)}">Открыть кинотеатр</a>')
        else:
            nonce = secrets.token_urlsafe(18)
            hint = ('<p class="error" id="password-error" role="alert">Неверный пароль для этого сервера. '
                    'Проверьте раскладку и регистр.</p>') if error else ""
            invalid = ' aria-invalid="true" aria-describedby="password-error"' if error else ""
            content = (f'<form method="post" action="{LOGIN}">'
                       f'<input type="hidden" name="next" value="{escape(next_path, quote=True)}">'
                       '<label for="password">Пароль</label>'
                       f'<input id="password" name="password" type="password" autocomplete="current-password" '
                       f'autocapitalize="off" autocorrect="off" spellcheck="false" required autofocus{invalid}>'
                       f'{hint}<button type="submit">Войти</button>'
                       '<button id="show-password" type="button" aria-controls="password" aria-pressed="false" hidden>'
                       'Показать пароль</button></form>'
                       f'<script nonce="{nonce}">'
                       'const password = document.getElementById("password");'
                       'const toggle = document.getElementById("show-password");'
                       'toggle.hidden = false;'
                       'toggle.addEventListener("click", () => {'
                       'const shown = password.type === "password";'
                       'password.type = shown ? "text" : "password";'
                       'toggle.setAttribute("aria-pressed", String(shown));'
                       'toggle.textContent = shown ? "Скрыть пароль" : "Показать пароль";'
                       '});</script>')
        headers = {}
        if token and not signed_in:
            headers["Set-Cookie"] = f"{COOKIE}=; Max-Age=0; {COOKIE_OPTIONS}"
        site_origin = request_origin(self.headers) or ORIGIN
        if REMEMBER_AGENT not in self.headers.get("User-Agent", "").split():
            link = "homecinema://connect?" + urlencode({"server": site_origin})
            content += f'<a href="{escape(link, quote=True)}">Подключить приложение</a>'
        self.page(401 if error else 200, f'<p class="origin">{escape(site_origin)}</p>' + content, nonce, **headers)

    def login(self, values):
        access = self.server.access
        next_path = return_path(values.get("next", ["/"])[0])
        remember = REMEMBER_AGENT in self.headers.get("User-Agent", "").split()
        upgrade = values.get("remember") == ["1"]
        if upgrade:
            token = access.session_token(self.headers)
            if not remember or not access.accepts(token, "session", (), SESSION_LIFETIME):
                self.send(401)
                return
        elif not access.password_ok(values.get("password", [""])[0]):
            self.login_page(next_path, error=True)
            return

        if remember:
            token = access.remember_device()
            cookie = f"{COOKIE}={token}; Max-Age={DEVICE_COOKIE_AGE}; {COOKIE_OPTIONS}"
        else:
            token = access.signed("session", (), int(time.time()) + SESSION_LIFETIME)
            cookie = f"{COOKIE}={token}; {COOKIE_OPTIONS}"
        if upgrade:
            self.send(204, **{"Set-Cookie": cookie})
        else:
            self.send(303, **{"Location": next_path, "Set-Cookie": cookie})

    def verify(self):
        access = self.server.access
        target = self.headers.get("X-Original-URI", "")
        method = self.headers.get("X-Original-Method", "")
        if method in {"GET", "HEAD"}:
            download = parse_resource(target, "download")
            if download:
                file_hash = access.download_hash(download[2])
                if file_hash:
                    self.send(204, **{"X-HomeCinema-Torrent-Hash": file_hash})
                    return
            stream = parse_resource(target, "stream", with_ticket=True)
            if stream and access.accepts(stream[1]["hc_access"], "stream", stream[2], STREAM_LIFETIME):
                self.send(204)
                return
        else:
            download = None
        origin = self.headers.get("Origin")
        if access.session(self.headers) and (method in {"GET", "HEAD", "OPTIONS"}
                or origin is None or origin == request_origin(self.headers)):
            if download:
                self.send(204, **{"X-HomeCinema-Torrent-Hash": download[2][0]})
            else:
                self.send(204)
            return
        self.send(401)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/verify":
            self.verify()
        elif path == LOGIN:
            self.login_page(return_path(self.headers.get("X-Original-URI", "/")))
        else:
            self.send(404)

    def do_HEAD(self):
        self.do_GET()

    def body(self, content_type, length_limit):
        if self.headers.get_content_type() != content_type:
            raise ValueError("Unexpected content type")
        raw_length = self.headers.get("Content-Length", "")
        if not raw_length.isdecimal() or int(raw_length) > length_limit:
            raise ValueError("Invalid request length")
        payload = self.rfile.read(int(raw_length))
        return payload.decode("utf-8", errors="strict")

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin != request_origin(self.headers):
            self.send(403)
            return
        path = urlsplit(self.path).path
        access = self.server.access
        try:
            if path == LOGIN:
                values = parse_qs(self.body("application/x-www-form-urlencoded", 3072), max_num_fields=3)
                self.login(values)
            elif path == LOGOUT:
                access.forget_device(access.session_token(self.headers))
                self.send(303, **{"Location": LOGIN, "Set-Cookie": f"{COOKIE}=; Max-Age=0; {COOKIE_OPTIONS}"})
            elif path == MEDIA:
                if not access.session(self.headers):
                    self.send(401)
                    return
                content = json.loads(self.body("application/json", 128 * 1024))
                if not isinstance(content, dict):
                    raise ValueError("Invalid media request")
                kind = content.get("kind")
                targets = content.get("targets")
                if kind not in ("stream", "download") or not isinstance(targets, list) or not 1 <= len(targets) <= 80:
                    raise ValueError("Invalid media request")
                resources = [parse_resource(target, kind) for target in targets]
                if not all(resources):
                    raise ValueError("Invalid media resource")
                authorize = access.stream if kind == "stream" else access.download
                links = [authorize(resource) for resource in resources]
                self.send(200, json.dumps(links).encode(), "application/json")
            else:
                self.send(404)
        except (ValueError, UnicodeError):
            self.send(400)


if __name__ == "__main__":
    require_origin()
    credential_path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "login.json"
    access = Access(json.loads(credential_path.read_text()), Path(os.environ["STATE_DIRECTORY"]) / "access.sqlite3")
    port = int(os.environ.get("HOMECINEMA_AUTH_PORT", "19092"))
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.access = access
        server.serve_forever()
