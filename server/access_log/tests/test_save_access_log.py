from datetime import timedelta

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from access_log.models import LOG_TYPE_BOOTED, LOG_TYPE_DISABLED, LOG_TYPE_ENABLED, AccessLog
from access_log.tasks import anonymize_old_access_log, delete_old_access_log, save_access_log
from machines.models import Machine
from people.models import Person
from tokens.models import Token


class DisabledLogTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m", log_disabled=True
        )
        person = Person.objects.create(name="Ada", email="ada@example.com")
        self.token = Token.objects.create(serial="ada", person=person)
        self.other = Token.objects.create(serial="other", person=person)
        self.now = timezone.now()

    def log(self, log_type, token, minutes_ago):
        AccessLog.objects.create(
            machine=self.machine,
            token=token,
            type=log_type,
            timestamp=self.now - timedelta(minutes=minutes_ago),
        )

    def enabled(self, token, minutes_ago):
        self.log(LOG_TYPE_ENABLED, token, minutes_ago)

    def disable(self, token_id=None):
        save_access_log(self.machine.pk, token_id, LOG_TYPE_DISABLED, timestamp=self.now)
        return AccessLog.objects.filter(type=LOG_TYPE_DISABLED).latest("timestamp")

    def test_disable_with_token_ends_that_tokens_enable(self):
        self.enabled(self.token, 30)
        self.enabled(self.other, 10)
        log = self.disable(self.token.pk)
        self.assertEqual(log.token, self.token)
        self.assertEqual(log.enabled_duration, timedelta(minutes=30))

    def test_disable_without_token_is_attributed_to_the_last_enable(self):
        self.enabled(self.other, 30)
        self.enabled(self.token, 10)
        log = self.disable()
        self.assertEqual(log.token, self.token)
        self.assertEqual(log.enabled_duration, timedelta(minutes=10))

    def test_enable_that_was_already_disabled_is_not_attributed_again(self):
        self.enabled(self.token, 10)
        self.log(LOG_TYPE_DISABLED, self.token, 5)
        log = self.disable()
        self.assertIsNone(log.token)
        self.assertIsNone(log.enabled_duration)

    def test_enable_already_ended_by_that_token_is_not_counted_twice(self):
        # Usage statistics sum the durations: one enable is one session.
        self.enabled(self.token, 30)
        self.log(LOG_TYPE_DISABLED, self.token, 20)
        log = self.disable(self.token.pk)
        self.assertEqual(log.token, self.token)
        self.assertIsNone(log.enabled_duration)

    def test_late_task_keeps_its_duration_when_a_later_session_is_saved_first(self):
        for token_id in (self.token.pk, None):
            AccessLog.objects.all().delete()
            self.enabled(self.token, 30)
            self.enabled(self.token, -10)
            self.log(LOG_TYPE_DISABLED, self.token, -20)
            self.disable(token_id)
            log = AccessLog.objects.get(type=LOG_TYPE_DISABLED, timestamp=self.now)
            self.assertEqual(log.enabled_duration, timedelta(minutes=30), token_id)

    def test_another_tokens_disable_does_not_end_this_tokens_enable(self):
        self.enabled(self.token, 30)
        self.log(LOG_TYPE_DISABLED, self.other, 20)
        log = self.disable(self.token.pk)
        self.assertEqual(log.enabled_duration, timedelta(minutes=30))

    def test_stale_enable_is_not_attributed(self):
        self.enabled(self.token, 60 * 24)
        log = self.disable()
        self.assertIsNone(log.token)

    def test_enable_after_the_disable_is_ignored(self):
        # The task for this disable runs late, after the next enable was saved.
        self.enabled(self.token, 30)
        self.enabled(self.token, -5)
        log = self.disable(self.token.pk)
        self.assertEqual(log.enabled_duration, timedelta(minutes=30))

    def test_enable_after_the_disable_is_ignored_without_token(self):
        self.enabled(self.token, 20)
        self.enabled(self.other, -5)
        log = self.disable()
        self.assertEqual(log.token, self.token)
        self.assertEqual(log.enabled_duration, timedelta(minutes=20))

    def test_too_long_duration_is_not_stored(self):
        # With a token, even an old enable is attributed, but not as hours of use.
        self.enabled(self.token, 60 * 24)
        log = self.disable(self.token.pk)
        self.assertEqual(log.token, self.token)
        self.assertIsNone(log.enabled_duration)

    def test_disable_without_any_enable(self):
        log = self.disable(self.token.pk)
        self.assertEqual(log.token, self.token)
        self.assertIsNone(log.enabled_duration)

    def test_disable_without_token_or_any_enable(self):
        log = self.disable()
        self.assertIsNone(log.token)
        self.assertIsNone(log.enabled_duration)

    def test_accepts_a_machine_instead_of_its_id(self):
        save_access_log(self.machine, self.token.pk, LOG_TYPE_ENABLED, timestamp=self.now)
        self.assertTrue(AccessLog.objects.filter(type=LOG_TYPE_ENABLED, token=self.token).exists())

    def test_str(self):
        self.enabled(self.token, 0)
        self.assertEqual(str(AccessLog.objects.get()), f"{self.now} ada m")

    def test_nothing_is_logged_unless_the_machine_logs_disables(self):
        self.machine.log_disabled = False
        self.machine.save()
        save_access_log(self.machine.pk, None, LOG_TYPE_DISABLED, timestamp=self.now)
        self.assertFalse(AccessLog.objects.filter(type=LOG_TYPE_DISABLED).exists())


