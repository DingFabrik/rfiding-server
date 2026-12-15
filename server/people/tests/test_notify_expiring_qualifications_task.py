from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time
from machines.models import Machine
from people.models import Person, Qualification
from people.tasks import expire_qualifications, notify_expiring_qualifications


class NotifyExpiringQualificationsTaskTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff",
            hostname="test",
            name="test",
            qualification_expiry_unused_days=5,
        )
        self.person = Person.objects.create(name="test", email="test@example.com")

    def test_notifies_qualification_expiring_soon(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        count = notify_expiring_qualifications()
        self.assertEqual(count, 1)
        qualification.refresh_from_db()
        self.assertIsNotNone(qualification.notified_at)

    def test_does_not_notify_twice(self):
        Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        notify_expiring_qualifications()
        count = notify_expiring_qualifications()
        self.assertEqual(count, 0)

    def test_does_not_notify_far_out_expiration(self):
        self.machine.qualification_expiry_unused_days = 365
        self.machine.save()
        Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        count = notify_expiring_qualifications()
        self.assertEqual(count, 0)

    def test_does_not_notify_already_expired(self):
        with freeze_time(timezone.now() - timedelta(days=20)):
            Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        count = notify_expiring_qualifications()
        self.assertEqual(count, 0)

    def test_does_not_notify_past_expiry_before_the_job_runs(self):
        with freeze_time(timezone.now() - timedelta(days=20)):
            Qualification.objects.create(machine=self.machine, person=self.person)
        # No expire_qualifications run: `expired` is still empty.
        count = notify_expiring_qualifications()
        self.assertEqual(count, 0)

    def test_unreachable_person_is_tried_again_next_run(self):
        # Nothing was sent, so notified_at stays empty for when contact details are added.
        person = Person.objects.create(name="no contact")
        qualification = Qualification.objects.create(machine=self.machine, person=person)
        expire_qualifications()
        self.assertEqual(notify_expiring_qualifications(), 0)
        qualification.refresh_from_db()
        self.assertIsNone(qualification.notified_at)

    def test_deactivated_people_are_not_notified_until_reactivated(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        self.person.is_active = False
        self.person.save()
        self.assertEqual(notify_expiring_qualifications(), 0)
        qualification.refresh_from_db()
        self.assertIsNone(qualification.notified_at)
        self.person.is_active = True
        self.person.save()
        self.assertEqual(notify_expiring_qualifications(), 1)

    def test_inactive_machines_send_no_notice(self):
        # Using the machine is the only way to renew, and it can't be used.
        Qualification.objects.create(machine=self.machine, person=self.person)
        self.machine.state = Machine.MachineStatus.INACTIVE
        self.machine.save()
        self.assertEqual(notify_expiring_qualifications(), 0)

    def test_notification_window_edges(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        now = timezone.now()
        with freeze_time(now):
            Qualification.objects.filter(pk=qualification.pk).update(expires_at=now + timedelta(days=7, seconds=1))
            self.assertEqual(notify_expiring_qualifications(days_before=7), 0)
            Qualification.objects.filter(pk=qualification.pk).update(expires_at=now + timedelta(days=7))
            self.assertEqual(notify_expiring_qualifications(days_before=7), 1)

    def test_a_failing_channel_does_not_stop_the_others(self):
        from unittest.mock import patch

        other = Person.objects.create(name="other", email="other@example.com")
        Qualification.objects.create(machine=self.machine, person=self.person)
        Qualification.objects.create(machine=self.machine, person=other)
        sent = []

        def send(person, *args, **kwargs):
            if person == self.person:
                raise RuntimeError("smtp down")
            sent.append(person)
            return True

        with patch("people.notifiers.EmailNotifier.send", side_effect=send):
            self.assertEqual(notify_expiring_qualifications(), 1)
        self.assertEqual(sent, [other])
        self.assertIsNone(Qualification.objects.get(person=self.person).notified_at)

    def test_using_the_machine_allows_a_new_notice_later(self):
        qualification = Qualification.objects.create(machine=self.machine, person=self.person)
        notify_expiring_qualifications()
        qualification.refresh_from_db()
        qualification.mark_used()
        qualification.refresh_from_db()
        self.assertIsNone(qualification.notified_at)
