"""Sign-in for the web pages.

nginx asks GET /auth/check before it serves any page, API call or recording
(auth_request). A request passes with a valid session cookie, or with HTTP
Basic credentials from the password file, which is how pigeonator uploads.
Browsers get the cookie from POST /auth/login.

Users and passwords are the htpasswd file nginx used before (htpasswd_file):
add or change one with `htpasswd`, then restart the API container. Changing a
user's password signs out that user's sessions.

The session cookie is signed, not stored: it holds the user, its expiry and a
fingerprint of the user's password hash. "Keep me signed in" makes it last 30
days, and it is renewed while it is used, so a regular visitor stays signed in.
Without it the cookie ends with the browser session (and after 12 hours).
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from passlib.apache import HtpasswdFile

from .data.settings import Settings, get_settings

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE = "bh_session"
REMEMBER_SECONDS = 30 * 24 * 3600
# A remembered session is renewed once less than this is left.
RENEW_BELOW_SECONDS = 29 * 24 * 3600
SESSION_SECONDS = 12 * 3600
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60
# How long correct Basic credentials are remembered, so pigeonator's requests
# don't each pay for a slow password hash.
BASIC_CACHE_SECONDS = 300

_lock = threading.Lock()
_password_files: Dict[str, HtpasswdFile] = {}
_secrets: Dict[str, bytes] = {}
_failures: Dict[Tuple[str, str], List[float]] = {}
_basic_cache: Dict[str, Tuple[str, float]] = {}


# --- users -------------------------------------------------------------------


def password_file(path: str) -> Optional[HtpasswdFile]:
    """The htpasswd file, reloaded when it changes; None if it is missing."""
    with _lock:
        users = _password_files.get(path)
        try:
            if users is None:
                users = HtpasswdFile(path)
                _password_files[path] = users
            else:
                users.load_if_changed()
        except FileNotFoundError:
            _password_files.pop(path, None)
            return None
        return users


def password_stamp(users: HtpasswdFile, user: str) -> Optional[str]:
    """Fingerprint of the user's password hash: it changes with the password."""
    stored = users.get_hash(user)
    if stored is None:
        return None
    if isinstance(stored, str):
        stored = stored.encode()
    return hashlib.sha256(stored).hexdigest()[:16]


def check_password(users: HtpasswdFile, user: str, password: str) -> bool:
    try:
        return bool(users.check_password(user, password))
    except ValueError:  # a hash format passlib cannot check
        return False


# --- signed session tokens ---------------------------------------------------


