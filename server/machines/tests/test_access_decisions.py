"""Access decisions where several rules meet: maintenance, compartments, tokens, times.

The single rules have their own tests; these pin what wins when they combine.
"""
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from freezegun import freeze_time

from access_log.models import (
    AccessLog,
    LOG_TYPE_ENABLED,
    LOG_TYPE_OPENED,
    LOG_TYPE_UNSUCCESSFUL,
    UnsuccessfulReason,
)
from machines.api.common import run_access_check
from machines.models import Machine, MachineTime
from people.models import Person, Qualification
from space.models import SpaceState
from tokens.models import BlacklistedToken, Token, UnknownToken


class AccessCase(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            name="lathe", mac_address="aa:bb:cc:dd:ee:ff", log_unsuccessful=True
        )
        self.person = Person.objects.create(name="Ada")
        self.token = Token.objects.create(serial="04a1b2c3", person=self.person)

    def check(self, token="04a1b2c3", machine=None, compartment=None, tag_type=None):
        with self.captureOnCommitCallbacks(execute=True):
            return run_access_check(machine or self.machine, token, compartment, tag_type)

    def assertAllowed(self, result):
        self.assertEqual(result[0], 200, result)
        self.assertEqual(result[1]["access"], 1)

    def assertDenied(self, result, reason, status=403):
        self.assertEqual(result[0], status, result)
        self.assertEqual(result[1]["access"], 0)
        log = AccessLog.objects.filter(type=LOG_TYPE_UNSUCCESSFUL).latest("id")
        self.assertEqual(log.unsuccessful_reason, reason)
        return log

    def qualify(self, machine=None, **kwargs):
        kwargs.setdefault("permission_level", "always")
        return Qualification.objects.create(
            machine=machine or self.machine, person=self.person, **kwargs
        )

    def enabled_logs(self, machine=None):
        return AccessLog.objects.filter(
            machine=machine or self.machine, type__in=[LOG_TYPE_ENABLED, LOG_TYPE_OPENED]
        )


class MaintenanceTests(AccessCase):
    def setUp(self):
        super().setUp()
        self.machine.state = Machine.MachineStatus.MAINTENANCE
        self.machine.save()

    def test_qualified_non_maintainer_is_denied(self):
        qualification = self.qualify()
        log = self.assertDenied(self.check(), UnsuccessfulReason.MAINTENANCE)
        self.assertEqual(log.token, self.token)
        qualification.refresh_from_db()
        self.assertIsNone(qualification.last_used)

    def test_maintainer_qualification_allows_and_counts_as_use(self):
        qualification = self.qualify(is_maintainer=True)
        self.assertAllowed(self.check())
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.last_used)
        self.assertEqual(self.enabled_logs().count(), 1)

    def test_expired_maintainer_qualification_is_reported_as_maintenance(self):
        self.qualify(is_maintainer=True, expired=timezone.now())
        self.assertDenied(self.check(), UnsuccessfulReason.MAINTENANCE)

    def test_maintainer_qualification_still_needs_the_space_open(self):
        self.qualify(is_maintainer=True, permission_level="if_space_open")
        SpaceState.objects.create(is_open=False)
        self.assertDenied(self.check(), UnsuccessfulReason.SPACE_CLOSED)

    def test_system_maintainer_bypasses_a_blocked_qualification(self):
        self.person.is_system_maintainer = True
        self.person.save()
        qualification = self.qualify(permission_level="never")
        self.assertAllowed(self.check())
        qualification.refresh_from_db()
        # The bypass is not a use of the qualification.
        self.assertIsNone(qualification.last_used)
        self.assertEqual(self.enabled_logs().count(), 1)

    def test_system_maintainer_bypass_ignores_the_closed_space(self):
        self.person.is_system_maintainer = True
        self.person.save()
        SpaceState.objects.create(is_open=False)
        self.assertAllowed(self.check())

    def test_system_maintainer_needs_an_active_token(self):
        self.person.is_system_maintainer = True
        self.person.save()
        self.token.is_active = False
        self.token.save()
        self.assertDenied(self.check(), UnsuccessfulReason.INACTIVE_TOKEN)

    def test_blocked_open_machine_stays_blocked_for_system_maintainers(self):
        self.person.is_system_maintainer = True
        self.person.save()
        self.machine.needs_qualification = False
        self.machine.permission_level = "never"
        self.machine.save()
        self.assertDenied(self.check(), UnsuccessfulReason.MACHINE_BLOCKED)


