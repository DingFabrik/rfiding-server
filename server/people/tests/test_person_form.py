import re

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from people.forms import PersonForm
from people.models import Person


class PersonFormAutocompleteTests(TestCase):
    """Members' details must not be saved to the browser's autofill."""

    def test_identifying_fields_disable_autocomplete(self):
        form = PersonForm()
        for name in PersonForm.no_autocomplete_fields:
            if name in form.fields:
                self.assertEqual(form.fields[name].widget.attrs.get("autocomplete"), "off")

    def test_rendered_create_form_disables_autocomplete(self):
        user = get_user_model().objects.create_superuser(
            email="admin@example.com", password="pass"
        )
        self.client.force_login(user)
        response = self.client.get(reverse("people:create"))
        content = response.content.decode()
        for name in ("name", "email"):
            tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', content).group(0)
            self.assertIn('autocomplete="off"', tag)


class PersonFieldsTests(TestCase):
    def test_fields_follow_enabled_channels(self):
        from unittest.mock import patch

        from people import forms

        with patch.object(forms, "PERSON_ENABLE_EMAIL", False), patch.object(forms, "PERSON_ENABLE_SLACK_EMAIL", False):
            fields = forms.make_person_fields()
        self.assertNotIn("email", fields)
        self.assertNotIn("slack_email", fields)

    def test_autocomplete_off_skips_missing_fields(self):
        class NameOnlyForm(PersonForm):
            class Meta(PersonForm.Meta):
                fields = ["name"]

        self.assertEqual(NameOnlyForm().fields["name"].widget.attrs["autocomplete"], "off")


class PersonPagesTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(email="admin@example.com", password="pass"))
        self.data = {
            "name": "Ada", "email": "ada@example.com", "member_id": "7", "language": "de", "notes": "Founder",
            "is_active": "on",
        }

    def test_create(self):
        response = self.client.post(reverse("people:create"), self.data)
        person = Person.objects.get()
        self.assertRedirects(response, person.get_absolute_url())
        self.assertEqual(
            (person.name, person.email, person.member_id, person.language, person.notes, person.is_active),
            ("Ada", "ada@example.com", 7, "de", "Founder", True),
        )

    def test_update(self):
        person = Person.objects.create(name="Old", email="old@example.com")
        response = self.client.post(reverse("people:update", args=[person.pk]), {**self.data, "is_active": ""})
        self.assertRedirects(response, person.get_absolute_url())
        person.refresh_from_db()
        self.assertEqual((person.name, person.email, person.is_active), ("Ada", "ada@example.com", False))

    def test_invalid_input_is_not_saved(self):
        Person.objects.create(name="Taken", email="ada@example.com")
        for changes, field in (({"name": ""}, "name"), ({"email": "nope"}, "email"), ({}, "email")):
            response = self.client.post(reverse("people:create"), {**self.data, **changes})
            self.assertEqual(response.status_code, 200)
            self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Person.objects.count(), 1)

    def test_delete(self):
        person = Person.objects.create(name="Old")
        response = self.client.post(reverse("people:delete", args=[person.pk]))
        self.assertRedirects(response, reverse("people:list"))
        self.assertFalse(Person.objects.exists())