def session_secret(settings: Settings) -> bytes:
    """The key that signs sessions: from the settings, or a file made on first use."""
    if settings.session_secret:
        return settings.session_secret.encode()
    path = settings.session_secret_file
    with _lock:
        if path in _secrets:
            return _secrets[path]
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            with open(path, "rb") as f:
                key = f.read().strip()
        else:
            key = secrets.token_hex(32).encode()
            with os.fdopen(fd, "wb") as f:
                f.write(key)
        _secrets[path] = key
        return key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str, key: bytes) -> str:
    return _b64(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def make_token(user: str, stamp: str, remember: bool, key: bytes, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    expires = int(now + (REMEMBER_SECONDS if remember else SESSION_SECONDS))
    body = {"u": user, "p": stamp, "e": expires, "r": int(remember)}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    return f"{payload}.{_sign(payload, key)}"


def read_token(token: str, key: bytes) -> Optional[dict]:
    """The token's contents, or None if it is forged, damaged or expired."""
    try:
        payload, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(payload, key)):
            return None
        body = json.loads(_unb64(payload))
        if body["e"] < time.time():
            return None
        return body
    except (ValueError, KeyError, TypeError):
        return None


def set_session_cookie(response: Response, token: str, remember: bool) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=REMEMBER_SECONDS if remember else None,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def current_session(request: Request, settings: Settings, users: HtpasswdFile) -> Optional[dict]:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    body = read_token(token, session_secret(settings))
    if body is None or password_stamp(users, body["u"]) != body["p"]:
        return None
    return body


def request_user(request: Request, settings: Settings) -> Optional[str]:
    """Who sent the request: the signed-in user, or the Basic auth user."""
    users = password_file(settings.htpasswd_file)
    if users is not None:
        session = current_session(request, settings, users)
        if session is not None:
            return session["u"]
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            return base64.b64decode(header[6:]).decode("utf-8").split(":", 1)[0] or None
        except (ValueError, UnicodeDecodeError):
            return None
    return None


# --- Basic credentials (pigeonator) ------------------------------------------


def basic_auth_ok(header: Optional[str], users: HtpasswdFile) -> bool:
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        user, _, password = base64.b64decode(header[6:].strip()).decode().partition(":")
    except ValueError:
        return False
    stamp = password_stamp(users, user)
    if stamp is None:
        return False
    cache_key = hashlib.sha256(f"{user}\0{password}".encode()).hexdigest()
    now = time.monotonic()
    with _lock:
        cached = _basic_cache.get(cache_key)
    if cached and cached[0] == stamp and now - cached[1] < BASIC_CACHE_SECONDS:
        return True
    if not check_password(users, user, password):
        return False
    with _lock:
        _basic_cache[cache_key] = (stamp, now)
    return True


# --- failed sign-ins ----------------------------------------------------------


def _recent_failures(key: Tuple[str, str], now: float) -> List[float]:
    recent = [t for t in _failures.get(key, []) if now - t < LOCKOUT_SECONDS]
    if recent:
        _failures[key] = recent
    else:
        _failures.pop(key, None)
    return recent


def seconds_locked(key: Tuple[str, str]) -> int:
    """How long this address must wait before trying this user again."""
    now = time.monotonic()
    with _lock:
        recent = _recent_failures(key, now)
    if len(recent) < MAX_FAILURES:
        return 0
    return max(1, int(recent[-MAX_FAILURES] + LOCKOUT_SECONDS - now + 0.999))


def record_failure(key: Tuple[str, str]) -> None:
    now = time.monotonic()
    with _lock:
        _failures[key] = _recent_failures(key, now) + [now]


def clear_failures(key: Tuple[str, str]) -> None:
    with _lock:
        _failures.pop(key, None)


def client_address(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "")


# --- routes -------------------------------------------------------------------


@router.get("/check")
def check(request: Request, settings: Settings = Depends(get_settings)):
    """204 if the request may go through, 401 if not. Used by nginx."""
    users = password_file(settings.htpasswd_file)
    if users is None:
        return Response(status_code=401)
    session = current_session(request, settings, users)
    if session is not None:
        response = Response(status_code=204)
        # Keep a remembered session going while it is used. nginx passes this
        # Set-Cookie on to the browser.
        if session.get("r") and session["e"] - time.time() < RENEW_BELOW_SECONDS:
            token = make_token(session["u"], session["p"], True, session_secret(settings))
            set_session_cookie(response, token, True)
        return response
    if basic_auth_ok(request.headers.get("authorization"), users):
        return Response(status_code=204)
    return Response(status_code=401)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    remember: bool = Form(False),
    settings: Settings = Depends(get_settings),
):
    key = (client_address(request), username.strip().lower())
    wait = seconds_locked(key)
    if wait:
        return JSONResponse(
            {"detail": f"Too many failed tries. Wait {wait} seconds, then try again.", "retry_after": wait},
            status_code=429,
            headers={"Retry-After": str(wait)},
        )
    users = password_file(settings.htpasswd_file)
    user = username.strip()
    if users is None or not check_password(users, user, password):
        record_failure(key)
        return JSONResponse({"detail": "Wrong username or password."}, status_code=401)
    clear_failures(key)
    response = JSONResponse({"user": user})
    token = make_token(user, password_stamp(users, user), remember, session_secret(settings))
    set_session_cookie(response, token, remember)
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login.html?signed-out", status_code=303)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/me")
def me(request: Request, settings: Settings = Depends(get_settings)):
    users = password_file(settings.htpasswd_file)
    session = current_session(request, settings, users) if users is not None else None
    if session is None:
        return JSONResponse({"detail": "Not signed in."}, status_code=401)
    return {"user": session["u"]}
