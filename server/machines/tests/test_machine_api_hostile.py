"""The machine and space APIs are reachable without a login: malformed and hostile requests.

Each must get a 4xx answer, never a 500, and must not change or create anything it shouldn't.
"""

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.exceptions import NotFound
from rest_framework.test import APITestCase

from access_log.models import LOG_TYPE_BOOTED, AccessLog
from machines.api.common import BaseAPIView, formatted_mac, match_token
from machines.models import Machine, MachineControlKey, MachineRegistrationRequest
from people.models import Person, Qualification
from space.models import SpaceState
from tokens.models import Token, UnknownToken

MAC = "aa:bb:cc:dd:ee:ff"
ENDPOINTS = ["machine_config", "machine_register", "machine_control", "machine_check", "machine_disable", "machine_connect"]


class MalformedBodyTests(APITestCase):
    def setUp(self):
        self.machine = Machine.objects.create(mac_address=MAC, name="m")

    def test_json_bodies_that_are_not_objects(self):
        for name in ENDPOINTS:
            for body in ([1, 2], "text", 5, True):
                response = self.client.post(reverse(f"api:v2:{name}"), body, format="json")
                self.assertEqual(response.status_code, 400, (name, body))
        self.assertFalse(MachineRegistrationRequest.objects.exists())

    def test_broken_json(self):
        for name in ENDPOINTS:
            response = self.client.post(
                reverse(f"api:v2:{name}"), "{not json", content_type="application/json"
            )
            self.assertEqual(response.status_code, 400, name)

    def test_missing_or_empty_mac_address(self):
        for name in ("machine_config", "machine_check", "machine_disable", "machine_connect"):
            for params in ({}, {"mac_address": ""}, {"mac_address": "zz"}):
                response = self.client.get(reverse(f"api:v2:{name}"), {**params, "tokenUid": "ab"})
                self.assertIn(response.status_code, (400, 404), (name, params))

    def test_duplicate_mac_addresses_are_refused(self):
        # Two machines with one MAC: neither is answered for, so neither can be confused for the other.
        Machine.objects.create(mac_address=MAC, name="copy")
        response = self.client.get(reverse("api:v2:machine_config"), {"mac_address": MAC})
        self.assertEqual(response.status_code, 404)

    def test_helpers_handle_missing_values(self):
        self.assertIsNone(formatted_mac(None))
        with self.assertRaises(NotFound):
            BaseAPIView().get_machine(None)


class ReportedInfoTests(APITestCase):
    url = reverse("api:v2:machine_config")

    def setUp(self):
        self.machine = Machine.objects.create(mac_address=MAC, name="m", ip_address="10.0.0.5", firmware_version="1.0")

    def report(self, **data):
        response = self.client.post(self.url, {"mac_address": MAC, **data}, format="json")
        self.machine.refresh_from_db()
        return response

    def test_valid_values_are_stored(self):
        self.assertEqual(self.report(ip_address="10.0.0.6", firmware_version="1.1").status_code, 200)
        self.assertEqual((self.machine.ip_address, self.machine.firmware_version), ("10.0.0.6", "1.1"))
        self.report(ip_address="2001:DB8::1")
        self.assertEqual(self.machine.ip_address, "2001:db8::1")

    def test_invalid_values_are_ignored(self):
        # The machine manager connects to the stored address.
        for value in ("not-an-ip", "10.0.0.256", "evil.example.com", "x" * 5000, {"a": 1}, ["10.0.0.6"], 12, None, ""):
            self.assertEqual(self.report(ip_address=value).status_code, 200, value)
            self.assertEqual(self.machine.ip_address, "10.0.0.5", value)
        for value in ("x" * 51, {"a": 1}, 12, ""):
            self.assertEqual(self.report(firmware_version=value).status_code, 200, value)
            self.assertEqual(self.machine.firmware_version, "1.0", value)

    def test_unchanged_values_are_not_saved_again(self):
        updated = self.machine.updated
        self.report(ip_address="10.0.0.5", firmware_version="1.0")
        self.assertEqual(self.machine.updated, updated)

    def test_one_invalid_value_does_not_stop_the_other(self):
        self.report(ip_address="nope", firmware_version="2.0")
        self.assertEqual((self.machine.ip_address, self.machine.firmware_version), ("10.0.0.5", "2.0"))


