"""Signing hq into T3 Code's MCP endpoint with OAuth 2.1 (#181): `hq t3 login`, `hq t3 logout` and hq web's Settings.

The sign-in follows the MCP authorization spec: the endpoint's protected resource metadata (RFC 9728) names its
authorization server, whose metadata (RFC 8414) gives the endpoints; hq registers itself as a public client (RFC 7591),
then runs an authorization code grant with PKCE S256, `state`, the `resource` indicator (RFC 8707) and the `iss`
check of RFC 9207. The redirect goes to a loopback URL: the CLI's own one-shot listener, or hq web's
/api/t3/callback.

Tokens live only in $XDG_CONFIG_HOME/hq/t3-auth.json, default ~/.config/hq/t3-auth.json, mode 0600, one entry per
/mcp URL. `Credentials` hands hq web the token for each request: $HQ_T3_TOKEN, or the variable t3.token_env names,
when set; else the stored access token, refreshed once when it has expired or T3 Code answers 401.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

TIMEOUT = 30  # seconds for each OAuth request
WAIT = 300  # seconds `hq t3 login` waits for the browser to come back
EARLY = 30  # seconds before expires_at that a token counts as expired
RELOGIN = "sign in again with `hq t3 login` or Sign in under Settings in hq web"
SECRET_KEYS = ("access_token", "refresh_token", "client_secret")


class AuthError(Exception):
    pass


# ---------------------------------------------------------------- the token file

def auth_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "hq" / "t3-auth.json"


def load() -> dict:
    file = auth_file()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise AuthError(f"{file}: cannot read: {type(e).__name__}") from None
    return data if isinstance(data, dict) else {}


def save(entries: dict):
    """Write the file whole, 0600 from its first byte, then rename it into place."""
    file = auth_file()
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(entries, out, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, file)


# ---------------------------------------------------------------- HTTP

def _request(url: str, form: dict | None = None, json_body: dict | None = None, headers: dict | None = None) -> dict:
    """GET, or POST a form or JSON, and parse a JSON reply. AuthError names the host and the OAuth error code only:
    a reply body may hold a token."""
    data, kind = None, None
    if form is not None:
        data, kind = urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif json_body is not None:
        data, kind = json.dumps(json_body).encode(), "application/json"
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Accept": "application/json", **({"Content-Type": kind} if kind else {}),
                                          **(headers or {})})
    host = urlsplit(url).netloc
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        try:
            found = json.loads(e.read(2000) or b"{}")
        except ValueError:
            found = {}
        code = _code(found.get("error") if isinstance(found, dict) else None)
        raise AuthError(f"{host} answered HTTP {e.code}" + (f" ({code})" if code else "")) from None
    except (urllib.error.URLError, OSError) as e:
        raise AuthError(f"cannot reach {host}: {getattr(e, 'reason', None) or e}") from None
    if not body.strip():
        return {}
    try:
        found = json.loads(body)
    except ValueError:
        raise AuthError(f"{host} answered something that is not JSON") from None
    if not isinstance(found, dict):
        raise AuthError(f"{host} answered something that is not a JSON object")
    return found


# The OAuth error codes of RFC 6749, 7009, 7591 and 8707: the only server error text hq repeats, since a server may
# put a token in the error field.
CODES = {"invalid_request", "invalid_client", "invalid_grant", "unauthorized_client", "unsupported_grant_type",
         "invalid_scope", "access_denied", "unsupported_response_type", "server_error", "temporarily_unavailable",
         "unsupported_token_type", "invalid_redirect_uri", "invalid_client_metadata", "invalid_target"}


def _code(error) -> str:
    return error if isinstance(error, str) and error in CODES else ""


def _well_known(url: str, name: str) -> str:
    """RFC 8414 and RFC 9728: the well-known segment goes between the host and the URL's path."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}/.well-known/{name}{p.path.rstrip('/')}"


def _first_found(url: str, fallback: str) -> dict:
    try:
        return _request(url)
    except AuthError:
        if fallback == url:
            raise
    return _request(fallback)


