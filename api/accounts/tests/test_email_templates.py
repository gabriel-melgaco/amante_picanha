from django.template.loader import render_to_string
from django.test import SimpleTestCase


class EmailTemplateTests(SimpleTestCase):
    def render(self, template_name, **context):
        context.setdefault("current_site", None)
        context.setdefault("user", None)
        return render_to_string(template_name, context)

    def test_confirmation_text_and_html_are_localized_and_equivalent(self):
        url = "https://app.example.test/account/verify-email/KEY"
        context = {
            "activate_url": url,
            "email": "user@example.test",
        }

        subject = self.render(
            "account/email/email_confirmation_signup_subject.txt",
            **context,
        ).strip()
        text = self.render(
            "account/email/email_confirmation_signup_message.txt",
            **context,
        )
        html = self.render(
            "account/email/email_confirmation_signup_message.html",
            **context,
        )

        self.assertIn("Confirme seu e-mail", subject)
        self.assertIn("Amante Picanha", text)
        self.assertIn("3 dias", text)
        self.assertIn(url, text)
        self.assertIn(url, html)
        self.assertIn("3 dias", html)
        self.assertIn("ignore", text.lower())
        self.assertIn("ignore", html.lower())
        self.assertNotIn("example.com", text + html)
        self.assertNotIn("password", text.lower())
        self.assertNotIn("senha", text.lower())

    def test_resent_confirmation_is_localized_and_has_the_same_link(self):
        url = "https://app.example.test/account/verify-email/RESENT"
        text = self.render(
            "account/email/email_confirmation_message.txt",
            activate_url=url,
            email="user@example.test",
        )
        html = self.render(
            "account/email/email_confirmation_message.html",
            activate_url=url,
            email="user@example.test",
        )

        self.assertIn(url, text)
        self.assertIn(url, html)
        self.assertIn("3 dias", text)
        self.assertIn("3 dias", html)

    def test_reset_text_and_html_are_localized_and_equivalent(self):
        url = "https://app.example.test/account/password/reset/key/KEY"
        context = {
            "password_reset_url": url,
            "email": "user@example.test",
        }

        subject = self.render(
            "account/email/password_reset_key_subject.txt",
            **context,
        ).strip()
        text = self.render(
            "account/email/password_reset_key_message.txt",
            **context,
        )
        html = self.render(
            "account/email/password_reset_key_message.html",
            **context,
        )

        self.assertIn("Redefina sua senha", subject)
        self.assertIn("Amante Picanha", text)
        self.assertIn("1 hora", text)
        self.assertIn(url, text)
        self.assertIn(url, html)
        self.assertIn("1 hora", html)
        self.assertIn("ignore", text.lower())
        self.assertIn("ignore", html.lower())
        self.assertNotIn("example.com", text + html)
        self.assertNotIn("nova senha:", text.lower())

    def test_account_already_exists_html_escapes_interpolated_values(self):
        html = self.render(
            "account/email/account_already_exists_message.html",
            email="<script>alert(1)</script>@example.test",
            password_reset_url="https://app.example.test/account/password/reset",
        )

        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)

    def test_unknown_account_has_no_reset_key(self):
        text = self.render(
            "account/email/unknown_account_message.txt",
            email="user@example.test",
            signup_url="https://app.example.test/account/signup",
        )
        html = self.render(
            "account/email/unknown_account_message.html",
            email="user@example.test",
            signup_url="https://app.example.test/account/signup",
        )

        self.assertIn("Amante Picanha", text)
        self.assertIn("https://app.example.test/account/signup", text)
        self.assertIn("https://app.example.test/account/signup", html)
        self.assertNotIn("/password/reset/key/", text)
        self.assertNotIn("/password/reset/key/", html)
