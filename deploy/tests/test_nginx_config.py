import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NGINX_CONFIG = ROOT / "deploy" / "nginx.conf"
IMAGE_LIMIT = 10 * 1024 * 1024
UPLOAD_OVERHEAD = 64 * 1024
UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


class NginxConfigTests(unittest.TestCase):
    def test_body_limit_allows_image_limit_plus_multipart_overhead(self):
        config = NGINX_CONFIG.read_text(encoding="utf-8")
        match = re.search(
            r"^\s*client_max_body_size\s+(\d+)([kmgKMG]?)\s*;",
            config,
            re.MULTILINE,
        )
        self.assertIsNotNone(
            match,
            "deploy/nginx.conf precisa definir client_max_body_size para "
            "os uploads de imagem (o padrão do nginx é 1m).",
        )
        limit = int(match.group(1)) * UNITS[match.group(2).lower()]
        self.assertGreaterEqual(limit, IMAGE_LIMIT + UPLOAD_OVERHEAD)

    def test_frame_src_allowlist_matches_exact_mercado_pago_origins(self):
        config = NGINX_CONFIG.read_text(encoding="utf-8")
        match = re.search(
            r'add_header\s+Content-Security-Policy\s+"([^"]*frame-src[^"]*)"\s+always;',
            config,
            re.MULTILINE,
        )
        self.assertIsNotNone(match)
        directives = {
            part.strip().split(" ", 1)[0]: part.strip().split(" ", 1)[1]
            for part in match.group(1).split(";")
            if part.strip()
        }
        tokens = set(directives["frame-src"].split())
        self.assertEqual(
            tokens,
            {
                "'self'",
                "https://mercadopago.com.br",
                "https://*.mercadopago.com.br",
                "https://mercadopago.com",
                "https://*.mercadopago.com",
                "https://mercadopago.com.ar",
                "https://*.mercadopago.com.ar",
            },
        )
        self.assertNotIn("*", tokens)
        self.assertNotIn("http:", tokens)
        self.assertNotIn("https:", tokens)
        self.assertIn("X-Content-Type-Options nosniff always;", config)
        self.assertIn("X-Frame-Options SAMEORIGIN always;", config)


if __name__ == "__main__":
    unittest.main()
