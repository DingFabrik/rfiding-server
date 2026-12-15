"""The machine check endpoints. The cases both API versions share run against each of them."""

from datetime import timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from freezegun import freeze_time
from rest_framework import status
from rest_framework.test import APITestCase

from access_log.models import AccessLog, UnsuccessfulReason
from machines.models import Machine, MachineTime
from people.models import Person, Qualification
from space.models import SpaceState
from tokens.models import Token


class CheckMachineTestCase(APITestCase):
    """A machine, and a person who is qualified for it: they get access unless a test changes something."""

    url = None
    machine_param = None

    def setUp(self):
        self.machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test")
        self.person = Person.objects.create(name="test", email="test@example.com")
        self.token = Token.objects.create(serial="456abc", person=self.person)
        self.qualification = Qualification.objects.create(machine=self.machine, person=self.person)

    def change(self, instance, **fields):
        type(instance).objects.filter(pk=instance.pk).update(**fields)

    def check(self, token="456abc", mac="aabbccddeeff", **params):
        # Repeated attempts are logged only once, and assertDenied expects the one of this check.
        AccessLog.objects.all().delete()
        return self.client.get(self.url, {self.machine_param: mac, "tokenUid": token, **params})

    def assertAllowed(self, response):
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["access"], 1)

    def assertDenied(self, response, error, reason):
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data, {"error": error, "access": 0})
        self.assertEqual(AccessLog.objects.get().unsuccessful_reason, reason)


