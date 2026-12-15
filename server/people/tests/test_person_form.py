import re

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from people.forms import PersonForm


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