class DenialSideEffectTests(AccessCase):
    def assertNotUsed(self, qualification):
        qualification.refresh_from_db()
        self.assertIsNone(qualification.last_used)
        self.assertFalse(self.enabled_logs().exists())

    def test_blocked(self):
        qualification = self.qualify(permission_level="never")
        self.assertDenied(self.check(), UnsuccessfulReason.QUALIFICATION_BLOCKED)
        self.assertNotUsed(qualification)

    def test_space_closed(self):
        qualification = self.qualify(permission_level="if_space_open")
        SpaceState.objects.create(is_open=False)
        self.assertDenied(self.check(), UnsuccessfulReason.SPACE_CLOSED)
        self.assertNotUsed(qualification)

    def test_expired_is_not_revived(self):
        qualification = self.qualify(expired=timezone.now() - timedelta(days=1))
        self.assertDenied(self.check(), UnsuccessfulReason.QUALIFICATION_EXPIRED)
        self.assertNotUsed(qualification)
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.expired)

    def test_tag_type_mismatch(self):
        qualification = self.qualify()
        Token.objects.filter(pk=self.token.pk).update(tag_type="mifare_classic")
        self.assertDenied(self.check(tag_type="type_2"), UnsuccessfulReason.TAG_TYPE_MISMATCH)
        self.assertNotUsed(qualification)

    def test_access_to_another_machine_does_not_count(self):
        other = Machine.objects.create(name="mill")
        qualification = self.qualify(machine=other)
        self.assertDenied(self.check(), UnsuccessfulReason.NOT_QUALIFIED)
        self.assertNotUsed(qualification)

    def test_no_space_state_counts_as_open(self):
        self.qualify(permission_level="if_space_open")
        self.assertAllowed(self.check())


class CompartmentTests(AccessCase):
    def setUp(self):
        super().setUp()
        self.locker = Machine.objects.create(
            name="locker",
            mac_address="aa:bb:cc:dd:ee:01",
            type=Machine.MachineType.LOCK_GROUP,
            log_unsuccessful=True,
        )
        self.compartment = Machine.objects.create(
            name="c1",
            type=Machine.MachineType.COMPARTMENT,
            parent=self.locker,
            compartment_id="1",
        )

    def check_compartment(self, compartment="1", **kwargs):
        return self.check(machine=self.locker, compartment=compartment, **kwargs)

    def test_compartment_of_another_locker_is_unknown(self):
        other = Machine.objects.create(name="other", type=Machine.MachineType.LOCK_GROUP)
        Machine.objects.create(
            name="c9", type=Machine.MachineType.COMPARTMENT, parent=other, compartment_id="9"
        )
        self.assertDenied(
            self.check_compartment("9"), UnsuccessfulReason.UNKNOWN_COMPARTMENT, status=404
        )

    def test_unconfigured_compartment_cannot_be_opened_with_an_empty_id(self):
        unconfigured = Machine.objects.create(
            name="c?", type=Machine.MachineType.COMPARTMENT, parent=self.locker
        )
        self.qualify(machine=unconfigured)
        self.assertDenied(
            self.check_compartment(""), UnsuccessfulReason.UNKNOWN_COMPARTMENT, status=404
        )

    def test_compartment_maintenance_is_its_own(self):
        self.qualify(machine=self.compartment)
        self.compartment.state = Machine.MachineStatus.MAINTENANCE
        self.compartment.save()
        self.assertDenied(self.check_compartment(), UnsuccessfulReason.MAINTENANCE)

    def test_locker_maintenance_does_not_lock_its_compartments(self):
        self.qualify(machine=self.compartment)
        self.locker.state = Machine.MachineStatus.MAINTENANCE
        self.locker.save()
        self.assertAllowed(self.check_compartment())

    def test_qualification_on_the_locker_does_not_open_compartments(self):
        self.qualify(machine=self.locker)
        self.assertDenied(self.check_compartment(), UnsuccessfulReason.NOT_QUALIFIED)

    def test_holiday_rule_of_the_compartment_applies(self):
        self.qualify(machine=self.compartment)
        self.locker.allowed_on_holidays = False
        self.locker.save()
        with patch("machines.api.common.is_today_holiday", return_value=True):
            self.assertAllowed(self.check_compartment())
            self.compartment.allowed_on_holidays = False
            self.compartment.save()
            self.assertDenied(self.check_compartment(), UnsuccessfulReason.HOLIDAY)

    @freeze_time("2024-04-16 20:00")  # a Tuesday
    def test_times_of_the_compartment_apply(self):
        self.qualify(machine=self.compartment)
        MachineTime.objects.create(
            machine=self.locker, weekdays="1", start_time="08:00", end_time="10:00"
        )
        self.assertAllowed(self.check_compartment())
        MachineTime.objects.create(
            machine=self.compartment, weekdays="1", start_time="08:00", end_time="10:00"
        )
        self.assertDenied(self.check_compartment(), UnsuccessfulReason.OUTSIDE_HOURS)

    def test_opening_is_logged_on_the_compartment_and_marks_its_use(self):
        qualification = self.qualify(machine=self.compartment)
        self.assertAllowed(self.check_compartment())
        self.assertEqual(self.enabled_logs(self.compartment).count(), 1)
        self.assertFalse(self.enabled_logs(self.locker).exists())
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.last_used)

    def test_unknown_token_is_stored_for_the_compartment(self):
        self.check_compartment(token="deadbeef")
        self.assertEqual(
            UnknownToken.objects.get(serial="deadbeef").machine_id, self.compartment.id
        )


