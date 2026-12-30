"""Optional ChatGPT identity gate for the single-owner wardrobe."""
from base64 import urlsafe_b64encode
from hashlib import sha256
import os
from secrets import compare_digest, token_urlsafe
from urllib.parse import quote_plus, urlencode, urlsplit

from cachetools import TTLCache
from fastapi import Request
from fastapi.responses import RedirectResponse
import httpx
import jwt

ISSUER = "https://auth.openai.com"
CALLBACK = "/auth/openai/callback"
FLOW = "__Host-uniformity-flow"
SESSION = "__Host-uniformity-session"
SESSION_SECONDS = 8 * 60 * 60


def configured_login(origin):
    client = os.getenv("CLOSET_CHATGPT_CLIENT_ID", "").strip()
    secret = os.getenv("CLOSET_CHATGPT_CLIENT_SECRET", "")
    owner = os.getenv("CLOSET_CHATGPT_OWNER", "").strip()
    if not any((client, secret, owner)):
        return None
    if not client or urlsplit(origin).scheme != "https":
        raise RuntimeError("ChatGPT sign-in requires a client ID and an HTTPS public origin.")
    if owner and (not owner.startswith(client + ":") or not owner[len(client) + 1:]):
        raise RuntimeError("CLOSET_CHATGPT_OWNER must contain the registered client ID and owner subject.")
    return Login(origin, client, secret, owner)


class Login:
    def __init__(self, origin, client, secret, owner):
        self.callback = origin + CALLBACK
        self.client = client
        self.secret = secret
        self.owner = owner
        # All access runs on the single application event loop. Restarting signs everyone out.
        self.flows = TTLCache(maxsize=64, ttl=300)
        self.sessions = TTLCache(maxsize=64, ttl=SESSION_SECONDS)
        self.metadata = TTLCache(maxsize=1, ttl=3600)
        self.keys = TTLCache(maxsize=1, ttl=300)

    def authenticated(self, request):
        return request.cookies.get(SESSION) in self.sessions

    async def discover(self, http):
        if ISSUER not in self.metadata:
            response = await http.get(ISSUER + "/.well-known/openid-configuration")
            doc = response.raise_for_status().json()
            if doc["issuer"] != ISSUER or not all(
                doc[key].startswith(ISSUER + "/")
                for key in ("authorization_endpoint", "token_endpoint", "jwks_uri")
            ):
                raise ValueError("Invalid provider metadata")
            self.metadata[ISSUER] = doc
        return self.metadata[ISSUER]

    async def identity(self, http, doc, code, verifier, nonce):
        auth = (quote_plus(self.client), quote_plus(self.secret)) if self.secret else None
        response = await http.post(doc["token_endpoint"], auth=auth, data={
            "grant_type": "authorization_code", "code": code, "client_id": self.client,
            "code_verifier": verifier, "redirect_uri": self.callback,
        })
        token = response.raise_for_status().json()["id_token"]
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid.strip():
            raise ValueError("Invalid signing key")
        uri = doc["jwks_uri"]
        if uri not in self.keys or not any(k.get("kid") == kid for k in self.keys[uri]):
            response = await http.get(uri)
            self.keys[uri] = response.raise_for_status().json()["keys"]
        key, = [k for k in self.keys[uri] if k.get("kid") == kid and k.get("kty") == "RSA"
                and k.get("use", "sig") == "sig" and k.get("alg", "RS256") == "RS256"]
        claims = jwt.decode(token, jwt.PyJWK.from_dict(key).key, algorithms=["RS256"],
                            audience=self.client, issuer=ISSUER, leeway=5,
                            options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]})
        if (not compare_digest(claims["nonce"], nonce) or not claims["sub"].strip()
                or claims.get("azp", self.client) != self.client
                or (isinstance(claims["aud"], list) and len(claims["aud"]) > 1 and "azp" not in claims)):
            raise ValueError("Unexpected identity")
        return self.client + ":" + claims["sub"]

    def routes(self, app, templates):
        def page(request, error="", status=200, binding=""):
            return templates.TemplateResponse(request, "signin.html", dict(error=error, binding=binding),
                                              status_code=status)

        @app.get("/signin")
        async def signin(request: Request):
            return RedirectResponse("/", 303) if self.authenticated(request) else page(request)

        @app.get("/auth/openai")
        async def start(request: Request):
            if self.authenticated(request):
                return RedirectResponse("/", 303)
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
                    doc = await self.discover(http)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                return page(request, "ChatGPT sign-in is unavailable. Try again later.", 503)
            flow, state, nonce, verifier = (token_urlsafe(32) for _ in range(4))
            challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
            self.flows[flow] = (state, nonce, verifier, doc)
            params = urlencode(dict(client_id=self.client, redirect_uri=self.callback, response_type="code",
                                    scope="openid profile email", state=state, nonce=nonce,
                                    code_challenge=challenge, code_challenge_method="S256"))
            response = RedirectResponse(doc["authorization_endpoint"] + "?" + params, 303)
            response.set_cookie(FLOW, flow, max_age=300, secure=True, httponly=True, samesite="lax")
            return response

        @app.get(CALLBACK)
        async def callback(request: Request):
            flow = self.flows.pop(request.cookies.get(FLOW), None)
            query = request.query_params
            if not flow or query.getlist("state") != [flow[0]]:
                return page(request, "This sign-in link has expired. Start again.", 400)
            if "error" in query or len(query.getlist("code")) != 1 or not query["code"]:
                return page(request, "Sign-in was cancelled or declined.", 400)
            _, nonce, verifier, doc = flow
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
                    binding = await self.identity(http, doc, query["code"], verifier, nonce)
            except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
                return page(request, "We couldn't verify your account. Try signing in again.", 403)
            if not self.owner:
                return page(request, status=403, binding=binding)
            if not compare_digest(binding.encode(), self.owner.encode()):
                return page(request, "This account isn't linked to this wardrobe.", 403)
            session = token_urlsafe(32)
            self.sessions[session] = True
            response = RedirectResponse("/", 303)
            response.delete_cookie(FLOW, secure=True, httponly=True)
            response.set_cookie(SESSION, session, max_age=SESSION_SECONDS, secure=True, httponly=True,
                                samesite="lax")
            return response

        @app.post("/signout")
        async def signout(request: Request):
            self.sessions.pop(request.cookies.get(SESSION), None)
            self.flows.pop(request.cookies.get(FLOW), None)
            response = RedirectResponse("/signin", 303)
            for key in (SESSION, FLOW):
                response.delete_cookie(key, secure=True, httponly=True)
            return response
