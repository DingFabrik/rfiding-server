from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from machines.models import Machine, MachineControlKey
from rest_framework import status
from rest_framework.test import APITestCase
from tokens.models import Token
from people.models import Person, Qualification


class MachineApiKeyTests(APITestCase):
    v1_url = reverse("api:machine_check")
    v2_url = reverse("api:v2:machine_check")

    def setUp(self):
        self.person = Person.objects.create(name="test", email="test@example.com")
        Token.objects.create(serial="456", person=self.person)

    def _make_qualified_machine(self, **kwargs):
        machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test", **kwargs
        )
        Qualification.objects.create(machine=machine, person=self.person)
        return machine

    def test_v2_rejects_missing_key_when_machine_has_key(self):
        self._make_qualified_machine(api_key="secret-key")
        data = {"mac_address": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v2_url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_v2_rejects_wrong_key(self):
        self._make_qualified_machine(api_key="secret-key")
        data = {"mac_address": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v2_url, data, format="json", HTTP_API_KEY="wrong-key")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_v2_accepts_correct_key(self):
        self._make_qualified_machine(api_key="secret-key")
        data = {"mac_address": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v2_url, data, format="json", HTTP_API_KEY="secret-key")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_v2_allows_no_key_when_machine_has_none(self):
        self._make_qualified_machine()
        data = {"mac_address": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v2_url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(ENFORCE_API_KEYS=True)
    def test_v2_rejects_no_key_when_enforced_and_machine_has_none(self):
        self._make_qualified_machine()
        data = {"mac_address": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v2_url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_v1_rejects_missing_key_when_machine_has_key(self):
        self._make_qualified_machine(api_key="secret-key")
        data = {"machine": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v1_url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_v1_accepts_correct_key(self):
        self._make_qualified_machine(api_key="secret-key")
        data = {"machine": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v1_url, data, format="json", HTTP_API_KEY="secret-key")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(ENFORCE_API_KEYS=True)
    def test_v1_rejects_no_key_when_enforced_and_machine_has_none(self):
        self._make_qualified_machine()
        data = {"machine": "aabbccddeeff", "tokenUid": "456"}
        response = self.client.get(self.v1_url, data, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class EveryEndpointNeedsTheKeyTests(APITestCase):
    """Every endpoint a machine calls, except registering: new machines have no key yet."""

    endpoints = (
        ("get", "api:v1:machine_check", {"machine": "aabbccddeeff", "tokenUid": "456"}),
        ("get", "api:v1:machine_config", {"machine": "aabbccddeeff"}),
        ("get", "api:v2:machine_check", {"mac_address": "aabbccddeeff", "tokenUid": "456"}),
        ("get", "api:v2:machine_config", {"mac_address": "aabbccddeeff"}),
        ("post", "api:v2:machine_config", {"mac_address": "aabbccddeeff", "firmware_version": "9"}),
        ("get", "api:v2:machine_connect", {"mac_address": "aabbccddeeff"}),
        ("get", "api:v2:machine_disable", {"mac_address": "aabbccddeeff", "tokenUid": "456"}),
        ("post", "api:v2:machine_control", {"mac_address": "aabbccddeeff", "action": "enable"}),
    )

    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", name="test", api_key="secret-key", needs_qualification=False,
            encryption_key="k", ip_address="10.0.0.1",
        )
        Token.objects.create(serial="456", person=Person.objects.create(name="test"))
        self.control_key = MachineControlKey.objects.create(machine=self.machine, purpose="test")

    def responses(self, **headers):
        for method, name, data in self.endpoints:
            if name.endswith("control"):
                data = {**data, "control_key": str(self.control_key.key)}
            with self.subTest(method=method, endpoint=name), patch("machines.api.v2.bridge") as bridge:
                yield getattr(self.client, method)(reverse(name), data, **headers), bridge

    def test_rejected_without_the_right_key(self):
        for headers in ({}, {"HTTP_API_KEY": ""}, {"HTTP_API_KEY": "wrong-key"}):
            for response, bridge in self.responses(**headers):
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(bridge.mock_calls, [])
        self.machine.refresh_from_db()
        self.assertIsNone(self.machine.firmware_version)

    def test_accepted_with_the_right_key(self):
        for response, _bridge in self.responses(HTTP_API_KEY="secret-key"):
            self.assertEqual(response.status_code, status.HTTP_200_OK)