class TokenStateTests(AccessCase):
    def setUp(self):
        super().setUp()
        self.qualify()

    def test_blacklisted_token_is_not_stored_as_unknown(self):
        BlacklistedToken.objects.create(serial="deadbeef")
        self.assertDenied(self.check("deadbeef"), UnsuccessfulReason.UNKNOWN_TOKEN)
        self.assertFalse(UnknownToken.objects.exists())

    @override_settings(TOKEN_ID_LEGACY_LENGTH=8)
    def test_full_uid_of_a_blacklisted_short_id_is_not_stored(self):
        BlacklistedToken.objects.create(serial="deadbeef")
        self.check("deadbeef112233")
        self.assertFalse(UnknownToken.objects.exists())

    def test_archived_token_is_inactive_and_logged_with_its_id(self):
        self.token.archive()
        log = self.assertDenied(self.check(), UnsuccessfulReason.INACTIVE_TOKEN)
        self.assertEqual(log.token, self.token)

    def test_reissued_serial_uses_the_current_token(self):
        self.token.archive()
        other = Person.objects.create(name="Bob")
        Qualification.objects.create(machine=self.machine, person=other, permission_level="always")
        Token.objects.create(serial="04a1b2c3", person=other)
        self.assertAllowed(self.check())
        self.assertEqual(self.enabled_logs().get().token.person, other)

    def test_token_of_inactive_person(self):
        self.person.is_active = False
        self.person.save()
        log = self.assertDenied(self.check(), UnsuccessfulReason.INACTIVE_TOKEN)
        self.assertEqual(log.token, self.token)

    @override_settings(TOKEN_ID_LEGACY_LENGTH=8)
    def test_deactivated_exact_serial_does_not_fall_through_to_a_prefix(self):
        self.token.is_active = False
        self.token.save()
        Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        log = self.assertDenied(self.check(), UnsuccessfulReason.INACTIVE_TOKEN)
        self.assertEqual(log.token, self.token)

    @override_settings(TOKEN_ID_LEGACY_LENGTH=8)
    def test_full_uid_upgrade_keeps_the_tag_type_check(self):
        Token.objects.filter(pk=self.token.pk).update(tag_type="mifare_classic")
        self.assertDenied(self.check("04a1b2c3d4e5f6", tag_type="type_2"), UnsuccessfulReason.TAG_TYPE_MISMATCH)
        self.token.refresh_from_db()
        # A copy with the wrong type must not get its UID stored on the token.
        self.assertEqual(self.token.serial, "04a1b2c3")


@freeze_time("2024-04-16 10:00")  # a Tuesday
class TimeWindowTests(AccessCase):
    def setUp(self):
        super().setUp()
        self.qualify()

    def window(self, start, end, weekdays="1"):
        MachineTime.objects.create(
            machine=self.machine, weekdays=weekdays, start_time=start, end_time=end
        )

    def test_start_and_end_are_inclusive(self):
        self.window("10:00", "12:00")
        self.assertAllowed(self.check())
        MachineTime.objects.all().delete()
        self.window("08:00", "10:00")
        result = self.check()
        self.assertAllowed(result)
        self.assertEqual(result[1]["workingtime"], 0)

    def test_working_time_counts_to_the_window_end(self):
        self.window("09:00", "11:30")
        result = self.check()
        self.assertEqual(result[1]["workingtime"], 90 * 60)
        self.assertEqual(result[1]["end_time"], "11:30:00")

    def test_other_weekday_denies(self):
        self.window("00:00", "23:59", weekdays="0,2,3,4,5,6")
        self.assertDenied(self.check(), UnsuccessfulReason.OUTSIDE_HOURS)

    def test_no_window_runs_until_midnight(self):
        self.assertEqual(self.check()[1]["end_time"], "23:59:59")

    def test_window_just_missed(self):
        self.window("10:01", "12:00")
        self.window("08:00", "09:59")
        self.assertDenied(self.check(), UnsuccessfulReason.OUTSIDE_HOURS)

    def test_hours_are_checked_before_the_token(self):
        # Outside hours, an unknown tag isn't stored: the check stops first.
        self.window("12:00", "13:00")
        self.assertDenied(self.check("deadbeef"), UnsuccessfulReason.OUTSIDE_HOURS)
        self.assertFalse(UnknownToken.objects.exists())
