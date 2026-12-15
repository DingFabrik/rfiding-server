import re
from urllib.parse import urlencode
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from machines.models import Machine
from people.models import Person, Qualification
from people.self_service import SESSION_KEY, _expiry_rule
from users.models import RFIDingUser


def sign_in(client, person, hours=1):
    session = client.session
    session[SESSION_KEY] = {"id": person.pk, "expires": (timezone.now() + timedelta(hours=hours)).timestamp()}
    session.save()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SelfServiceFlowTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena", email="lena@example.com")

    def test_signed_in_person_skips_the_login_page(self):
        sign_in(self.client, self.person)
        self.assertRedirects(self.client.get(reverse("people:me-login")), reverse("people:me"))

    def test_deactivated_person_is_signed_out(self):
        sign_in(self.client, self.person)
        Person.objects.filter(pk=self.person.pk).update(is_active=False)
        self.assertRedirects(self.client.get(reverse("people:me")), reverse("people:me-login"))
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_deleted_person_is_signed_out(self):
        sign_in(self.client, self.person)
        self.person.delete()
        self.assertRedirects(self.client.get(reverse("people:me")), reverse("people:me-login"))

    def test_failing_mail_server_looks_the_same(self):
        with patch("people.views.send_login_code", side_effect=ConnectionRefusedError), self.assertLogs(
            "people.views", "ERROR"
        ):
            response = self.client.post(reverse("people:me-login"), {"email": "lena@example.com"})
        self.assertRedirects(response, reverse("people:me-verify"))

    def test_verify_needs_a_requested_code(self):
        for method in (self.client.get, self.client.post):
            self.assertRedirects(method(reverse("people:me-verify")), reverse("people:me-login"))

    def test_logout_without_session(self):
        self.assertRedirects(self.client.post(reverse("people:me-logout")), reverse("people:me-login"))

    def test_bad_login_input(self):
        for email in ("", "not-an-email", "a@b", "x" * 300 + "@example.com", "lena@example.com\nBcc: x@y.z"):
            self.client.post(reverse("people:me-login"), {"email": email})
        self.assertEqual(len(mail.outbox), 0)

    def test_bad_codes_never_sign_in(self):
        self.client.post(reverse("people:me-login"), {"email": "lena@example.com"})
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        # Other digit scripts pass the form's \d, but never match the code.
        wide = "".join(chr(ord(c) + 0xFF10 - ord("0")) for c in code)
        for bad in ("", "12345", "1234567", "abcdef", "' OR 1=1 --", wide):
            response = self.client.post(reverse("people:me-verify"), {"code": bad})
            self.assertEqual(response.status_code, 200, bad)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_code_for_one_address_does_not_sign_in_another(self):
        other = Person.objects.create(name="Max", email="max@example.com")
        self.client.post(reverse("people:me-login"), {"email": "lena@example.com"})
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        # Switching the pending address after receiving a code.
        self.client.post(reverse("people:me-login"), {"email": "max@example.com"})
        self.client.post(reverse("people:me-verify"), {"code": code})
        self.assertNotEqual(self.client.session.get(SESSION_KEY, {}).get("id"), other.pk)


class ExpiryRuleTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(name="m")
        self.person = Person.objects.create(name="p")
        self.now = timezone.now()

    def rule(self, unused=0, used=0, **qualification):
        self.machine.qualification_expiry_unused_days = unused
        self.machine.qualification_expiry_used_days = used
        return str(_expiry_rule(Qualification(machine=self.machine, person=self.person, **qualification), self.now))

    def test_expired_after_use(self):
        expired = {"expired": self.now, "last_used": self.now - timedelta(days=40)}
        self.assertEqual(self.rule(used=30, **expired), "Not used within 30 days")
        self.assertEqual(self.rule(**expired), "")

    def test_running_rules(self):
        later = self.now + timedelta(days=5)
        self.assertEqual(self.rule(), "")
        self.assertEqual(self.rule(expires_at=later, last_used=self.now), "")
        self.assertIn("30 days after last use", self.rule(used=30, expires_at=later, last_used=self.now))
        self.assertEqual(self.rule(expires_at=later), "")
        self.assertIn("If not used within 1 day", self.rule(unused=1, expires_at=later))


class PeopleStaffPageTests(TestCase):
    def setUp(self):
        self.client.force_login(RFIDingUser.objects.create_superuser("admin@example.com", "pw"))
        self.person = Person.objects.create(name="Ada")

    def test_list_offers_sorting(self):
        response = self.client.get(reverse("people:list"), {"sort": "-name"})
        self.assertIn("sort_choices", response.context)

    def test_edit_and_delete_pages(self):
        response = self.client.get(reverse("people:update", args=[self.person.pk]))
        self.assertTrue(response.context["can_delete"])
        self.assertIn("Ada", str(response.context["html_title"]))
        response = self.client.get(reverse("people:delete", args=[self.person.pk]))
        self.assertIn("Ada", str(response.context["html_title"]))

    def test_revoke_page(self):
        qualification = Qualification.objects.create(person=self.person, machine=Machine.objects.create(name="m"))
        url = reverse("people:revoke-qualification", args=[self.person.pk, qualification.pk])
        self.assertIn("Ada", str(self.client.get(url).context["html_title"]))
        # The qualification has to belong to the person in the URL.
        other = Person.objects.create(name="Bob")
        url = reverse("people:revoke-qualification", args=[other.pk, qualification.pk])
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertTrue(Qualification.objects.filter(pk=qualification.pk).exists())

    def test_popover(self):
        url = reverse("people:person-popover")
        self.assertContains(self.client.get(url, {"person_pk": self.person.pk}), "Ada")
        for value in ("", "x", "999", "9" * 30):
            self.assertEqual(self.client.get(url, {"person_pk": value}).status_code, 404, value)


class RevokeRedirectTests(TestCase):
    def setUp(self):
        self.client.force_login(RFIDingUser.objects.create_superuser("admin@example.com", "pw"))
        self.person = Person.objects.create(name="Ada")
        self.machine = Machine.objects.create(name="m")

    def revoke(self, next_url):
        qualification = Qualification.objects.create(person=self.person, machine=self.machine)
        url = reverse("people:revoke-qualification", args=[self.person.pk, qualification.pk])
        return self.client.post(url + "?" + urlencode({"next": next_url}))

    def test_only_local_next_urls(self):
        detail = reverse("people:detail", args=[self.person.pk])
        self.assertEqual(self.revoke("/machines/")["Location"], "/machines/")
        for evil in ("https://evil.example.com/", "//evil.example.com", "javascript:alert(1)", "/\\evil.example.com", ""):
            self.assertEqual(self.revoke(evil)["Location"], detail, evil)