def discover(url: str) -> dict:
    """The authorization server's endpoints for the MCP endpoint at url, checked against both metadata documents."""
    root = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
    try:
        prm = _first_found(_well_known(url, "oauth-protected-resource"), root + "/.well-known/oauth-protected-resource")
    except AuthError as e:
        raise AuthError(f"T3 Code at {urlsplit(url).netloc} publishes no OAuth protected resource metadata: {e}") \
            from None
    resource = str(prm.get("resource") or url)
    if resource.rstrip("/") != url.rstrip("/"):
        raise AuthError(f"the protected resource metadata names {resource}, not {url}")
    servers = prm.get("authorization_servers") or []
    if not servers or not isinstance(servers[0], str):
        raise AuthError(f"the protected resource metadata of {url} names no authorization server")
    issuer = servers[0]
    asm = _first_found(_well_known(issuer, "oauth-authorization-server"),
                       issuer.rstrip("/") + "/.well-known/oauth-authorization-server")
    if asm.get("issuer") != issuer:
        raise AuthError(f"the authorization server metadata names issuer {asm.get('issuer')!r}, not {issuer!r}")
    if "S256" not in (asm.get("code_challenge_methods_supported") or []):
        raise AuthError(f"{issuer} does not offer PKCE S256, which MCP requires")
    for key in ("authorization_endpoint", "token_endpoint"):
        if not asm.get(key):
            raise AuthError(f"{issuer} publishes no {key}")
    scopes = prm.get("scopes_supported")
    return {"resource": resource, "issuer": issuer, "authorization_endpoint": asm["authorization_endpoint"],
            "token_endpoint": asm["token_endpoint"], "registration_endpoint": asm.get("registration_endpoint"),
            "revocation_endpoint": asm.get("revocation_endpoint"),
            "iss_required": bool(asm.get("authorization_response_iss_parameter_supported")),
            "scope": " ".join(scopes) if isinstance(scopes, list) and all(isinstance(s, str) for s in scopes) else ""}


