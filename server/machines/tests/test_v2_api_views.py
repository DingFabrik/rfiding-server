from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from access_log.models import (
    LOG_TYPE_DISABLED,
    LOG_TYPE_ENABLED,
    LOG_TYPE_UNSUCCESSFUL,
    AccessLog,
    UnsuccessfulReason,
)
from machines.esphome import bridge
from machines.models import Machine, MachineControlKey, MachineRegistrationRequest
from people.models import Person
from tokens.models import Token, UnknownToken


class MachineRegisterViewTests(APITestCase):
    url = reverse("api:v2:machine_register")

    def test_registers_new_machine_request(self):
        response = self.client.post(
            self.url,
            {"mac_address": "aabbccddeeff", "hostname": "test", "ip_address": "1.2.3.4"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertFalse(response.data["registered"])
        request = MachineRegistrationRequest.objects.get()
        self.assertEqual(
            (request.mac_address, request.hostname, request.ip_address),
            ("aa:bb:cc:dd:ee:ff", "test", "1.2.3.4"),
        )

    def test_does_not_duplicate_pending_registration_requests(self):
        self.client.post(
            self.url,
            {"mac_address": "aabbccddeeff", "hostname": "test"},
            format="json",
        )
        self.client.post(
            self.url,
            {"mac_address": "aabbccddeeff", "hostname": "test"},
            format="json",
        )
        self.assertEqual(MachineRegistrationRequest.objects.count(), 1)

    def test_invalid_mac_address_is_rejected(self):
        for mac_address in ("not-a-mac", "aabbccddeeff" * 10, "aa:bb:cc:dd:ee"):
            response = self.client.post(
                self.url, {"mac_address": mac_address, "hostname": "test"}, format="json"
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, mac_address)
        self.assertFalse(MachineRegistrationRequest.objects.exists())

    def test_long_hostname_is_cut(self):
        self.client.post(
            self.url, {"mac_address": "aabbccddeeff", "hostname": "h" * 500}, format="json"
        )
        self.assertEqual(len(MachineRegistrationRequest.objects.get().hostname), 100)

    def test_existing_machine_reports_registered(self):
        Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        response = self.client.post(
            self.url,
            {"mac_address": "aabbccddeeff", "hostname": "test"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertTrue(response.data["registered"])
        self.assertFalse(MachineRegistrationRequest.objects.exists())

    def test_missing_required_parameters_is_bad_request(self):
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class MachineConnectViewTests(APITestCase):
    url = reverse("api:v2:machine_connect")

    def test_connect_notifies_the_machine_manager(self):
        machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        with patch("machines.api.v2.bridge.notify_machine_changed") as mock_send:
            response = self.client.get(
                self.url, {"mac_address": "aabbccddeeff"}, format="json"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["connected"])
        mock_send.assert_called_once_with(machine.pk)

    def test_unknown_machine_is_not_found(self):
        response = self.client.get(
            self.url, {"mac_address": "aabbccddeeff"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class RunTimerConfigTests(APITestCase):
    """Both API versions send the run timer in milliseconds."""

    def test_run_timer(self):
        for runtimer, expected in (
            (timedelta(), 0),
            (timedelta(minutes=5), 300_000),
            (timedelta(seconds=1, milliseconds=500), 1500),
            (timedelta(days=1, minutes=5), 86_700_000),
        ):
            Machine.objects.all().delete()
            Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", name="test", runtimer=runtimer)
            for url, param in (
                (reverse("api:v1:machine_config"), "machine"),
                (reverse("api:v2:machine_config"), "mac_address"),
            ):
                with self.subTest(runtimer=runtimer, url=url):
                    response = self.client.get(url, {param: "aabbccddeeff"})
                    self.assertEqual(response.data["runtimer"], expected)


class MachineConfigViewTests(APITestCase):
    url = reverse("api:v2:machine_config")

    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            runtimer=timedelta(minutes=5),
            min_power=10,
        )

    def test_get_returns_machine_config(self):
        response = self.client.get(
            self.url, {"mac_address": "aabbccddeeff"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["minPower"], 10)
        self.assertEqual(response.data["runtimer"], 5 * 60 * 1000)
        self.assertNotIn("compartments", response.data)

    def test_locker_config_lists_compartments(self):
        self.machine.type = Machine.MachineType.LOCK_GROUP
        self.machine.save()
        Machine.objects.create(
            name="Left", type="compartment", parent=self.machine, compartment_id="1"
        )
        Machine.objects.create(
            name="Right", type="compartment", parent=self.machine, compartment_id="2"
        )
        Machine.objects.create(name="No ID", type="compartment", parent=self.machine)
        response = self.client.get(
            self.url, {"mac_address": "aabbccddeeff"}, format="json"
        )
        self.assertEqual(
            response.data["compartments"],
            [{"id": "1", "name": "Left"}, {"id": "2", "name": "Right"}],
        )

    def test_post_updates_ip_address_and_firmware_version(self):
        response = self.client.post(
            self.url,
            {
                "mac_address": "aabbccddeeff",
                "ip_address": "10.0.0.5",
                "firmware_version": "1.2.3",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.ip_address, "10.0.0.5")
        self.assertEqual(self.machine.firmware_version, "1.2.3")

    def test_post_without_changes_does_not_save(self):
        with patch("machines.models.Machine.save") as mock_save:
            response = self.client.post(
                self.url, {"mac_address": "aabbccddeeff"}, format="json"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_save.assert_not_called()


class CheckMachineAccessViewV2Tests(APITestCase):
    url = reverse("api:v2:machine_check")

    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            needs_qualification=False,
        )
        self.person = Person.objects.create(name="test", email="test@example.com")
        self.token = Token.objects.create(serial="456", person=self.person)

    def test_successful_check_logs_enabled(self):
        response = self.client.get(
            self.url,
            {"mac_address": "aabbccddeeff", "tokenUid": "456"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["access"], 1)
        log = AccessLog.objects.get()
        self.assertEqual((log.type, log.machine, log.token), (LOG_TYPE_ENABLED, self.machine, self.token))

    def test_nonce_is_returned(self):
        for token, status_code in (("456", 200), ("abc", 403)):
            params = {"mac_address": "aabbccddeeff", "tokenUid": token}
            response = self.client.get(self.url, {**params, "nonce": "00c0ffee"})
            self.assertEqual(response.status_code, status_code)
            self.assertEqual(response.json()["nonce"], "00c0ffee")
            self.assertNotIn("nonce", self.client.get(self.url, params).json())

    def test_unexpected_error_is_caught_and_logs_unsuccessful(self):
        with patch(
            "machines.api.common.check_access", side_effect=RuntimeError("boom")
        ):
            response = self.client.get(
                self.url,
                {"mac_address": "aabbccddeeff", "tokenUid": "456"},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["error"], "Internal error")
        log = AccessLog.objects.get()
        self.assertEqual(
            (log.type, log.unsuccessful_reason),
            (LOG_TYPE_UNSUCCESSFUL, UnsuccessfulReason.INTERNAL_ERROR),
        )

    def test_unknown_token_id_is_saved_as_sent(self):
        self.client.get(
            self.url,
            {"mac_address": "aabbccddeeff", "tokenUid": "04a1b2c3d4e5f6"},
            format="json",
        )
        self.assertEqual(
            list(UnknownToken.objects.values_list("serial", flat=True)),
            ["04a1b2c3d4e5f6"],
        )


@override_settings(TOKEN_ID_LEGACY_LENGTH=8)
class LegacyTokenIdTests(APITestCase):
    """Firmware that sends full tag UIDs next to old firmware that sends 8 characters."""

    url = reverse("api:v2:machine_check")

    def setUp(self):
        Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            needs_qualification=False,
        )
        self.person = Person.objects.create(name="test", email="test@example.com")

    def check(self, token_id, **params):
        return self.client.get(
            self.url, {"mac_address": "aabbccddeeff", "tokenUid": token_id, **params}
        )

    def test_full_uid_matches_short_serial_and_replaces_it(self):
        token = Token.objects.create(serial="04a1b2c3", person=self.person)
        self.assertEqual(self.check("04A1B2C3D4E5F6").status_code, status.HTTP_200_OK)
        token.refresh_from_db()
        self.assertEqual(token.serial, "04a1b2c3d4e5f6")

    def test_short_id_from_old_firmware_matches_full_serial(self):
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        self.assertEqual(self.check("04A1B2C3").status_code, status.HTTP_200_OK)

    def test_short_id_matching_several_serials_is_refused(self):
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        Token.objects.create(serial="04a1b2c3aaaaaa", person=self.person)
        self.assertEqual(self.check("04A1B2C3").status_code, status.HTTP_403_FORBIDDEN)

    def test_exact_match_wins_over_prefix(self):
        Token.objects.create(serial="04a1b2c3", person=self.person, is_active=False)
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        self.assertEqual(self.check("04A1B2C3").status_code, status.HTTP_403_FORBIDDEN)

    def test_other_full_uid_with_same_start_does_not_match_full_serial(self):
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        self.assertEqual(
            self.check("04A1B2C3FFFFFF").status_code, status.HTTP_403_FORBIDDEN
        )

    @override_settings(TOKEN_ID_LEGACY_LENGTH=None)
    def test_no_prefix_match_after_the_transition(self):
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        self.assertEqual(self.check("04A1B2C3").status_code, status.HTTP_403_FORBIDDEN)
        Token.objects.create(serial="05a1b2c3", person=self.person)
        self.assertEqual(
            self.check("05A1B2C3D4E5F6").status_code, status.HTTP_403_FORBIDDEN
        )

    def test_tag_type_is_learned_then_enforced(self):
        token = Token.objects.create(serial="04a1b2c3", person=self.person)
        self.assertEqual(
            self.check("04A1B2C3", tagType="mifare_classic").status_code,
            status.HTTP_200_OK,
        )
        token.refresh_from_db()
        self.assertEqual(token.tag_type, "mifare_classic")
        self.assertEqual(
            self.check("04A1B2C3", tagType="type_2").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            AccessLog.objects.latest("timestamp").unsuccessful_reason,
            "tag_type_mismatch",
        )

    def test_unknown_tag_type_value_is_not_stored(self):
        token = Token.objects.create(serial="04a1b2c3", person=self.person)
        self.assertEqual(self.check("04A1B2C3", tagType="x").status_code, status.HTTP_200_OK)
        token.refresh_from_db()
        self.assertEqual(token.tag_type, "")

    def test_made_up_long_id_does_not_replace_short_serial(self):
        token = Token.objects.create(serial="04a1b2c3", person=self.person)
        self.check("04A1B2C3ZZ")
        token.refresh_from_db()
        self.assertEqual(token.serial, "04a1b2c3")

    def test_missing_tag_type_from_old_firmware_is_accepted(self):
        Token.objects.create(serial="04a1b2c3", person=self.person, tag_type="mifare_classic")
        self.assertEqual(self.check("04A1B2C3").status_code, status.HTTP_200_OK)


class MachineDisableViewTests(APITestCase):
    url = reverse("api:v2:machine_disable")

    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test", log_disabled=True
        )

    def test_disables_machine(self):
        response = self.client.get(
            self.url,
            {"mac_address": "aabbccddeeff", "tokenUid": "456"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        log = AccessLog.objects.get()
        self.assertEqual((log.type, log.machine), (LOG_TYPE_DISABLED, self.machine))

    def test_disables_compartment_child(self):
        compartment = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:00",
            hostname="child",
            name="child",
            parent=self.machine,
            compartment_id="1",
            log_disabled=True,
        )
        response = self.client.get(
            self.url,
            {
                "mac_address": "aabbccddeeff",
                "tokenUid": "456",
                "compartmentID": "1",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        log = AccessLog.objects.get()
        self.assertEqual((log.type, log.machine), (LOG_TYPE_DISABLED, compartment))

    def test_unknown_compartment_is_not_found(self):
        response = self.client.get(
            self.url,
            {
                "mac_address": "aabbccddeeff",
                "tokenUid": "456",
                "compartmentID": "does-not-exist",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_disable_is_logged_with_token_and_duration(self):
        person = Person.objects.create(name="Ada", email="ada@example.com")
        token = Token.objects.create(serial="abc", person=person)
        AccessLog.objects.create(
            machine=self.machine,
            token=token,
            type=LOG_TYPE_ENABLED,
            timestamp=timezone.now() - timedelta(minutes=5),
        )
        self.client.get(self.url, {"mac_address": "aabbccddeeff", "tokenUid": "ABC"})
        log = AccessLog.objects.get(type=LOG_TYPE_DISABLED)
        self.assertEqual(log.machine, self.machine)
        self.assertEqual(log.token, token)
        self.assertAlmostEqual(
            log.enabled_duration.total_seconds(), 300, delta=5
        )

    def test_disable_without_token_is_attributed_to_whoever_enabled_it(self):
        person = Person.objects.create(name="Ada", email="ada@example.com")
        token = Token.objects.create(serial="abc", person=person)
        AccessLog.objects.create(
            machine=self.machine,
            token=token,
            type=LOG_TYPE_ENABLED,
            timestamp=timezone.now() - timedelta(minutes=5),
        )
        response = self.client.get(self.url, {"mac_address": "aabbccddeeff"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        log = AccessLog.objects.get(type=LOG_TYPE_DISABLED)
        self.assertEqual((log.machine, log.token), (self.machine, token))
        self.assertAlmostEqual(log.enabled_duration.total_seconds(), 300, delta=5)


class MachineControlViewTests(APITestCase):
    url = reverse("api:v2:machine_control")

    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            ip_address="10.0.0.1",
            encryption_key="secret",
        )
        self.control_key = MachineControlKey.objects.create(
            machine=self.machine, purpose="test"
        )

    def test_rejects_machine_without_api(self):
        machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:00", hostname="noapi", name="noapi"
        )
        key = MachineControlKey.objects.create(machine=machine, purpose="test")
        response = self.client.post(
            self.url,
            {
                "mac_address": "aabbccddee00",
                "action": "enable",
                "control_key": str(key.key),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_rejects_invalid_control_key(self):
        for key in ("00000000-0000-0000-0000-000000000000", "not-a-uuid"):
            with self.subTest(key=key):
                response = self.client.post(
                    self.url,
                    {"mac_address": "aabbccddeeff", "action": "enable", "control_key": key},
                    format="json",
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_rejects_invalid_action(self):
        response = self.client.post(
            self.url + "?action=bogus",
            {
                "mac_address": "aabbccddeeff",
                "control_key": str(self.control_key.key),
                "action": "bogus",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_valid_action_is_sent_to_the_machine_manager(self):
        with patch("machines.api.v2.bridge.send_command") as mock_send:
            response = self.client.post(
                self.url + "?action=enable",
                {
                    "mac_address": "aabbccddeeff",
                    "control_key": str(self.control_key.key),
                    "action": "enable",
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_send.assert_called_once_with(self.machine.pk, "enable", None)
        log = AccessLog.objects.get()
        self.assertEqual((log.type, log.user, log.remote), (LOG_TYPE_ENABLED, None, True))

    def test_manager_unavailable_is_service_unavailable(self):
        response = self.client.post(
            self.url + "?action=enable",
            {
                "mac_address": "aabbccddeeff",
                "control_key": str(self.control_key.key),
                "action": "enable",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    def test_failed_command_is_bad_gateway(self):
        with patch(
            "machines.api.v2.bridge.send_command",
            side_effect=bridge.CommandFailed("Machine is offline"),
        ):
            response = self.client.post(
                self.url + "?action=enable",
                {
                    "mac_address": "aabbccddeeff",
                    "control_key": str(self.control_key.key),
                    "action": "enable",
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(response.data["error"], "Machine is offline")
        self.assertFalse(AccessLog.objects.exists())
