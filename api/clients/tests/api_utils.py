import json

from accounts.tests.utils import APITestCase
from clients.services import confirm_client_profile

PF = {
    "person_type": "PF",
    "document": "529.982.247-25",
    "full_name": "Ana Silva",
    "phone": "(11) 91234-5678",
}
PJ = {
    "person_type": "PJ",
    "document": "12.ABC.345/01DE-35",
    "legal_name": "Picanha Alfa Ltda",
    "responsible_name": "Bruno Souza",
    "phone": "(11) 3234-5678",
}


def address_payload(**overrides):
    payload = {
        "postal_code": "01310-100",
        "street": "Avenida Paulista",
        "number": "1000",
        "no_number": False,
        "complement": "10o andar",
        "district": "Bela Vista",
        "city": "São Paulo",
        "state": "sp",
        "label": "Casa",
    }
    payload.update(overrides)
    return payload


class ClientsAPITestCase(APITestCase):
    me_url = "/api/clients/me/"
    confirm_url = "/api/clients/me/confirm/"
    addresses_url = "/api/clients/addresses/"
    postal_code_url = "/api/clients/postal-codes/01001000/"
    readiness_url = "/api/clients/readiness/"
    review_url = "/api/clients/pre-checkout/review/"

    def address_url(self, address_id):
        return f"{self.addresses_url}{address_id}/"

    def patch_json(self, path, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.patch(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def create_profile(self, user, payload=None):
        return confirm_client_profile(user, **(payload or PF))

    def assert_private(self, response):
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])
