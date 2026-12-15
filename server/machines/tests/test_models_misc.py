import datetime
from unittest.mock import patch

from channels.testing import WebsocketCommunicator
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from machines import checks
from machines.availability import get_availability
from machines.consumers import MachineLogConsumer
from machines.fields import WeekdayFormField
from machines.models import (
    Machine,
    MachineConnection,
    MachineControlKey,
    MachineRegistrationRequest,
    MachineTime,
)
from machines.tests.test_consumers import build_scope, grant
from users.models import RFIDingUser

WEDNESDAY_NOON = timezone.make_aware(datetime.datetime(2026, 10, 14, 12, 0))


class ModelTextTests(TestCase):
    def test_weekday_display(self):
        time = MachineTime(weekdays=[1, 3, 6], start_time=datetime.time(9), end_time=datetime.time(17))
        self.assertEqual(time.get_weekdays_display(), "Tuesday, Thursday, Sunday")
        time.weekdays = [0, 2, 4, 5]
        self.assertEqual(time.get_weekdays_display(), "Monday, Wednesday, Friday, Saturday")
        self.assertIn("Tuesday", str(MachineTime(weekdays=[1], start_time="09:00", end_time="17:00")))

    def test_weekdays_form_field(self):
        self.assertIsInstance(MachineTime._meta.get_field("weekdays").formfield(), WeekdayFormField)

    def test_str(self):
        a, b = Machine.objects.create(name="A"), Machine.objects.create(name="B")
        self.assertEqual(str(MachineConnection(primary_machine=a, secondary_machine=b)), "A -> B")
        self.assertEqual(str(MachineRegistrationRequest(mac_address="aa:bb:cc:dd:ee:ff")), "aa:bb:cc:dd:ee:ff")
        self.assertEqual(str(MachineControlKey(machine=a, purpose="door")), "door")


class AvailabilityEdgeCaseTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(name="Prusa")

    def add_time(self, weekdays, start, end):
        MachineTime.objects.create(
            machine=self.machine, weekdays=weekdays, start_time=datetime.time(*start), end_time=datetime.time(*end)
        )

    def availability(self):
        with patch("machines.availability.is_today_holiday", return_value=False):
            return get_availability(self.machine, WEDNESDAY_NOON)

    def test_maintenance_names_todays_hours(self):
        self.add_time([2], (9, 0), (17, 0))
        self.machine.state = Machine.MachineStatus.MAINTENANCE
        self.assertIn("09:00", self.availability().detail)

    def test_inactive(self):
        self.machine.state = Machine.MachineStatus.INACTIVE
        self.assertEqual(self.availability().status, "inactive")

    def test_next_opening_later_today_tomorrow_and_later(self):
        self.add_time([2], (18, 0), (20, 0))
        self.assertIn("today", self.availability().detail)
        MachineTime.objects.all().delete()
        self.add_time([3], (9, 0), (10, 0))
        self.assertIn("tomorrow", self.availability().detail)
        MachineTime.objects.all().delete()
        self.add_time([5], (9, 0), (10, 0))
        self.assertIn("Sat", self.availability().detail)

    def test_window_already_over_today_opens_next_week(self):
        self.add_time([2], (8, 0), (9, 0))
        self.assertIn("Wed", self.availability().detail)


class MachinePageTests(TestCase):
    def setUp(self):
        self.client.force_login(RFIDingUser.objects.create_superuser("admin@example.com", "pw"))

    def test_machine_without_qualification_has_no_qualification_list(self):
        machine = Machine.objects.create(name="Door", needs_qualification=False)
        response = self.client.get(reverse("machines:detail", args=[machine.pk]))
        self.assertNotIn("qualifications", response.context)

    def test_delete_pages(self):
        machine = Machine.objects.create(name="Saw")
        self.assertIn("Saw", str(self.client.get(reverse("machines:delete", args=[machine.pk])).context["html_title"]))
        request = MachineRegistrationRequest.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="h", ip_address="10.0.0.1")
        response = self.client.get(reverse("machines:delete-request", args=[request.pk]))
        self.assertIn("aa:bb:cc:dd:ee:ff", str(response.context["html_title"]))


class CheckEdgeCaseTests(SimpleTestCase):
    def test_channel_layer_backend(self):
        from types import SimpleNamespace

        # Not override_settings(CHANNEL_LAYERS=...): channels would drop its layers for later tests.
        with patch.object(checks, "settings", SimpleNamespace(CHANNEL_LAYERS={"default": {"BACKEND": "x.Layer"}})):
            self.assertEqual(checks.channel_layer_backend(), "x.Layer")
        for configured in (SimpleNamespace(CHANNEL_LAYERS={}), SimpleNamespace()):
            with patch.object(checks, "settings", configured):
                self.assertIsNone(checks.channel_layer_backend())

    @override_settings(ENABLE_CLIENT_API=False)
    def test_database_not_ready(self):
        # `check --deploy` before migrating must not crash.
        with patch.object(Machine.objects, "exclude", side_effect=DatabaseError):
            self.assertEqual(checks.check_native_api_machines(None, databases=["default"]), [])


class LogConsumerEdgeCaseTests(TransactionTestCase):
    async def test_unknown_machine_is_rejected(self):
        user = await RFIDingUser.objects.acreate(email="u@example.com")
        user = await grant(user, "view_machine_logs")
        communicator = WebsocketCommunicator(MachineLogConsumer.as_asgi(), "/ws/machines/x/logs")
        communicator.scope.update(build_scope("11:22:33:44:55:66", user))
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()
