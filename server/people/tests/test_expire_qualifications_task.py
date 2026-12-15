from datetime import timedelta
from auditlog.models import LogEntry
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time
from machines.models import Machine
from people.models import Person, Qualification
from people.tasks import expire_qualifications


class ExpireQualificationsTaskTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            qualification_expiry_unused_days=1,
        )
        self.person = Person.objects.create(name="test", email="test@example.com")

    def test_expires_due_qualification(self):
        with freeze_time(timezone.now() - timedelta(days=2)):
            qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        count = expire_qualifications()
        self.assertEqual(count, 1)
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.expired)

    def test_expiry_is_recorded_in_audit_log(self):
        with freeze_time(timezone.now() - timedelta(days=2)):
            qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        entry = LogEntry.objects.get_for_object(qualification).filter(
            action=LogEntry.Action.UPDATE
        ).latest("timestamp")
        self.assertIn("expired", entry.changes_dict)

    def test_does_not_expire_fresh_qualification(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        count = expire_qualifications()
        self.assertEqual(count, 0)
        qualification.refresh_from_db()
        self.assertIsNone(qualification.expired)

    def test_refreshes_expires_at_when_config_changes(self):
        self.machine.qualification_expiry_unused_days = None
        self.machine.save()
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        self.machine.qualification_expiry_unused_days = 30
        self.machine.save()
        expire_qualifications()
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.expires_at)
        self.assertIsNone(qualification.expired)

    def test_expires_exactly_at_the_expiry_time(self):
        now = timezone.now()
        with freeze_time(now - timedelta(days=1)):
            qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        with freeze_time(qualification.expires_at - timedelta(microseconds=1)):
            self.assertEqual(expire_qualifications(), 0)
        with freeze_time(qualification.expires_at):
            self.assertEqual(expire_qualifications(), 1)

    def test_turning_expiry_off_clears_the_date_without_expiring(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        self.machine.qualification_expiry_unused_days = 0
        self.machine.save()
        with freeze_time(timezone.now() + timedelta(days=30)):
            self.assertEqual(expire_qualifications(), 0)
        qualification.refresh_from_db()
        self.assertIsNone(qualification.expires_at)
        self.assertIsNone(qualification.expired)

    def test_expired_stays_expired_and_keeps_its_date(self):
        with freeze_time(timezone.now() - timedelta(days=2)):
            qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        qualification.refresh_from_db()
        first = qualification.expired
        self.machine.qualification_expiry_unused_days = 100
        self.machine.save()
        self.assertEqual(expire_qualifications(), 0)
        qualification.refresh_from_db()
        self.assertEqual(qualification.expired, first)

    def test_used_qualifications_follow_the_used_rule(self):
        self.machine.qualification_expiry_used_days = 10
        self.machine.save()
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        with freeze_time(timezone.now() + timedelta(days=5)):
            qualification.mark_used()
        with freeze_time(timezone.now() + timedelta(days=14)):
            self.assertEqual(expire_qualifications(), 0)
        with freeze_time(timezone.now() + timedelta(days=16)):
            self.assertEqual(expire_qualifications(), 1)

    def test_runs_over_several_batches(self):
        from unittest.mock import patch

        with freeze_time(timezone.now() - timedelta(days=2)):
            for i in range(7):
                person = Person.objects.create(name=f"p{i}", email=f"p{i}@example.com")
                Qualification.objects.create(machine=self.machine, person=person)
        with patch("people.tasks.EXPIRE_BATCH_SIZE", 3):
            self.assertEqual(expire_qualifications(), 7)
        self.assertFalse(Qualification.objects.filter(expired__isnull=True).exists())