class TimestampTests(TestCase):
    def test_log_keeps_the_time_of_the_event(self):
        machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m")
        # E.g. a Celery task that ran late because it was retried.
        event_time = timezone.now() - timedelta(minutes=10)
        save_access_log(machine.pk, None, LOG_TYPE_BOOTED, timestamp=event_time)
        self.assertEqual(AccessLog.objects.get().timestamp, event_time)

    def test_late_duplicates_are_skipped(self):
        machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m")
        event_time = timezone.now() - timedelta(minutes=10)
        save_access_log(machine.pk, None, LOG_TYPE_BOOTED, timestamp=event_time)
        save_access_log(
            machine.pk, None, LOG_TYPE_BOOTED, timestamp=event_time + timedelta(seconds=2)
        )
        self.assertEqual(AccessLog.objects.count(), 1)

    def test_late_event_is_not_dropped_for_a_newer_one(self):
        machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m")
        now = timezone.now()
        save_access_log(machine.pk, None, LOG_TYPE_BOOTED, timestamp=now)
        save_access_log(machine.pk, None, LOG_TYPE_BOOTED, timestamp=now - timedelta(minutes=1))
        self.assertEqual(AccessLog.objects.count(), 2)

    def test_timestamp_defaults_to_now(self):
        machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m")
        before = timezone.now()
        log = AccessLog.objects.create(machine=machine, type=LOG_TYPE_BOOTED)
        self.assertGreaterEqual(log.timestamp, before)


class BrokerFailureTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m",
            needs_qualification=False, log_enabled=True, log_unsuccessful=True,
        )
        person = Person.objects.create(name="Ada", email="ada@example.com")
        Token.objects.create(serial="ada", person=person)

    def test_access_is_granted_when_the_log_cannot_be_queued(self):
        with patch(
            "access_log.tasks.save_access_log.delay", side_effect=ConnectionError
        ), self.assertLogs("access_log.tasks", "ERROR"):
            response = self.client.get(
                reverse("api:v2:machine_check"),
                {"mac_address": "aabbccddeeff", "tokenUid": "ada"},
            )
        self.assertEqual(response.status_code, 200)

    def test_deleted_machine_is_ignored(self):
        pk = self.machine.pk
        self.machine.delete()
        save_access_log(pk, None, LOG_TYPE_BOOTED)
        self.assertFalse(AccessLog.objects.exists())


class RetentionTests(TestCase):
    """The tasks that delete or anonymize old logs: they must touch only old ones."""

    def setUp(self):
        self.machine = Machine.objects.create(mac_address="aa:bb:cc:dd:ee:ff", name="m")
        person = Person.objects.create(name="Ada")
        self.token = Token.objects.create(serial="ada", person=person)
        now = timezone.now()
        self.old = AccessLog.objects.create(
            machine=self.machine, token=self.token, type=LOG_TYPE_ENABLED, timestamp=now - timedelta(days=31)
        )
        self.recent = AccessLog.objects.create(
            machine=self.machine, token=self.token, type=LOG_TYPE_ENABLED, timestamp=now - timedelta(days=29)
        )

    def test_delete_old(self):
        with patch("access_log.tasks.delete_days", 30):
            delete_old_access_log()
        self.assertEqual(list(AccessLog.objects.all()), [self.recent])
        # People and tokens stay.
        self.assertTrue(Token.objects.filter(pk=self.token.pk).exists())

    def test_anonymize_old(self):
        user = get_user_model().objects.create_user(email="ada@example.com")
        AccessLog.objects.update(user=user)
        with patch("access_log.tasks.anonymize_days", 30):
            anonymize_old_access_log()
        self.old.refresh_from_db()
        self.recent.refresh_from_db()
        self.assertIsNone(self.old.token)
        self.assertEqual(self.recent.token, self.token)
        self.assertIsNone(self.old.user)
        self.assertEqual(self.recent.user, user)
        # Anonymized, not deleted: the statistics keep their counts.
        self.assertEqual(AccessLog.objects.count(), 2)

    def test_unset_retention_refuses_to_run(self):
        # 0 or less would otherwise mean "everything older than now (or later)".
        for days in (0, -1):
            with patch("access_log.tasks.delete_days", days), self.assertRaises(ImproperlyConfigured):
                delete_old_access_log()
            with patch("access_log.tasks.anonymize_days", days), self.assertRaises(ImproperlyConfigured):
                anonymize_old_access_log()
        self.assertEqual(AccessLog.objects.filter(token__isnull=False).count(), 2)