class SharedCases:
    """Mixed into one test case per API version."""

    # Parameters

    def test_missing_machine(self):
        response = self.client.get(self.url, {"tokenUid": "456abc"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_token(self):
        response = self.client.get(self.url, {self.machine_param: "aabbccddeeff"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_mac_address_formats(self):
        for mac in ("aa:bb:cc:dd:ee:ff", "AA:BB:CC:DD:EE:FF", "aabbccddeeff", "AABBCCDDEEFF"):
            with self.subTest(mac):
                self.assertAllowed(self.check(mac=mac))

    def test_token_id_in_upper_case(self):
        self.assertAllowed(self.check("456ABC"))

    @override_settings(TOKEN_ID_LEGACY_LENGTH=8)
    def test_full_uid_matches_short_serial(self):
        self.change(self.token, serial="04a1b2c3")
        self.assertAllowed(self.check("04A1B2C3D4E5F6"))

    # Machine, token and person

    def test_unknown_machine(self):
        self.assertEqual(self.check(mac="112233445566").status_code, status.HTTP_404_NOT_FOUND)

    def test_inactive_machine(self):
        self.change(self.machine, state=Machine.MachineStatus.INACTIVE)
        self.assertEqual(self.check().status_code, status.HTTP_404_NOT_FOUND)

    def test_lock_group(self):
        self.change(self.machine, type="lock_group")
        self.assertDenied(self.check(), "Machine is a lock group", UnsuccessfulReason.LOCK_GROUP)

    def test_unknown_token(self):
        self.assertDenied(self.check("789"), "No Access!", UnsuccessfulReason.UNKNOWN_TOKEN)

    def test_inactive_token(self):
        self.change(self.token, is_active=False)
        self.assertDenied(self.check(), "No Access!", UnsuccessfulReason.INACTIVE_TOKEN)

    def test_inactive_person(self):
        self.change(self.person, is_active=False)
        self.assertDenied(self.check(), "No Access!", UnsuccessfulReason.INACTIVE_TOKEN)

    # Qualification

    def test_qualification(self):
        self.assertAllowed(self.check())

    def test_no_qualification(self):
        self.qualification.delete()
        self.assertDenied(self.check(), "No Access!", UnsuccessfulReason.NOT_QUALIFIED)

    def test_expired_qualification(self):
        self.change(self.qualification, expired=timezone.now())
        self.assertDenied(self.check(), "No Access!", UnsuccessfulReason.QUALIFICATION_EXPIRED)

    def test_access_marks_qualification_used_and_sets_expiry(self):
        self.change(self.machine, qualification_expiry_used_days=90)
        self.assertAllowed(self.check())
        self.qualification.refresh_from_db()
        self.assertIsNotNone(self.qualification.last_used)
        self.assertEqual(self.qualification.expires_at, self.qualification.last_used + timedelta(days=90))

    def test_permission_level_of_the_qualification(self):
        for level, space_open, reason in (
            ("if_space_open", True, None),
            ("if_space_open", False, UnsuccessfulReason.SPACE_CLOSED),
            ("always", False, None),
            ("never", True, UnsuccessfulReason.QUALIFICATION_BLOCKED),
        ):
            with self.subTest(level=level, space_open=space_open):
                SpaceState.objects.all().delete()
                SpaceState.objects.create(is_open=space_open)
                self.change(self.qualification, permission_level=level)
                # Only counts for machines that don't need a qualification.
                self.change(self.machine, permission_level="never")
                response = self.check()
                if reason is None:
                    self.assertAllowed(response)
                else:
                    error = "Space is closed" if level == "if_space_open" else "No Access!"
                    self.assertDenied(response, error, reason)

    def test_permission_level_of_a_machine_without_qualification(self):
        self.qualification.delete()
        for level, space_open, reason in (
            ("if_space_open", True, None),
            ("if_space_open", False, UnsuccessfulReason.SPACE_CLOSED),
            ("always", False, None),
            ("never", True, UnsuccessfulReason.MACHINE_BLOCKED),
        ):
            with self.subTest(level=level, space_open=space_open):
                SpaceState.objects.all().delete()
                SpaceState.objects.create(is_open=space_open)
                self.change(self.machine, needs_qualification=False, permission_level=level)
                response = self.check()
                if reason is None:
                    self.assertAllowed(response)
                else:
                    error = "Space is closed" if level == "if_space_open" else "No Access!"
                    self.assertDenied(response, error, reason)

    # Maintenance

    def test_maintenance_needs_a_maintainer(self):
        self.change(self.machine, state=Machine.MachineStatus.MAINTENANCE)
        self.assertDenied(self.check(), "Machine in maintenance", UnsuccessfulReason.MAINTENANCE)
        self.change(self.qualification, is_maintainer=True)
        self.assertAllowed(self.check())

    def test_maintenance_allows_system_maintainers_without_qualification(self):
        self.qualification.delete()
        for needs_qualification in (True, False):
            with self.subTest(needs_qualification=needs_qualification):
                self.change(
                    self.machine,
                    state=Machine.MachineStatus.MAINTENANCE,
                    needs_qualification=needs_qualification,
                )
                self.change(self.person, is_system_maintainer=False)
                self.assertDenied(self.check(), "Machine in maintenance", UnsuccessfulReason.MAINTENANCE)
                self.change(self.person, is_system_maintainer=True)
                self.assertAllowed(self.check())

    # Usage hours; 2024-04-16 is a Tuesday (1)

    def test_usage_hours(self):
        MachineTime.objects.create(machine=self.machine, weekdays="1,3", start_time="08:00", end_time="22:00")
        with freeze_time("2024-04-16 12:00"):
            self.assertAllowed(self.check())
        for description, now in (("too late", "2024-04-16 22:01"), ("other day", "2024-04-17 12:00")):
            with self.subTest(description), freeze_time(now):
                self.assertDenied(self.check(), "Machine is restricted", UnsuccessfulReason.OUTSIDE_HOURS)

    @freeze_time("2024-04-16 09:00")
    def test_overlapping_times_use_latest_end(self):
        MachineTime.objects.create(machine=self.machine, weekdays="1", start_time="06:00", end_time="10:00")
        MachineTime.objects.create(machine=self.machine, weekdays="1", start_time="08:00", end_time="22:00")
        self.assertEqual(self.check().data["end_time"], "22:00:00")


class V1CheckMachineTests(SharedCases, CheckMachineTestCase):
    url = reverse("api:machine_check")
    machine_param = "machine"


class V2CheckMachineTests(SharedCases, CheckMachineTestCase):
    url = reverse("api:v2:machine_check")
    machine_param = "mac_address"

    def test_compartments_need_their_own_qualification(self):
        self.change(self.machine, type="lock_group")
        first, second = (
            Machine.objects.create(name=number, type="compartment", parent=self.machine, compartment_id=number)
            for number in ("1", "2")
        )
        # The qualification for the locker doesn't count.
        self.assertDenied(self.check(compartmentID="1"), "No Access!", UnsuccessfulReason.NOT_QUALIFIED)
        Qualification.objects.create(machine=second, person=self.person)
        self.assertDenied(self.check(compartmentID="1"), "No Access!", UnsuccessfulReason.NOT_QUALIFIED)
        Qualification.objects.create(machine=first, person=self.person)
        self.assertAllowed(self.check(compartmentID="1"))
