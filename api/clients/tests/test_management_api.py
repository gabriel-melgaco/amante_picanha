from clients.tests.api_utils import ClientsAPITestCase, PF


class ManagementClientListTests(ClientsAPITestCase):
    url = "/api/management/clients/"

    def test_requires_admin_and_lists_registered_clients_without_exposing_documents(self):
        admin = self.create_user("admin@example.com", verified=True)
        self.grant_admin(admin)
        customer = self.create_user("ana@example.com", verified=True)
        self.create_profile(customer, PF)
        pending = self.create_user("pending@example.com")

        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.client.force_login(customer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assert_private(response)
        self.assertEqual(response.json()["count"], 2)
        clients = {item["email"]: item for item in response.json()["results"]}
        self.assertNotIn(admin.email, clients)
        self.assertEqual(clients[customer.email]["profile"]["name"], "Ana Silva")
        self.assertEqual(
            clients[customer.email]["profile"]["document_masked"],
            "***.***.***-25",
        )
        self.assertNotIn("52998224725", response.content.decode())
        self.assertIsNone(clients[pending.email]["profile"])

    def test_pagination_and_invalid_page(self):
        admin = self.create_user("admin@example.com", verified=True)
        self.grant_admin(admin)
        self.create_user("one@example.com")
        self.create_user("two@example.com")
        self.client.force_login(admin)

        first = self.client.get(self.url, {"page_size": 1})
        second = self.client.get(self.url, {"page": 2, "page_size": 1})
        self.assertEqual(first.json()["pages"], 2)
        self.assertNotEqual(
            first.json()["results"][0]["id"], second.json()["results"][0]["id"]
        )
        self.assertEqual(self.client.get(self.url, {"page": 0}).status_code, 400)
