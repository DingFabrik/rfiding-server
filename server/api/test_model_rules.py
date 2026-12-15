from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from api.test_security import grant
from api.tests import authenticate
from machines.models import Machine
from people.forms import PersonForm
from people.models import Person
from users.models import RFIDingUser


class PersonEmailIgnoresCaseTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena", email="lena@example.com")
        self.user = RFIDingUser.objects.create_user("staff@example.com", password="pw")
        for codename in ("view_person", "add_person", "change_person"):
            grant(self.user, "people", codename)
        self.client = APIClient()
        authenticate(self.client, self.user)

    def test_database_refuses_same_email_in_other_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Person.objects.create(name="Other", email="Lena@Example.com")

    def test_people_without_email_are_allowed(self):
        Person.objects.create(name="A", email=None)
        Person.objects.create(name="B", email=None)

    def test_form_reports_duplicate(self):
        form = PersonForm(data={"name": "Other", "email": "LENA@example.com", "language": "en"})
        self.assertFalse(form.is_valid())

    def test_form_keeps_own_email_in_other_case(self):
        form = PersonForm(
            instance=self.person,
            data={"name": "Lena", "email": "Lena@example.com", "language": "en"},
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_api_create_refuses_duplicate(self):
        response = self.client.post(
            "/api/rest/v1/people/", {"name": "Other", "email": "LENA@example.com"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json())

    def test_api_update_refuses_taking_another_email(self):
        other = Person.objects.create(name="Other", email="other@example.com")
        response = self.client.patch(
            f"/api/rest/v1/people/{other.pk}/", {"email": "Lena@example.com"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_api_update_can_change_case_of_own_email(self):
        response = self.client.patch(
            f"/api/rest/v1/people/{self.person.pk}/", {"email": "Lena@example.com"}, format="json"
        )
        self.assertEqual(response.status_code, 200)


class MachineNotOwnParentTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(name="Locker", type=Machine.MachineType.LOCK_GROUP)
        self.user = RFIDingUser.objects.create_user("staff@example.com", password="pw")
        grant(self.user, "machines", "view_machine")
        grant(self.user, "machines", "change_machine")
        self.client = APIClient()
        authenticate(self.client, self.user)

    def test_database_refuses_own_parent(self):
        self.machine.parent = self.machine
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.machine.save()

    def test_validation_reports_own_parent(self):
        self.machine.parent = self.machine
        with self.assertRaises(ValidationError):
            self.machine.validate_constraints()

    def test_other_parent_is_fine(self):
        child = Machine.objects.create(name="Box", type=Machine.MachineType.COMPARTMENT)
        child.parent = self.machine
        child.validate_constraints()
        child.save()

    def test_api_refuses_own_parent(self):
        response = self.client.patch(
            f"/api/rest/v1/machines/{self.machine.pk}/", {"parent": self.machine.pk}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("parent", response.json())
        self.machine.refresh_from_db()
        self.assertIsNone(self.machine.parent)

    def test_api_accepts_other_parent(self):
        child = Machine.objects.create(name="Box", type=Machine.MachineType.COMPARTMENT)
        response = self.client.patch(
            f"/api/rest/v1/machines/{child.pk}/", {"parent": self.machine.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        child.refresh_from_db()
        self.assertEqual(child.parent, self.machine)
