import base64
import time
from functools import partial

import pytest
from fastapi.testclient import TestClient
from passlib.apache import HtpasswdFile

from app import auth
from app.data.settings import get_settings, get_settings_test
from app.main import app


@pytest.fixture
def users(tmp_path):
    """A password file with an apr1 (htpasswd's default) and a bcrypt user."""
    path = tmp_path / ".htpasswd"
    users = HtpasswdFile(str(path), new=True, default_scheme="apr_md5_crypt")
    users.set_password("birdwatcher", "seed-and-suet")
    users.save()
    bcrypt_users = HtpasswdFile(str(path), default_scheme="bcrypt")
    bcrypt_users.set_password("pi", "pigeon-pass")
    bcrypt_users.save()
    return path


@pytest.fixture
def web(users):
    app.dependency_overrides[get_settings] = partial(get_settings_test, htpasswd_file=str(users))
    auth._failures.clear()
    auth._basic_cache.clear()
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.pop(get_settings, None)


def sign_in(web, user="birdwatcher", password="seed-and-suet", remember=True):
    data = {"username": user, "password": password}
    if remember:
        data["remember"] = "on"
    return web.post("/auth/login", data=data, headers={"X-Real-IP": "203.0.113.7"})


def check_with(web, token):
    web.cookies.clear()
    web.cookies.set(auth.COOKIE, token)
    return web.get("/auth/check")


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_check_refuses_anonymous_requests(web):
    assert web.get("/auth/check").status_code == 401


def test_sign_in_sets_a_session_that_passes_the_check(web):
    response = sign_in(web)
    assert response.status_code == 200
    assert response.json() == {"user": "birdwatcher"}
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    assert f"Max-Age={auth.REMEMBER_SECONDS}" in cookie
    assert web.get("/auth/check").status_code == 204
    assert web.get("/auth/me").json() == {"user": "birdwatcher"}


def test_without_keep_me_signed_in_the_cookie_ends_with_the_browser(web):
    response = sign_in(web, remember=False)
    assert response.status_code == 200
    assert "Max-Age" not in response.headers["set-cookie"]
    assert web.get("/auth/check").status_code == 204


def test_wrong_password_and_unknown_user_are_refused(web):
    assert sign_in(web, password="nope").status_code == 401
    assert sign_in(web, user="nobody").status_code == 401
    assert web.get("/auth/check").status_code == 401


def test_bcrypt_hashes_work_too(web):
    assert sign_in(web, user="pi", password="pigeon-pass").status_code == 200


def test_five_failures_lock_the_user_out_for_a_minute(web):
    for _ in range(auth.MAX_FAILURES):
        assert sign_in(web, password="nope").status_code == 401
    response = sign_in(web)  # even the right password waits
    assert response.status_code == 429
    assert 0 < int(response.headers["retry-after"]) <= auth.LOCKOUT_SECONDS
    # Another address is not locked out.
    other = web.post("/auth/login", data={"username": "birdwatcher", "password": "seed-and-suet"},
                     headers={"X-Real-IP": "198.51.100.1"})
    assert other.status_code == 200


def test_logout_clears_the_cookie(web):
    sign_in(web)
    response = web.post("/auth/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login.html?signed-out"
    assert web.get("/auth/check").status_code == 401


def test_basic_credentials_pass_for_pigeonator(web):
    assert web.get("/auth/check", headers=basic("pi", "pigeon-pass")).status_code == 204
    assert web.get("/auth/check", headers=basic("pi", "pigeon-pass")).status_code == 204  # cached
    assert web.get("/auth/check", headers=basic("pi", "wrong")).status_code == 401
    assert web.get("/auth/check", headers={"Authorization": "Basic !!!"}).status_code == 401


def test_forged_or_expired_tokens_are_refused(web, users):
    key = b"test-secret"
    stamp = auth.password_stamp(HtpasswdFile(str(users)), "birdwatcher")
    good = auth.make_token("birdwatcher", stamp, True, key)
    assert check_with(web, good).status_code == 204
    forged = auth.make_token("birdwatcher", stamp, True, b"another-key")
    assert check_with(web, forged).status_code == 401
    expired = auth.make_token("birdwatcher", stamp, True, key, now=time.time() - auth.REMEMBER_SECONDS - 1)
    assert check_with(web, expired).status_code == 401
    assert check_with(web, "garbage").status_code == 401


def test_changing_the_password_ends_existing_sessions(web, users):
    sign_in(web)
    assert web.get("/auth/check").status_code == 204
    changed = HtpasswdFile(str(users))
    changed.set_password("birdwatcher", "new-password")
    changed.save()
    time.sleep(0.01)
    auth._password_files.clear()  # file modification times can be too coarse to notice
    assert web.get("/auth/check").status_code == 401


def test_a_remembered_session_is_renewed_when_used(web, users):
    key = b"test-secret"
    stamp = auth.password_stamp(HtpasswdFile(str(users)), "birdwatcher")
    old = auth.make_token("birdwatcher", stamp, True, key, now=time.time() - 3 * 24 * 3600)
    response = check_with(web, old)
    assert response.status_code == 204
    assert auth.COOKIE in response.headers.get("set-cookie", "")
    fresh = auth.make_token("birdwatcher", stamp, True, key)
    response = check_with(web, fresh)
    assert "set-cookie" not in response.headers
    short = auth.make_token("birdwatcher", stamp, False, key)
    response = check_with(web, short)
    assert "set-cookie" not in response.headers


def test_missing_password_file_refuses_everyone(web):
    app.dependency_overrides[get_settings] = partial(get_settings_test, htpasswd_file="/nonexistent")
    assert web.get("/auth/check", headers=basic("pi", "pigeon-pass")).status_code == 401
    assert sign_in(web).status_code == 401
