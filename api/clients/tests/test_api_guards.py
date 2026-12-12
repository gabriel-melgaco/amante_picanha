import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import Client, SimpleTestCase, TestCase, override_settings

from clients.http import field_error_response, validation_fields
from clients.models import Address, ClientDocumentAudit, ClientProfile
from clients.services import create_address

from .api_utils import PF, ClientsAPITestCase, address_payload

User = get_user_model()


@override_settings(
    ACCOUNTS_API_ENABLED=False,
    ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
)
class ClientsGateDisabledTests(TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client(enforce_csrf_checks=True)

    def test_all_clients_paths_return_503_before_csrf_or_session(self):
        paths = (
            "/api/clients/me/",
            "/api/clients/me/confirm/",
            "/api/clients/addresses/",
            "/api/clients/addresses/1/",
            "/api/clients/postal-codes/01001000/",
            "/api/clients/pre-checkout/review/",
            "/api/clients/readiness/",
        )
        for path in paths:
            with self.subTest(method="GET", path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["code"], "authentication_api_disabled"
                )
                self.assertIn("no-store", response["Cache-Control"])
                self.assertIn("Cookie", response["Vary"])
                self.assertEqual(response.cookies, {})

        writes = (
            ("post", "/api/clients/me/confirm/"),
            ("patch", "/api/clients/me/"),
            ("post", "/api/clients/addresses/"),
            ("patch", "/api/clients/addresses/1/"),
            ("post", "/api/clients/pre-checkout/review/"),
        )
        for method, path in writes:
            with self.subTest(method=method, path=path):
                response = getattr(self.client, method)(
                    path,
                    data=json.dumps(PF),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["code"], "authentication_api_disabled"
                )
                self.assertIn("no-store", response["Cache-Control"])
                self.assertIn("Cookie", response["Vary"])

        self.assertEqual(ClientProfile.objects.count(), 0)
        self.assertEqual(Address.objects.count(), 0)


class ClientsAuthenticationTests(ClientsAPITestCase):
    def test_anonymous_get_endpoints_are_401(self):
        for path in (
            self.me_url,
            self.addresses_url,
            self.address_url(1),
            self.postal_code_url,
            self.readiness_url,
            self.review_url,
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["code"], "authentication_required"
                )
                self.assert_private(response)

    def test_anonymous_writes_are_401_with_valid_csrf(self):
        writes = (
            ("post", self.confirm_url, PF),
            ("patch", self.me_url, {"phone": "(11) 3234-5678"}),
            ("post", self.addresses_url, address_payload()),
            (
                "patch",
                self.address_url(1),
                {"city": "Rio de Janeiro"},
            ),
            ("post", self.review_url, {"address_id": 1}),
        )
        for method, path, payload in writes:
            with self.subTest(method=method, path=path):
                response = getattr(self, f"{method}_json")(path, payload)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json()["code"], "authentication_required"
                )

        self.assertEqual(ClientProfile.objects.count(), 0)
        self.assertEqual(Address.objects.count(), 0)

    def test_anonymous_wrong_method_is_401_with_valid_csrf(self):
        response = self.put_json(self.me_url, {})

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

    def test_unverified_email_is_403_on_every_endpoint(self):
        user = self.create_user("unverified-clients@example.com", verified=False)
        self.client.force_login(user)

        gets = (
            self.me_url,
            self.addresses_url,
            self.address_url(1),
            self.postal_code_url,
            self.readiness_url,
            self.review_url,
        )
        for path in gets:
            with self.subTest(method="GET", path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.json()["code"], "email_verification_required"
                )

        writes = (
            ("post", self.confirm_url, PF),
            ("patch", self.me_url, {"phone": "(11) 3234-5678"}),
            ("post", self.addresses_url, address_payload()),
            ("patch", self.address_url(1), {"city": "Rio de Janeiro"}),
            ("post", self.review_url, {"address_id": 1}),
        )
        for method, path, payload in writes:
            with self.subTest(method=method, path=path):
                response = getattr(self, f"{method}_json")(path, payload)
                self.assertEqual(response.status_code, 403)
                self.assertEqual(
                    response.json()["code"], "email_verification_required"
                )

        self.assertEqual(ClientProfile.objects.count(), 0)
        self.assertEqual(Address.objects.count(), 0)

    def test_inactive_account_loses_access_without_writing(self):
        user = self.create_user("inactive-clients@example.com", verified=True)
        self.client.force_login(user)
        user.is_active = False
        user.save(update_fields=["is_active"])

        response = self.client.get(self.me_url)
        lookup = self.client.get(self.postal_code_url)
        write = self.patch_json(
            self.me_url, {"phone": "(11) 3234-5678"}
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(lookup.status_code, 401)
        self.assertEqual(write.status_code, 401)
        self.assertEqual(ClientProfile.objects.count(), 0)


class ClientsCsrfTests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_user("csrf-clients@example.com", verified=True)
        self.profile = self.create_profile(self.user)
        self.address = create_address(self.user, **address_payload())
        self.client.force_login(self.user)

    def test_missing_or_invalid_csrf_is_refused_on_every_write(self):
        writes = (
            ("post", self.confirm_url, PF),
            ("patch", self.me_url, {"phone": "(11) 3234-5678"}),
            ("post", self.addresses_url, address_payload()),
            (
                "patch",
                self.address_url(self.address.pk),
                {"city": "Rio de Janeiro"},
            ),
            ("post", self.review_url, {"address_id": self.address.pk}),
        )
        for method, path, payload in writes:
            with self.subTest(method=method, path=path, csrf="missing"):
                response = getattr(self.client, method)(
                    path,
                    data=json.dumps(payload),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["code"], "csrf_failed")
                self.assert_private(response)

            with self.subTest(method=method, path=path, csrf="invalid"):
                response = getattr(self.client, method)(
                    path,
                    data=json.dumps(payload),
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN="invalid",
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["code"], "csrf_failed")

        self.profile.refresh_from_db()
        self.address.refresh_from_db()
        self.assertEqual(self.profile.phone, "11912345678")
        self.assertEqual(self.address.city, "São Paulo")
        self.assertEqual(Address.objects.count(), 1)

    def test_valid_csrf_allows_all_writes(self):
        confirm = self.post_json(
            self.confirm_url,
            dict(
                PF,
                phone="(11) 91234-5678",
            ),
        )
        patch_me = self.patch_json(
            self.me_url, {"phone": "(11) 3234-5678"}
        )
        create = self.post_json(
            self.addresses_url, address_payload(label="Trabalho")
        )
        patch_address = self.patch_json(
            self.address_url(self.address.pk), {"city": "Rio de Janeiro"}
        )

        self.assertEqual(confirm.status_code, 200)
        self.assertEqual(patch_me.status_code, 200)
        self.assertEqual(create.status_code, 201)
        self.assertEqual(patch_address.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.phone, "1132345678")
        self.address.refresh_from_db()
        self.assertEqual(self.address.city, "Rio de Janeiro")


class ClientsPayloadTests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_user("payload-clients@example.com", verified=True)
        self.client.force_login(self.user)

    def test_writes_require_application_json(self):
        for content_type in (
            "text/plain",
            "application/x-www-form-urlencoded",
        ):
            with self.subTest(content_type=content_type):
                response = self.client.post(
                    self.confirm_url,
                    data=json.dumps(PF),
                    content_type=content_type,
                    HTTP_X_CSRFTOKEN=self.csrf_token(),
                )
                self.assertEqual(response.status_code, 415)
                self.assertEqual(
                    response.json()["code"], "unsupported_media_type"
                )
                self.assertFalse(
                    ClientProfile.objects.filter(user=self.user).exists()
                )

    def test_patch_me_uses_the_same_content_type_and_size_guards(self):
        self.create_profile(self.user)
        text = self.client.patch(
            self.me_url,
            data=json.dumps({"phone": "(11) 3234-5678"}),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(text.status_code, 415)

        with override_settings(CLIENTS_API_MAX_BODY_BYTES=64):
            oversized = self.patch_json(
                self.me_url, {"phone": "1" * 100}
            )
        self.assertEqual(oversized.status_code, 413)
        profile = ClientProfile.objects.get(user=self.user)
        self.assertEqual(profile.phone, "11912345678")

    def test_json_content_type_with_charset_parameter_is_accepted(self):
        response = self.client.post(
            self.confirm_url,
            data=json.dumps(PF),
            content_type="application/json; charset=UTF-8",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            ClientProfile.objects.filter(user=self.user).exists()
        )

    def test_malformed_json_and_non_object_bodies_are_400(self):
        cases = (
            ('{"person_type":', "invalid_json"),
            (" ", "invalid_json"),
            ("[]", "invalid_payload"),
            ("[1, 2]", "invalid_payload"),
            ('"text"', "invalid_payload"),
            ("1", "invalid_payload"),
            ("null", "invalid_payload"),
        )
        for body, code in cases:
            with self.subTest(body=body):
                response = self.client.post(
                    self.confirm_url,
                    data=body,
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=self.csrf_token(),
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], code)
                self.assert_private(response)
                self.assertFalse(
                    ClientProfile.objects.filter(user=self.user).exists()
                )

    def test_absurdly_long_integer_literal_is_400(self):
        body = (
            '{"person_type":"PF","document":"123.456.789-09",'
            '"phone":' + "9" * 5000 + "}"
        )

        response = self.client.post(
            self.confirm_url,
            data=body,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_json")
        self.assertFalse(
            ClientProfile.objects.filter(user=self.user).exists()
        )

    def test_lone_surrogate_and_nul_text_are_400(self):
        cases = (
            (
                '{"person_type":"PF","document":"123.456.789-09",'
                '"phone":"(11) 91234-5678","full_name":"\\ud800"}'
            ),
            (
                '{"person_type":"PF","document":"123.456.789-09",'
                '"phone":"(11) 91234-5678","full_name":"\\u0000"}'
            ),
        )
        for body in cases:
            with self.subTest(body=body):
                response = self.client.post(
                    self.confirm_url,
                    data=body,
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=self.csrf_token(),
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["code"], "validation_error"
                )
                self.assertIn("full_name", response.json()["fields"])
                self.assertFalse(
                    ClientProfile.objects.filter(user=self.user).exists()
                )

    def test_unknown_fields_and_wrong_types_are_400(self):
        cases = (
            (dict(PF, unknown="value"), "non_field_errors"),
            (dict(PF, person_type=1), "person_type"),
            (dict(PF, person_type="XX"), "person_type"),
            (dict(PF, document=["52998224725"]), "document"),
            (dict(PF, full_name={"value": "Ana"}), "full_name"),
            (dict(PF, phone=True), "phone"),
        )
        for payload, field in cases:
            with self.subTest(field=field):
                response = self.post_json(self.confirm_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn(field, response.json()["fields"])
                self.assertNotIn(PF["document"], response.content.decode())
                self.assertFalse(
                    ClientProfile.objects.filter(user=self.user).exists()
                )

    @override_settings(CLIENTS_API_MAX_BODY_BYTES=128)
    def test_oversized_body_is_413_before_any_state_change(self):
        payload = dict(PF, padding="x" * 300)

        response = self.post_json(self.confirm_url, payload)

        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["code"], "payload_too_large")
        self.assertFalse(ClientProfile.objects.filter(user=self.user).exists())
        self.assertNotIn(PF["document"], response.content.decode())
        self.assert_private(response)

    def test_wrong_methods_are_405(self):
        calls = (
            ("delete", self.me_url, None),
            ("put", self.confirm_url, PF),
            ("delete", self.addresses_url, None),
            ("put", self.address_url(1), address_payload()),
        )
        for method, path, payload in calls:
            with self.subTest(method=method, path=path):
                if payload is None:
                    response = getattr(self.client, method)(
                        path, HTTP_X_CSRFTOKEN=self.csrf_token()
                    )
                else:
                    response = getattr(self, f"{method}_json")(path, payload)
                self.assertEqual(response.status_code, 405)
                self.assertEqual(
                    response.json()["code"], "method_not_allowed"
                )
                self.assert_private(response)

    def test_database_error_is_wrapped_without_row_data(self):
        error = IntegrityError(
            f"DETAIL: ({PF['document']}, {PF['full_name']})"
        )
        with patch(
            "clients.views.confirm_client_profile", side_effect=error
        ):
            response = self.post_json(self.confirm_url, PF)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "request_conflict")
        body = response.content.decode()
        self.assertNotIn(PF["document"], body)
        self.assertNotIn(PF["full_name"], body)
        self.assertFalse(
            ClientProfile.objects.filter(user=self.user).exists()
        )

    def test_errors_do_not_echo_pii_in_body_or_headers(self):
        invalid = dict(PF, document="529.982.247-24")
        response = self.post_json(self.confirm_url, invalid)
        body = response.content.decode()
        headers = " ".join(f"{key}: {value}" for key, value in response.items())

        self.assertEqual(response.status_code, 400)
        for value in (
            invalid["document"],
            invalid["full_name"],
            invalid["phone"],
            self.user.email,
        ):
            self.assertNotIn(value, body)
            self.assertNotIn(value, headers)
        self.assert_private(response)


class ClientsUnknownFieldPrivacyTests(ClientsAPITestCase):
    def setUp(self):
        super().setUp()
        self.markers = (
            PF["document"],
            "pessoa@example.com",
            "texto-arbitrario",
        )
        self.secret_values = (
            "valor-secreto-1",
            "valor-secreto-2",
            "valor-secreto-3",
        )

    def unknown_payload(self, base):
        payload = dict(base)
        for marker, value in zip(self.markers, self.secret_values):
            payload[marker] = value
        return payload

    def assert_no_markers(self, response):
        body = response.content.decode()
        for marker in self.markers:
            self.assertNotIn(marker, body)
        for value in self.secret_values:
            self.assertNotIn(value, body)
        self.assert_private(response)

    def test_confirm_unknown_fields_do_not_echo_keys_or_values(self):
        user = self.create_user(
            "unknown-confirm@example.com", verified=True
        )
        self.client.force_login(user)

        response = self.post_json(
            self.confirm_url, self.unknown_payload(PF)
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("non_field_errors", response.json()["fields"])
        self.assert_no_markers(response)
        self.assertFalse(ClientProfile.objects.filter(user=user).exists())
        self.assertEqual(ClientDocumentAudit.objects.count(), 0)

    def test_patch_profile_unknown_fields_do_not_echo_keys_or_values(self):
        user = self.create_user("unknown-patch@example.com", verified=True)
        profile = self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(
            self.me_url,
            self.unknown_payload({"phone": "(11) 3234-5678"}),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("non_field_errors", response.json()["fields"])
        self.assert_no_markers(response)
        profile.refresh_from_db()
        self.assertEqual(profile.phone, "11912345678")

    def test_create_address_unknown_fields_do_not_echo_keys_or_values(self):
        user = self.create_user(
            "unknown-address-create@example.com", verified=True
        )
        self.create_profile(user)
        self.client.force_login(user)
        before = Address.objects.count()

        response = self.post_json(
            self.addresses_url, self.unknown_payload(address_payload())
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("non_field_errors", response.json()["fields"])
        self.assert_no_markers(response)
        self.assertEqual(Address.objects.count(), before)

    def test_patch_address_unknown_fields_do_not_echo_keys_or_values(self):
        user = self.create_user(
            "unknown-address-patch@example.com", verified=True
        )
        self.create_profile(user)
        address = create_address(user, **address_payload())
        self.client.force_login(user)

        response = self.patch_json(
            self.address_url(address.pk),
            self.unknown_payload({"city": "Rio de Janeiro"}),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("non_field_errors", response.json()["fields"])
        self.assert_no_markers(response)
        address.refresh_from_db()
        self.assertEqual(address.city, "São Paulo")

    def test_known_field_error_stays_useful_without_echoing_the_value(self):
        user = self.create_user("known-field@example.com", verified=True)
        self.create_profile(user)
        self.client.force_login(user)

        response = self.patch_json(self.me_url, {"phone": "telefone-invalido"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("phone", response.json()["fields"])
        self.assertNotIn("telefone-invalido", response.content.decode())


class ErrorSerializationTests(SimpleTestCase):
    def test_validation_fields_maps_arbitrary_keys_to_non_field_errors(self):
        marker = PF["document"]

        fields = validation_fields(
            ValidationError({marker: ["mensagem controlada"]})
        )

        self.assertNotIn(marker, fields)
        self.assertIn("non_field_errors", fields)

    def test_field_error_response_maps_arbitrary_keys_to_non_field_errors(self):
        marker = "pessoa@example.com"

        response = field_error_response({marker: ["mensagem controlada"]})

        self.assertEqual(response.status_code, 400)
        self.assertNotIn(marker, response.content.decode())
        self.assertIn(
            "non_field_errors", json.loads(response.content)["fields"]
        )


class ClientsReadinessTests(ClientsAPITestCase):
    def test_authenticated_user_without_profile_is_not_ready(self):
        user = self.create_user("readiness-no-profile@example.com", verified=True)
        self.client.force_login(user)
        before = (
            ClientProfile.objects.count(),
            Address.objects.count(),
            ClientDocumentAudit.objects.count(),
        )

        response = self.client.get(self.readiness_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"ready": False, "missing": ["profile"]}
        )
        self.assertEqual(
            (
                ClientProfile.objects.count(),
                Address.objects.count(),
                ClientDocumentAudit.objects.count(),
            ),
            before,
        )
        self.assert_private(response)

    def test_profile_without_address_is_not_ready(self):
        user = self.create_user("readiness-no-address@example.com", verified=True)
        self.create_profile(user)
        self.client.force_login(user)

        response = self.client.get(self.readiness_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"ready": False, "missing": ["address"]}
        )

    def test_ready_response_has_no_pii_and_does_not_write(self):
        user = self.create_user("readiness-ready@example.com", verified=True)
        profile = self.create_profile(user)
        address = create_address(user, **address_payload())
        self.client.force_login(user)
        before = (
            ClientProfile.objects.count(),
            Address.objects.count(),
            ClientDocumentAudit.objects.count(),
        )

        response = self.client.get(self.readiness_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ready": True, "missing": []})
        body = response.content.decode()
        for value in (
            profile.document,
            profile.phone,
            profile.full_name,
            address.street,
            address.city,
            address.postal_code,
        ):
            self.assertNotIn(value, body)
        self.assertEqual(
            (
                ClientProfile.objects.count(),
                Address.objects.count(),
                ClientDocumentAudit.objects.count(),
            ),
            before,
        )
        self.assert_private(response)