def _client(url: str, meta: dict, redirect_uri: str) -> dict:
    """The stored client when it was registered with this issuer and redirect URI, else a new registration."""
    old = load().get(url) or {}
    if old.get("issuer") == meta["issuer"] and redirect_uri in (old.get("redirect_uris") or []) and old.get("client_id"):
        return {k: old[k] for k in ("client_id", "client_secret", "token_endpoint_auth_method", "redirect_uris")
                if k in old}
    if not meta.get("registration_endpoint"):
        raise AuthError(f"{meta['issuer']} offers no dynamic client registration")
    reg = _request(meta["registration_endpoint"], json_body={
        "client_name": "hq", "redirect_uris": [redirect_uri], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none"})
    if not reg.get("client_id"):
        raise AuthError(f"{meta['issuer']} registered no client_id")
    client = {"client_id": str(reg["client_id"]), "redirect_uris": [redirect_uri],
              "token_endpoint_auth_method": str(reg.get("token_endpoint_auth_method") or "none")}
    if reg.get("client_secret"):
        client["client_secret"] = str(reg["client_secret"])
    return client


def _token(entry: dict, form: dict) -> dict:
    """A token endpoint request with the client's own authentication."""
    form = dict(form, client_id=entry["client_id"], resource=entry["resource"])
    headers = {}
    if entry.get("client_secret"):
        if entry.get("token_endpoint_auth_method") == "client_secret_basic":
            pair = f"{entry['client_id']}:{entry['client_secret']}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(pair).decode()
        else:
            form["client_secret"] = entry["client_secret"]
    reply = _request(entry["token_endpoint"], form=form, headers=headers)
    if not isinstance(reply.get("access_token"), str) or not reply["access_token"]:
        raise AuthError(f"{urlsplit(entry['token_endpoint']).netloc} issued no access_token")
    entry = dict(entry, access_token=reply["access_token"], token_type=str(reply.get("token_type") or "Bearer"))
    if reply.get("refresh_token"):
        entry["refresh_token"] = str(reply["refresh_token"])
    entry.pop("expires_at", None)
    if isinstance(reply.get("expires_in"), (int, float)):
        entry["expires_at"] = int(time.time() + reply["expires_in"])
    return entry


# ---------------------------------------------------------------- sign in, refresh, sign out

class Login:
    """One pending sign-in: the URL to open, then finish() with the query the browser comes back with."""

    def __init__(self, url: str, redirect_uri: str):
        self.url, self.redirect_uri = url, redirect_uri
        self.meta = discover(url)
        self.client = _client(url, self.meta, redirect_uri)
        self.verifier, self.state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        query = {"response_type": "code", "client_id": self.client["client_id"], "redirect_uri": redirect_uri,
                 "code_challenge": challenge, "code_challenge_method": "S256", "state": self.state,
                 "resource": self.meta["resource"]}
        if self.meta["scope"]:
            query["scope"] = self.meta["scope"]
        sep = "&" if "?" in self.meta["authorization_endpoint"] else "?"
        self.authorize_url = self.meta["authorization_endpoint"] + sep + urlencode(query)

    def finish(self, query: dict) -> dict:
        """Check state and iss, exchange the code and store the tokens. AuthError, and nothing written, on a
        mismatch or a refusal."""
        one = {k: (v[0] if isinstance(v, list) else v) for k, v in query.items()}
        if not secrets.compare_digest(str(one.get("state") or ""), self.state):
            raise AuthError("the sign-in came back with the wrong state, so hq ignored it")
        if ("iss" in one or self.meta["iss_required"]) and one.get("iss") != self.meta["issuer"]:
            raise AuthError("the sign-in came back from the wrong issuer, so hq ignored it")
        if one.get("error"):
            raise AuthError("T3 Code refused the sign-in" + (f": {_code(one['error'])}" if _code(one["error"]) else ""))
        if not one.get("code"):
            raise AuthError("the sign-in came back with no authorization code")
        entry = dict(self.client, issuer=self.meta["issuer"], resource=self.meta["resource"],
                     token_endpoint=self.meta["token_endpoint"], revocation_endpoint=self.meta["revocation_endpoint"])
        entry = _token(entry, {"grant_type": "authorization_code", "code": one["code"],
                               "redirect_uri": self.redirect_uri, "code_verifier": self.verifier})
        entries = load()
        entries[self.url] = entry
        save(entries)
        return entry


def refresh(url: str, rejected: str | None = None) -> dict:
    """Swap the stored refresh token for a new access token and store it. AuthError naming the way back in when
    there is no refresh token or the server refuses it. `rejected` is the access token the server refused: when
    another thread or process has already replaced it, its newer token is used as it is."""
    entries = load()
    entry = entries.get(url)
    if not entry or not entry.get("access_token"):
        raise AuthError(f"hq is not signed in to T3 Code at {urlsplit(url).netloc}: {RELOGIN}")
    if rejected is not None and entry["access_token"] != rejected:
        return entry
    if not entry.get("refresh_token"):
        raise AuthError(f"the T3 Code sign-in at {urlsplit(url).netloc} has expired and has no refresh token: {RELOGIN}")
    try:
        entry = _token(entry, {"grant_type": "refresh_token", "refresh_token": entry["refresh_token"]})
    except AuthError as e:
        raise AuthError(f"T3 Code at {urlsplit(url).netloc} refused to refresh the sign-in ({e}): {RELOGIN}") from None
    entries = load()
    entries[url] = entry
    save(entries)
    return entry


def logout(url: str) -> dict:
    """Revoke the tokens when the server offers revocation (RFC 7009), then drop the entry. A failed revocation still
    drops it, and says so."""
    entries = load()
    entry = entries.pop(url, None)
    if entry is None:
        return {"signed_out": False, "revoked": False, "warning": None}
    revoked, warning = False, None
    if entry.get("revocation_endpoint"):
        for hint in ("refresh_token", "access_token"):
            if entry.get(hint):
                form = {"token": entry[hint], "token_type_hint": hint, "client_id": entry.get("client_id", "")}
                if entry.get("client_secret"):
                    form["client_secret"] = entry["client_secret"]
                try:
                    _request(entry["revocation_endpoint"], form=form)
                    revoked = True
                except AuthError as e:
                    warning = f"revoking the {hint.replace('_', ' ')} failed: {e}"
    save(entries)
    return {"signed_out": True, "revoked": revoked, "warning": warning}


# ---------------------------------------------------------------- hq web's view of the credentials

class Credentials:
    """The bearer token for one MCP URL: the environment variable when set, else the stored OAuth sign-in. Remembers
    every secret it has handed out, so redaction still covers a token after a refresh replaced it."""

    def __init__(self, url: str, token_env: str):
        self.url, self.token_env = url, token_env
        self.lock = threading.RLock()
        self.seen: set[str] = set()
        self._entry: dict | None = None
        self._mtime: object = -1

    def _remember(self, *values):
        self.seen.update(v for v in values if isinstance(v, str) and v)

    def entry(self) -> dict | None:
        """The stored entry, read again whenever the file changes: a `hq t3 login` in a terminal counts at once."""
        with self.lock:
            file = auth_file()
            try:
                st = file.stat()
                sig: object = (st.st_ino, st.st_size, st.st_mtime_ns)
            except OSError:
                sig = None
            if sig != self._mtime:
                try:
                    entry = load().get(self.url) if sig is not None else None
                except AuthError:
                    entry = None
                self._entry = entry
                self._mtime = sig
                if entry:
                    self._remember(*(entry.get(k) for k in SECRET_KEYS))
            return self._entry

    def source(self) -> str | None:
        if os.environ.get(self.token_env):
            return "env"
        return "oauth" if (self.entry() or {}).get("access_token") else None

    def token(self) -> str | None:
        """The token to send now; an expired OAuth token is refreshed first when it can be."""
        env = os.environ.get(self.token_env)
        if env:
            self._remember(env)
            return env
        with self.lock:
            entry = self.entry()
            if not entry or not entry.get("access_token"):
                return None
            expires = entry.get("expires_at")
            if isinstance(expires, (int, float)) and time.time() >= expires - EARLY and entry.get("refresh_token"):
                entry = self.refreshed(entry["access_token"])
            return entry["access_token"]

    def refreshed(self, rejected: str) -> dict:
        entry = refresh(self.url, rejected)
        self._remember(*(entry.get(k) for k in SECRET_KEYS))
        self._mtime = -1  # read the new file next time
        return entry

    def refresh(self, rejected: str) -> bool:
        """After a 401: True when a new token is ready to retry with; AuthError when the sign-in cannot be renewed.
        False for a token from the environment, which hq web cannot renew."""
        if os.environ.get(self.token_env):
            return False
        with self.lock:
            self.refreshed(rejected)
        return True

    def secrets(self) -> list[str]:
        with self.lock:
            env = os.environ.get(self.token_env)
            self._remember(env)
            self.entry()
            return sorted(self.seen, key=len, reverse=True)

    def status(self) -> dict:
        source = self.source()
        return {"signed_in": source is not None, "source": source, "token_env": self.token_env, "file": str(auth_file())}


# ---------------------------------------------------------------- the CLI's loopback listener

def cli_login(url: str, open_browser: bool, out, wait: float = WAIT) -> dict:
    """`hq t3 login`: listen on 127.0.0.1 for the redirect, print the URL to open, store the tokens."""
    import webbrowser

    got: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            parts = urlsplit(self.path)
            if parts.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            got["query"] = parse_qs(parts.query)
            try:
                got["entry"] = got["login"].finish(got["query"])
                code, text = 200, "hq is signed in to T3 Code. You can close this tab."
            except AuthError as e:
                got["error"] = e
                code, text = 400, f"hq did not sign in: {e}"
            body = f"<!doctype html><title>hq t3 login</title><p>{html.escape(text)}</p>".encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = None
    old = (load().get(url) or {}).get("redirect_uris") or []
    port = urlsplit(old[0]).port if old else None
    for p in ([port] if port else []) + [0]:  # the port the stored client was registered with, when it is free
        try:
            server = HTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    assert server is not None
    try:
        got["login"] = Login(url, f"http://127.0.0.1:{server.server_address[1]}/callback")
        print(f"Open this URL to sign in to T3 Code at {urlsplit(url).netloc}:\n{got['login'].authorize_url}",
              file=out, flush=True)
        if open_browser:
            webbrowser.open(got["login"].authorize_url)
        deadline = time.time() + wait
        while "query" not in got:
            left = deadline - time.time()
            if left <= 0:
                raise AuthError(f"no sign-in came back within {int(wait)} seconds")
            server.timeout = min(left, 1.0)
            server.handle_request()
    finally:
        server.server_close()
    if "error" in got:
        raise got["error"]
    return got["entry"]

