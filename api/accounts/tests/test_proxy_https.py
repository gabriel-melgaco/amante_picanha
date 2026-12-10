import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.test import RequestFactory, SimpleTestCase, override_settings

from .google_utils import (
    GOOGLE_CALLBACK_URL,
    GoogleAPITestCase,
    PROVIDER_REDIRECT,
)

TRUSTED_PROXY = ("HTTP_X_FORWARDED_PROTO", "https")

SETTINGS_PROBE = """
import json
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
from django.conf import settings

print("PROBE=" + json.dumps({
    "header": getattr(settings, "SECURE_PROXY_SSL_HEADER", None),
    "trusted_proxy_count": settings.ALLAUTH_TRUSTED_PROXY_COUNT,
}))
"""


class ProxySettingsOptInTests(SimpleTestCase):
    def probe(self, value):
        env = os.environ.copy()
        env.pop("DJANGO_TRUST_PROXY_SSL_HEADER", None)
        env.setdefault("DJANGO_SECRET_KEY", "test-only")
        if value is not None:
            env["DJANGO_TRUST_PROXY_SSL_HEADER"] = value
        result = subprocess.run(
            [sys.executable, "-c", SETTINGS_PROBE],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        line = next(
            item
            for item in result.stdout.splitlines()
            if item.startswith("PROBE=")
        )
        return json.loads(line.removeprefix("PROBE="))

    def test_true_enables_the_exact_proxy_header_contract(self):
        for value in ("true", "TRUE", "True"):
            with self.subTest(value=value):
                data = self.probe(value)
                self.assertEqual(data["header"], list(TRUSTED_PROXY))
                self.assertEqual(data["trusted_proxy_count"], 0)

    def test_absent_false_and_invalid_values_keep_the_header_untrusted(self):
        for value in (None, "false", "FALSE", "1", "yes", "", " https "):
            with self.subTest(value=value):
                data = self.probe(value)
                self.assertIsNone(data["header"])
                self.assertEqual(data["trusted_proxy_count"], 0)


@override_settings(ALLOWED_HOSTS=["testserver"])
class ProxyCsrfTests(SimpleTestCase):
    def build_request(
        self,
        *,
        origin="https://testserver",
        forwarded="https",
        token="valid",
    ):
        factory = RequestFactory()
        seed = factory.get("/api/accounts/csrf/")
        csrf_token = get_token(seed)
        factory.cookies[settings.CSRF_COOKIE_NAME] = seed.META["CSRF_COOKIE"]

        meta = {"HTTP_HOST": "testserver"}
        if origin is not None:
            meta["HTTP_ORIGIN"] = origin
        if forwarded is not None:
            meta["HTTP_X_FORWARDED_PROTO"] = forwarded
        if token == "valid":
            meta["HTTP_X_CSRFTOKEN"] = csrf_token
        elif token == "invalid":
            meta["HTTP_X_CSRFTOKEN"] = "not-the-real-token"

        request = factory.post("/api/accounts/protected/", **meta)
        middleware = CsrfViewMiddleware(lambda req: HttpResponse("ok"))
        middleware.process_request(request)
        return request, middleware

    def assert_csrf_response(self, request, middleware, status_code):
        response = middleware.process_view(
            request,
            lambda req: HttpResponse("ok"),
            (),
            {},
        )
        self.assertIsNotNone(response)
        self.assertEqual(response.status_code, status_code)
        return response

    @override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
    def test_trusted_https_header_accepts_same_origin_post(self):
        request, middleware = self.build_request()
        self.assertTrue(request.is_secure())
        self.assertEqual(request.META["wsgi.url_scheme"], "http")
        self.assertIsNone(
            middleware.process_view(
                request,
                lambda req: HttpResponse("ok"),
                (),
                {},
            )
        )

    @override_settings(SECURE_PROXY_SSL_HEADER=None)
    def test_untrusted_header_reproduces_the_original_rejection(self):
        request, middleware = self.build_request()
        self.assertFalse(request.is_secure())
        self.assert_csrf_response(request, middleware, 403)

    @override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
    def test_missing_http_or_unexpected_header_does_not_claim_https(self):
        for forwarded in (None, "http", "HTTPS", "garbage"):
            with self.subTest(forwarded=forwarded):
                request, _ = self.build_request(forwarded=forwarded)
                self.assertFalse(request.is_secure())

    @override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
    def test_external_origin_is_rejected_with_a_valid_token(self):
        request, middleware = self.build_request(
            origin="https://external.example",
        )
        self.assertTrue(request.is_secure())
        self.assert_csrf_response(request, middleware, 403)

    @override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
    def test_missing_or_invalid_token_is_rejected_with_a_valid_origin(self):
        for token in ("missing", "invalid"):
            with self.subTest(token=token):
                request, middleware = self.build_request(token=token)
                self.assertTrue(request.is_secure())
                self.assert_csrf_response(request, middleware, 403)

    @override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
    def test_http_origin_is_rejected_for_the_recognized_https_origin(self):
        request, middleware = self.build_request(origin="http://testserver")
        self.assertTrue(request.is_secure())
        self.assert_csrf_response(request, middleware, 403)


@override_settings(SECURE_PROXY_SSL_HEADER=TRUSTED_PROXY)
class GoogleOAuthStartBehindProxyTests(GoogleAPITestCase):
    def test_real_form_post_starts_google_oauth_behind_the_proxy(self):
        token = self.csrf_token()
        response = self.client.post(
            PROVIDER_REDIRECT,
            data={
                "provider": "google",
                "process": "login",
                "callback_url": "/account/google/return/login",
                "csrfmiddlewaretoken": token,
            },
            HTTP_X_FORWARDED_PROTO="https",
            HTTP_ORIGIN="https://testserver",
            SERVER_PORT="443",
        )

        self.assertEqual(response.status_code, 302, response.content)
        parsed = urlparse(response["Location"])
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "accounts.google.com")
        query = parse_qs(parsed.query)
        self.assertEqual(query["redirect_uri"], [GOOGLE_CALLBACK_URL])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertTrue(query["state"][0])
        self.assertTrue(query["code_challenge"][0])
        self.assertTrue(query["client_id"][0])


