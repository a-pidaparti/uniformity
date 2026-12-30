from base64 import urlsafe_b64encode
from hashlib import sha256
import os
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
import jwt

from closet import codex, signin
from closet.app import create_app


class SignInTests(unittest.TestCase):
    origin = "https://wardrobe.example"
    headers = {"Origin": origin, "Tailscale-User-Login": "owner", "Accept": "text/html"}

    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.root = self.enterContext(TemporaryDirectory())
        self.config = dict(CLOSET_PUBLIC_ORIGIN=self.origin, CLOSET_DATA_DIR=self.root,
                           CLOSET_TAILSCALE_USER="owner", CLOSET_QUERY_TOKEN="test-only",
                           CLOSET_CHATGPT_CLIENT_ID="demo", CLOSET_CHATGPT_CLIENT_SECRET="",
                           CLOSET_CHATGPT_OWNER="demo:owner-id")
        self.claims = {}
        self.calls = []
        self.client = self.browser()
        original = httpx.AsyncClient
        self.enterContext(patch.object(httpx, "AsyncClient", side_effect=lambda **kw:
                                      original(transport=httpx.MockTransport(self.provider), **kw)))

    def browser(self, **overrides):
        with patch.dict(os.environ, {**self.config, **overrides}):
            app = create_app()
        return self.enterContext(TestClient(app, base_url=self.origin, headers=self.headers,
                                            follow_redirects=False))

    def provider(self, request):
        issuer = signin.ISSUER
        self.assertEqual(request.url.host, "auth.openai.com")
        self.calls.append(request.url.path)
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json=dict(issuer=issuer, authorization_endpoint=issuer + "/authorize",
                                                 token_endpoint=issuer + "/token", jwks_uri=issuer + "/keys"))
        if request.url.path == "/keys":
            key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [dict(key, kid="demo-key")]})
        self.assertEqual(request.url.path, "/token")
        self.token_auth = request.headers.get("authorization", "")
        form = parse_qs(request.content.decode())
        self.assertEqual(form["redirect_uri"], [self.origin + signin.CALLBACK])
        proof = sha256(form["code_verifier"][0].encode()).digest()
        self.assertEqual(urlsafe_b64encode(proof).decode().rstrip("="), self.challenge)
        claims = dict(iss=issuer, aud="demo", sub="owner-id", nonce=self.nonce,
                      exp=int(time()) + 120, iat=int(time()))
        token = jwt.encode({**claims, **self.claims}, self.key, algorithm="RS256", headers={"kid": "demo-key"})
        return httpx.Response(200, json={"id_token": token, "access_token": "discard-this"})

    def start(self, browser=None):
        response = (browser or self.client).get("/auth/openai")
        self.assertEqual(response.status_code, 303)
        query = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(query["scope"], ["openid profile email"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.challenge = query["code_challenge"][0]
        self.nonce = query["nonce"][0]
        return {"state": query["state"][0], "code": "synthetic"}

    def login(self, browser=None):
        return (browser or self.client).get(signin.CALLBACK, params=self.start(browser))

    def test_owner_session_and_signout(self):
        self.assertEqual(self.client.get("/").headers["location"], "/signin")
        self.assertIn("Continue with ChatGPT", self.client.get("/signin").text)
        self.assertFalse(self.calls)
        response = self.login()
        self.assertEqual(response.headers["location"], "/")
        cookie = response.headers["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=lax"):
            self.assertIn(flag, cookie)
        self.assertNotIn("discard-this", cookie)
        session = self.client.cookies[signin.SESSION]
        self.assertIn("Sign out", self.client.get("/").text)
        self.assertEqual(self.client.post("/items", data={"name": "Tee", "category": "shirt"}).status_code, 303)
        self.assertEqual(self.client.post("/signout", headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertIn("Tee", self.client.get("/").text)
        self.assertEqual(self.client.post("/signout").headers["location"], "/signin")
        self.client.cookies.set(signin.SESSION, session)
        self.assertEqual(self.client.get("/").status_code, 303)
        self.claims = dict(sub="different")
        self.assertEqual(self.login().status_code, 403)
        for path in ("/", "/review", "/outfits", "/media/example/thumb", "/items/new"):
            self.assertEqual(self.client.get(path, headers={"Accept": "application/json"}).status_code, 401)
        for path in ("/items", "/items/laundry", "/laundry/wash-all", "/outfits/suggest", "/review"):
            self.assertEqual(self.client.post(path).status_code, 401)

    def test_confidential_client_and_restart(self):
        first = self.browser(CLOSET_CHATGPT_CLIENT_SECRET="synthetic")
        self.assertEqual(self.login(first).status_code, 303)
        self.assertTrue(self.token_auth.startswith("Basic "))
        second = self.browser()
        second.cookies.set(signin.SESSION, first.cookies[signin.SESSION])
        self.assertEqual(second.get("/").headers["location"], "/signin")
        self.assertEqual(second.get("/signin").headers["referrer-policy"], "no-referrer")

    def test_unlinked_account_cannot_claim_wardrobe(self):
        browser = self.browser(CLOSET_CHATGPT_OWNER="")
        response = self.login(browser)
        self.assertEqual(response.status_code, 403)
        self.assertIn("demo:owner-id", response.text)
        self.assertNotIn(signin.SESSION, browser.cookies)
        self.assertEqual(browser.get("/").status_code, 303)

    def test_transaction_bound_to_browser_and_one_use(self):
        params = self.start()
        self.assertEqual(self.browser().get(signin.CALLBACK, params=params).status_code, 400)
        self.assertEqual(self.client.get(signin.CALLBACK, params=params).status_code, 303)
        self.assertEqual(self.client.get(signin.CALLBACK, params=params).status_code, 400)
        self.assertEqual(self.calls.count("/token"), 1)

    def test_expired_session_and_flow(self):
        with patch.object(signin, "SESSION_SECONDS", 0):
            browser = self.browser()
            self.assertEqual(self.login(browser).status_code, 303)
            self.assertEqual(browser.get("/").headers["location"], "/signin")
        params = self.start()
        self.client.cookies.clear()
        self.assertEqual(self.client.get(signin.CALLBACK, params=params).status_code, 400)

    def test_provider_unavailable(self):
        with patch("closet.signin.Login.discover", side_effect=httpx.ConnectTimeout("timeout")):
            response = self.client.get("/auth/openai")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("timeout", response.text)
        self.assertNotIn(signin.SESSION, self.client.cookies)

    def test_cancel_and_wrong_state(self):
        params = dict(self.start(), state="wrong")
        self.assertEqual(self.client.get(signin.CALLBACK, params=params).status_code, 400)
        response = self.client.get(signin.CALLBACK, params=dict(self.start(), error="access_denied"))
        self.assertIn("cancelled", response.text)
        self.assertNotIn("/token", self.calls)

    def test_bad_identity_never_grants_access(self):
        for claims in (dict(iss="https://other.example"), dict(aud="other"), dict(nonce="wrong"),
                       dict(exp=1), dict(sub="wrong"), dict(azp="wrong")):
            with self.subTest(claims=claims):
                self.claims = claims
                self.assertEqual(self.login().status_code, 403)
                self.assertNotIn(signin.SESSION, self.client.cookies)

    def test_tailnet_and_query_token_remain_separate(self):
        self.assertEqual(self.client.get("/signin", headers={"Tailscale-User-Login": "other"}).status_code, 403)
        auth = {"Authorization": "Bearer test-only"}
        self.assertEqual(self.client.get("/api/closet", headers=auth).status_code, 200)
        self.assertEqual(self.client.get("/", headers=auth).status_code, 303)
        self.login()
        self.assertEqual(self.client.get("/api/closet").status_code, 401)
        self.assertEqual(self.client.get("/", headers={"Tailscale-User-Login": "other"}).status_code, 403)

    def test_configuration_and_worker_boundary(self):
        with self.assertRaises(RuntimeError):
            self.browser(CLOSET_PUBLIC_ORIGIN="http://wardrobe.example")
        with self.assertRaises(RuntimeError):
            self.browser(CLOSET_CHATGPT_OWNER="unrelated:owner-id")
        with patch.dict(os.environ, self.config):
            self.assertFalse(any(key.startswith("CLOSET_CHATGPT_") for key in codex.subscription_env()))
        disabled = self.browser(CLOSET_CHATGPT_OWNER="", CLOSET_CHATGPT_CLIENT_ID="")
        self.assertNotIn("Sign out", disabled.get("/").text)
        self.assertEqual(disabled.get("/auth/openai").status_code, 404)