class TokenInputTests(APITestCase):
    url = reverse("api:v2:machine_check")

    def setUp(self):
        self.machine = Machine.objects.create(mac_address=MAC, name="m")
        self.person = Person.objects.create(name="Ada")
        self.token = Token.objects.create(serial="04a1b2c3", person=self.person)
        Qualification.objects.create(machine=self.machine, person=self.person)

    def check(self, token, **params):
        return self.client.get(self.url, {"mac_address": MAC, "tokenUid": token, **params})

    def test_known_token_in_any_case(self):
        self.assertEqual(self.check("04A1B2C3").status_code, 200)

    def test_wildcards_and_injection_match_nothing(self):
        for token in ("%", "_", "04a1b2c%", "04a1b2c_", "' OR '1'='1", "04a1b2c3' --", "*", ".*"):
            self.assertEqual(self.check(token).status_code, 403, token)

    def test_odd_characters(self):
        for token in ("", " ", "\t", "ü" * 10, "İ", "04a1b2c3\n", "‮04a1b2c3", "😀"):
            self.assertIn(self.check(token).status_code, (400, 403), repr(token))

    def test_only_storable_unknown_tokens_are_kept(self):
        self.check("f" * 21)
        self.check("f" * 20)
        self.assertEqual(list(UnknownToken.objects.values_list("serial", flat=True)), ["f" * 20])

    def test_only_hex_ids_are_stored_as_unknown(self):
        # The unknown token pages put the serial into URLs.
        for token in ("a/b", "", " ", "<b>x</b>", "a?b", "a#b", "%2f", "..", "xyz", "04a1-b2"):
            self.check(token)
        self.assertFalse(UnknownToken.objects.exists())
        self.check("04A1B2FF")
        self.assertEqual(list(UnknownToken.objects.values_list("serial", flat=True)), ["04a1b2ff"])

    def test_repeated_unknown_tokens_are_stored_once(self):
        for _ in range(5):
            self.check("deadbeef")
        self.assertEqual(UnknownToken.objects.count(), 1)

    def test_bad_compartments(self):
        for compartment in ("", "999", "1 OR 1=1", "%", "x" * 1000):
            self.assertEqual(self.check("04a1b2c3", compartmentID=compartment).status_code, 404, compartment)

    def test_unknown_tag_types_are_ignored_not_stored(self):
        self.assertEqual(self.check("04a1b2c3", tagType="<script>").status_code, 200)
        self.token.refresh_from_db()
        self.assertFalse(self.token.tag_type)

    def test_same_tag_type_again(self):
        self.check("04a1b2c3", tagType="mifare_classic")
        self.assertEqual(self.check("04a1b2c3", tagType="mifare_classic").status_code, 200)

    @override_settings(TOKEN_ID_LEGACY_LENGTH=8)
    def test_ids_shorter_than_the_legacy_length_must_match_exactly(self):
        self.assertEqual(self.check("04a1b2").status_code, 403)
        self.assertEqual(match_token(Token.objects.all(), "04a1b2").count(), 0)


class ControlTests(APITestCase):
    url = reverse("api:v2:machine_control")

    def setUp(self):
        self.machine = Machine.objects.create(mac_address=MAC, name="m", encryption_key="k" * 44, ip_address="10.0.0.5")
        self.key = MachineControlKey.objects.create(machine=self.machine, purpose="door")

    def test_bad_control_keys(self):
        for key in ("", "x", "0" * 32, {"a": 1}, [str(self.key.key)], 2**200, True, None):
            response = self.client.post(
                self.url, {"mac_address": MAC, "action": "enable", "control_key": key}, format="json"
            )
            self.assertIn(response.status_code, (400, 403), key)

    def test_another_machines_key(self):
        other = Machine.objects.create(mac_address="11:22:33:44:55:66", name="o", encryption_key="k" * 44)
        other_key = MachineControlKey.objects.create(machine=other, purpose="x")
        response = self.client.post(
            self.url, {"mac_address": MAC, "action": "enable", "control_key": str(other_key.key)}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_bad_actions(self):
        for action in ("", "rfiding_set_config", "rfiding_authenticate", ["enable"], {"a": 1}):
            response = self.client.post(
                self.url, {"mac_address": MAC, "action": action, "control_key": str(self.key.key)}, format="json"
            )
            self.assertEqual(response.status_code, 400, action)


class V1ConfigTests(APITestCase):
    url = reverse("api:machine_config")

    def test_config_logs_the_boot(self):
        machine = Machine.objects.create(mac_address=MAC, name="m", min_power=5, log_booted=True)
        response = self.client.get(self.url, {"machine": MAC})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["minPower"], 5)
        self.assertEqual(response.data["controlParameter"], "")
        self.assertTrue(AccessLog.objects.filter(machine=machine, type=LOG_TYPE_BOOTED).exists())

    def test_unknown_machine(self):
        self.assertEqual(self.client.get(self.url, {"machine": "11:22:33:44:55:66"}).status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 400)


@override_settings(SPACE_STATE_SECRET="right")
class SpaceStateHostileTests(TestCase):
    url = reverse("api:v2:space_status")

    def setUp(self):
        cache.clear()

    def test_json_bodies_that_are_not_objects(self):
        for body in ("[1]", '"right"', "5", "null"):
            response = self.client.post(self.url, body, content_type="application/json")
            self.assertEqual(response.status_code, 403, body)
        self.assertFalse(SpaceState.objects.exists())

    def test_secret_of_the_wrong_type(self):
        for secret in (["right"], {"a": "right"}, 1, True):
            response = self.client.post(self.url, {"secret": secret, "state": "open"}, content_type="application/json")
            self.assertEqual(response.status_code, 403, secret)

    def test_bad_states(self):
        for state in ("maybe", "", ["open"], {"a": 1}, 2):
            response = self.client.post(self.url, {"secret": "right", "state": state}, content_type="application/json")
            self.assertEqual(response.status_code, 400, state)
        self.assertFalse(SpaceState.objects.exists())
