from datetime import timedelta

from auditlog.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time

from base.admin import mark_inactive
from machines.models import Machine
from people.admin import mark_unexpired
from people.models import Person, Qualification
from people.tasks import expire_qualifications
from tokens.models import Token


class AdminActionTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            name="m", mac_address="aa:bb:cc:dd:ee:ff", qualification_expiry_unused_days=30
        )
        self.person = Person.objects.create(name="p")

    def test_unexpired_qualification_stays_valid_after_the_expiry_job(self):
        with freeze_time(timezone.now() - timedelta(days=100)):
            Qualification.objects.create(machine=self.machine, person=self.person)
        expire_qualifications()
        mark_unexpired(None, None, Qualification.objects.all())
        expire_qualifications()
        qualification = Qualification.objects.get()
        self.assertIsNone(qualification.expired)
        self.assertFalse(qualification.is_expired())

    def test_bulk_deactivate_is_audited(self):
        token = Token.objects.create(serial="ab", person=self.person, purpose="x")
        mark_inactive(None, None, Token.objects.all())
        token.refresh_from_db()
        self.assertFalse(token.is_active)
        self.assertTrue(
            LogEntry.objects.get_for_object(token).filter(action=LogEntry.Action.UPDATE).exists()
        )

    def test_token_admin_search(self):
        Token.objects.create(serial="ab", person=self.person, purpose="x")
        self.client.force_login(get_user_model().objects.create_superuser("a@x.de", "pw"))
        response = self.client.get("/admin/tokens/token/", {"q": "ab"})
        self.assertEqual(response.status_code, 200)


class AdminPageTests(TestCase):
    """The admin pages and actions, through the admin itself."""

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin@example.com", "pw")
        self.client.force_login(self.admin)
        machine = Machine.objects.create(name="m", mac_address="aa:bb:cc:dd:ee:ff")
        self.person = Person.objects.create(name="Ada", member_id=7)
        self.expired = Qualification.objects.create(person=self.person, machine=machine, expired=timezone.now())
        self.valid = Qualification.objects.create(person=Person.objects.create(name="Bob"), machine=machine)

    def test_expired_filter(self):
        url = "/admin/people/qualification/"
        for value, expected in (("yes", [self.expired]), ("no", [self.valid]), ("bogus", [self.valid, self.expired])):
            response = self.client.get(url, {"expired": value})
            self.assertEqual(response.status_code, 200)
            self.assertCountEqual(list(response.context["cl"].queryset), expected, value)

    def test_mark_expired_through_the_admin(self):
        response = self.client.post(
            "/admin/people/qualification/",
            {"action": "mark_expired", "_selected_action": [self.valid.pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.valid.refresh_from_db()
        self.assertIsNotNone(self.valid.expired)

    def test_generate_detail_key(self):
        self.client.post(
            "/admin/people/person/", {"action": "generate_detail_key", "_selected_action": [self.person.pk]}
        )
        self.person.refresh_from_db()
        self.assertTrue(self.person.detail_key_valid)

    def test_mark_active(self):
        from base.admin import mark_active

        Person.objects.filter(pk=self.person.pk).update(is_active=False)
        mark_active(None, None, Person.objects.filter(pk=self.person.pk))
        self.person.refresh_from_db()
        self.assertTrue(self.person.is_active)

    def test_person_admin_hides_disabled_channels(self):
        from unittest.mock import patch

        from django.contrib import admin

        from people import admin as people_admin

        with patch.object(people_admin, "PERSON_ENABLE_EMAIL", False), patch.object(
            people_admin, "PERSON_ENABLE_SLACK_EMAIL", False
        ):
            model_admin = people_admin.PersonAdmin(Person, admin.site)
        self.assertEqual(model_admin.exclude, ["slack_email", "slack_conversation_id", "email"])

    def test_str_with_member_id(self):
        self.assertEqual(str(self.person), "Ada (#7)")