NGINX_BIN = shutil.which("nginx")
if NGINX_BIN is None and Path("/usr/sbin/nginx").exists():
    NGINX_BIN = "/usr/sbin/nginx"


class _UpstreamHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        self.server.forwarded_protos.append(
            self.headers.get("X-Forwarded-Proto")
        )
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        pass


@unittest.skipUnless(NGINX_BIN, "nginx binary is not available")
class NginxForwardedProtoTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.mkdtemp(prefix="nginx-proxy-test-")
        try:
            cls.upstream = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                _UpstreamHandler,
            )
            cls.upstream.forwarded_protos = []
            cls.upstream_thread = threading.Thread(
                target=cls.upstream.serve_forever,
                daemon=True,
            )
            cls.upstream_thread.start()

            cls.nginx_port = cls._free_port()
            source = (
                Path(settings.BASE_DIR).parent / "deploy" / "nginx.conf"
            ).read_text()
            server_config, replacements = re.subn(
                r"(?m)^\s*listen\s+80\s*;",
                f"    listen 127.0.0.1:{cls.nginx_port};",
                source,
                count=1,
            )
            if replacements != 1:
                raise AssertionError("deploy/nginx.conf has no listen 80 block")
            expected_upstreams = source.count("http://api:8000")
            if expected_upstreams != 3:
                raise AssertionError(
                    "deploy/nginx.conf must have three api upstreams; "
                    f"found {expected_upstreams}"
                )
            server_config, replacements = re.subn(
                r"proxy_pass\s+http://api:8000\s*;",
                f"proxy_pass http://127.0.0.1:{cls.upstream.server_port};",
                server_config,
            )
            if replacements != expected_upstreams:
                raise AssertionError(
                    "not every api proxy_pass was isolated: "
                    f"{replacements}/{expected_upstreams}"
                )
            if "http://api:8000" in server_config:
                raise AssertionError(
                    "the nginx test config still references the real api upstream"
                )

            user = "    user root;\n" if os.geteuid() == 0 else ""
            cls.config = Path(cls.tmp) / "nginx.conf"
            cls.config.write_text(
                f"""
pid {cls.tmp}/nginx.pid;
error_log {cls.tmp}/error.log notice;
worker_processes 1;
{user}events {{ worker_connections 64; }}
http {{
    access_log off;
    client_body_temp_path {cls.tmp}/client_body;
    proxy_temp_path {cls.tmp}/proxy;
    fastcgi_temp_path {cls.tmp}/fastcgi;
    uwsgi_temp_path {cls.tmp}/uwsgi;
    scgi_temp_path {cls.tmp}/scgi;
{server_config}
}}
"""
            )
            started = subprocess.run(
                [NGINX_BIN, "-c", str(cls.config), "-p", cls.tmp],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if started.returncode != 0:
                raise AssertionError(
                    f"nginx failed to start: {started.stderr}\n"
                    f"{cls._error_log()}"
                )
            cls._wait_for_port()
        except Exception:
            cls._stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls._stop()
        super().tearDownClass()

    @classmethod
    def _free_port(cls):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    @classmethod
    def _wait_for_port(cls):
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(
                    ("127.0.0.1", cls.nginx_port),
                    timeout=0.2,
                ):
                    return
            except OSError:
                time.sleep(0.05)
        raise AssertionError(f"nginx did not listen: {cls._error_log()}")

    @classmethod
    def _error_log(cls):
        path = Path(cls.tmp) / "error.log"
        return path.read_text() if path.exists() else ""

    @classmethod
    def _stop(cls):
        if getattr(cls, "config", None) and Path(cls.config).exists():
            subprocess.run(
                [NGINX_BIN, "-s", "quit", "-c", str(cls.config), "-p", cls.tmp],
                capture_output=True,
                timeout=10,
            )
        upstream = getattr(cls, "upstream", None)
        if upstream is not None:
            upstream.shutdown()
            upstream.server_close()
        shutil.rmtree(getattr(cls, "tmp", ""), ignore_errors=True)

    def upstream_proto(self, value=...):
        headers = {"Host": "loja.example.test"}
        if value is not ...:
            headers["X-Forwarded-Proto"] = value
        connection = http.client.HTTPConnection(
            "127.0.0.1",
            self.nginx_port,
            timeout=5,
        )
        try:
            connection.request(
                "POST",
                "/api/accounts/csrf/",
                body=b"",
                headers=headers,
            )
            response = connection.getresponse()
            response.read()
        finally:
            connection.close()
        self.assertEqual(response.status, 200)
        return self.upstream.forwarded_protos[-1]

    def test_https_is_preserved_for_the_upstream(self):
        self.assertEqual(self.upstream_proto("https"), "https")

    def test_http_is_preserved_for_the_upstream(self):
        self.assertEqual(self.upstream_proto("http"), "http")

    def test_missing_header_falls_back_to_the_internal_scheme(self):
        self.assertEqual(self.upstream_proto(), "http")

    def test_unexpected_and_list_values_fall_back_to_the_internal_scheme(self):
        for value in ("garbage", "https, http", "http, https"):
            with self.subTest(value=value):
                self.assertEqual(self.upstream_proto(value), "http")

    def test_uppercase_https_is_normalized_to_the_exact_django_value(self):
        self.assertEqual(self.upstream_proto("HTTPS"), "https")
