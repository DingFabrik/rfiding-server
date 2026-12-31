import re
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from access_log.models import AccessLog
from machines.models import Machine
from people.checks import check_login_fields
from people.models import Person, Qualification
from people.self_service import SESSION_KEY
from tokens.models import Token


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SelfServiceLoginTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena Vogt", email="lena@example.com")

    def request_code(self, email="lena@example.com"):
        return self.client.post(reverse("people:me-login"), {"email": email})

    def sent_code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def test_me_redirects_to_login_when_signed_out(self):
        response = self.client.get(reverse("people:me"))
        self.assertRedirects(response, reverse("people:me-login"))

    def test_request_sends_code_and_link(self):
        response = self.request_code("LENA@example.com")
        self.assertRedirects(response, reverse("people:me-verify"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["lena@example.com"])
        self.person.refresh_from_db()
        self.assertIn(self.person.get_detail_url(), mail.outbox[0].body)
        self.assertIn(self.sent_code(), mail.outbox[0].subject)

    def test_unknown_email_looks_the_same_but_sends_nothing(self):
        response = self.request_code("nobody@example.com")
        self.assertRedirects(response, reverse("people:me-verify"))
        self.assertEqual(len(mail.outbox), 0)

    def test_inactive_person_gets_no_code(self):
        self.person.is_active = False
        self.person.save()
        self.request_code()
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_is_throttled(self):
        self.request_code()
        self.request_code()
        self.assertEqual(len(mail.outbox), 1)

    def test_correct_code_signs_in(self):
        self.request_code()
        response = self.client.post(
            reverse("people:me-verify"), {"code": self.sent_code()}
        )
        self.assertRedirects(response, reverse("people:me"))
        self.assertEqual(self.client.session[SESSION_KEY]["id"], self.person.pk)

    def test_code_is_single_use(self):
        self.request_code()
        code = self.sent_code()
        self.client.post(reverse("people:me-verify"), {"code": code})
        self.assertTrue(self.client.session.get(SESSION_KEY))
        self.person.refresh_from_db()
        self.assertFalse(self.person.check_login_code(code))

    def test_wrong_code_is_rejected(self):
        self.request_code()
        wrong = "000000" if self.sent_code() != "000000" else "111111"
        response = self.client.post(reverse("people:me-verify"), {"code": wrong})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    @patch("people.models.PERSON_LOGIN_CODE_MAX_ATTEMPTS", 3)
    def test_too_many_attempts_invalidate_code(self):
        self.request_code()
        code = self.sent_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(3):
            self.client.post(reverse("people:me-verify"), {"code": wrong})
        self.client.post(reverse("people:me-verify"), {"code": code})
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    def test_expired_code_is_rejected(self):
        self.request_code()
        code = self.sent_code()
        Person.objects.filter(pk=self.person.pk).update(
            detail_key_expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.client.post(reverse("people:me-verify"), {"code": code})
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    @patch("people.models.PERSON_LOGIN_CODE_VALID_MINUTES", 5)
    def test_code_expiry_uses_configured_duration(self):
        self.person.generate_login_code()
        self.assertAlmostEqual(
            self.person.detail_key_expires_at,
            timezone.now() + timedelta(minutes=5),
            delta=timedelta(seconds=5),
        )

    def test_logout_ends_session_and_link(self):
        self.request_code()
        self.client.post(reverse("people:me-verify"), {"code": self.sent_code()})
        self.person.refresh_from_db()
        link = self.person.get_detail_url()
        response = self.client.post(reverse("people:me-logout"))
        self.assertRedirects(response, reverse("people:me-login"))
        self.assertIsNone(self.client.session.get(SESSION_KEY))
        self.assertEqual(self.client.get(link).status_code, 403)

    def test_session_expires(self):
        self.request_code()
        self.client.post(reverse("people:me-verify"), {"code": self.sent_code()})
        session = self.client.session
        session[SESSION_KEY]["expires"] = timezone.now().timestamp() - 1
        session.save()
        response = self.client.get(reverse("people:me"))
        self.assertRedirects(response, reverse("people:me-login"))


class MyQualificationsPageTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena Vogt", email="lena@example.com")
        self.instructor = Person.objects.create(name="Tobias Hahn", email="t@example.com")
        self.other = Person.objects.create(name="Someone Else", email="s@example.com")
        session = self.client.session
        session[SESSION_KEY] = {
            "id": self.person.pk,
            "expires": (timezone.now() + timedelta(hours=1)).timestamp(),
        }
        session.save()

    def qualify(self, person, name, **kwargs):
        machine = Machine.objects.create(name=name)
        return Qualification.objects.create(person=person, machine=machine, **kwargs)

    def test_shows_only_own_qualifications_sorted_by_attention(self):
        now = timezone.now()
        self.qualify(self.person, "Soldering station", instructed_by=self.instructor)
        self.qualify(self.person, "CNC router", expired=now - timedelta(days=3))
        self.qualify(self.person, "Table saw", expires_at=now + timedelta(days=22))
        self.qualify(self.other, "Not mine")

        response = self.client.get(reverse("people:me"))
        self.assertContains(response, "Lena Vogt")
        self.assertContains(response, "Tobias Hahn")
        self.assertNotContains(response, "Not mine")
        names = [row.machine.name for row in response.context["rows"]]
        self.assertEqual(names, ["Table saw", "CNC router", "Soldering station"])
        statuses = [row.status for row in response.context["rows"]]
        self.assertEqual(statuses, ["expiring", "expired", "valid"])

    def test_links_to_public_machine_pages(self):
        qualification = self.qualify(self.person, "Table saw")
        response = self.client.get(reverse("people:me"))
        self.assertContains(
            response,
            reverse("machines:detail", args=[qualification.machine.pk]) + "?public=true",
        )

    @override_settings(ENABLE_PUBLIC_MACHINE_PAGES=False)
    def test_no_machine_links_when_public_pages_disabled(self):
        qualification = self.qualify(self.person, "Table saw")
        response = self.client.get(reverse("people:me"))
        self.assertContains(response, "Table saw")
        self.assertNotContains(
            response, reverse("machines:detail", args=[qualification.machine.pk])
        )


    def test_shows_when_a_qualification_gives_access(self):
        self.qualify(self.person, "Table saw", permission_level="always")
        response = self.client.get(reverse("people:me"))
        self.assertContains(response, "Always")
        self.assertNotContains(response, "If Open")
        Qualification.objects.update(permission_level="if_space_open")
        response = self.client.get(reverse("people:me"))
        self.assertContains(response, "If Open")
        self.assertNotContains(response, "Always")

    def test_lists_only_machines_everyone_can_use(self):
        def create(name, **kwargs):
            return Machine.objects.create(
                name=name, **{"needs_qualification": False, **kwargs}
            )

        create("Always usable")
        create("Drill", permission_level="if_space_open")
        create("Restricted", needs_qualification=True)
        create("Blocked", permission_level="never")
        create("Broken", state="maintenance")
        create("Disabled", state="inactive")
        create("Locker", type="lock_group")
        create("Dust collector", type="secondary")
        response = self.client.get(reverse("people:me"))
        self.assertEqual(
            [machine.name for machine in response.context["open_machines"]],
            ["Always usable", "Drill"],
        )
        self.assertContains(response, "If Open")

    def test_unneeded_qualification_is_only_listed_as_open_machine(self):
        qualification = self.qualify(self.person, "Drill")
        Machine.objects.update(needs_qualification=False)
        response = self.client.get(reverse("people:me"))
        self.assertEqual(response.context["rows"], [])
        self.assertEqual(list(response.context["open_machines"]), [qualification.machine])

    def test_lists_own_last_accesses(self):
        machine = Machine.objects.create(name="Table saw")
        token = Token.objects.create(serial="04a1b2c3", person=self.person)
        others = Token.objects.create(serial="aaaa1111", person=self.other)
        now = timezone.now()

        def log(minutes_ago, type, token=token, **kwargs):
            return AccessLog.objects.create(
                machine=machine,
                token=token,
                type=type,
                timestamp=now - timedelta(minutes=minutes_ago),
                **kwargs,
            )

        opened = log(3, "opened")
        enabled = log(2, "enabled")
        failed = log(1, "unsuccessful", unsuccessful_reason="not_qualified")
        log(0, "disabled")
        log(0, "enabled", token=others)
        log(0, "unsuccessful", token=None)

        response = self.client.get(reverse("people:me"))
        self.assertEqual(
            list(response.context["access_logs"]), [failed, enabled, opened]
        )
        self.assertContains(response, "Last accesses")
        self.assertContains(response, "Not qualified")
        self.assertContains(response, "<td>…b2c3</td>", html=True)
        self.assertNotContains(response, token.serial)

        with patch("people.views.SELF_SERVICE_ACCESS_LOG_COUNT", 2):
            response = self.client.get(reverse("people:me"))
        self.assertEqual(list(response.context["access_logs"]), [failed, enabled])

        with patch("people.views.SELF_SERVICE_ACCESS_LOG_COUNT", 0):
            response = self.client.get(reverse("people:me"))
        self.assertNotContains(response, "Last accesses")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class LoginFieldsTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(
            name="Lena Vogt", email="lena@example.com", member_id=42
        )

    def request_code(self, **data):
        return self.client.post(reverse("people:me-login"), data)

    def assert_can_sign_in(self):
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        response = self.client.post(reverse("people:me-verify"), {"code": code})
        self.assertRedirects(response, reverse("people:me"))

    def test_email_is_the_default(self):
        form = self.client.get(reverse("people:me-login")).context["form"]
        self.assertEqual(list(form.fields), ["email"])

    @override_settings(PERSON_LOGIN_FIELDS="member_id")
    def test_member_id(self):
        page = self.client.get(reverse("people:me-login"))
        self.assertContains(page, 'name="member_id"')
        self.assertNotContains(page, 'name="email"')
        self.assertRedirects(self.request_code(member_id=42), reverse("people:me-verify"))
        self.assertEqual(mail.outbox[0].to, ["lena@example.com"])
        # The address must not be shown to whoever knows a member ID.
        self.assertNotContains(
            self.client.get(reverse("people:me-verify")), "lena@example.com"
        )
        self.assert_can_sign_in()

    @override_settings(PERSON_LOGIN_FIELDS="member_id")
    def test_member_id_without_a_match_or_address_sends_nothing(self):
        Person.objects.create(name="No address", email=None, member_id=43)
        for member_id in (43, 44, 10**30):
            with self.subTest(member_id=member_id):
                response = self.request_code(member_id=member_id)
                self.assertRedirects(response, reverse("people:me-verify"))
        self.assertEqual(self.request_code(member_id="abc").status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(PERSON_LOGIN_FIELDS="both")
    def test_both_are_required_and_must_belong_together(self):
        Person.objects.create(name="Other", email="other@example.com", member_id=43)
        page = self.client.get(reverse("people:me-login"))
        self.assertContains(page, 'name="member_id"')
        self.assertContains(page, 'name="email"')
        self.assertEqual(self.request_code(email="lena@example.com").status_code, 200)
        self.assertEqual(self.request_code(member_id=42).status_code, 200)
        self.request_code(email="lena@example.com", member_id=43)
        self.assertEqual(len(mail.outbox), 0)
        self.request_code(email="LENA@example.com", member_id=42)
        self.assertEqual(len(mail.outbox), 1)
        self.assert_can_sign_in()

    def test_invalid_setting_is_reported(self):
        self.assertEqual(check_login_fields(None), [])
        with override_settings(PERSON_LOGIN_FIELDS="phone"):
            self.assertEqual([e.id for e in check_login_fields(None)], ["people.E001"])


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ADMINS=["admin@example.com"],
)
class DisableTokenTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena <Vogt>", email="lena@example.com")
        self.other = Person.objects.create(name="Other", email="other@example.com")
        self.token = Token.objects.create(serial="04a1b2c3d4e5f6", person=self.person)
        self.url = reverse("people:me-disable-token", args=[self.token.pk])
        session = self.client.session
        session[SESSION_KEY] = {
            "id": self.person.pk,
            "expires": (timezone.now() + timedelta(hours=1)).timestamp(),
        }
        session.save()

    def is_active(self):
        self.token.refresh_from_db()
        return self.token.is_active

    def test_page_lists_own_current_tokens_without_their_serial(self):
        Token.objects.create(serial="aaaa1111", person=self.other)
        Token.objects.create(serial="bbbb2222", person=self.person).archive()
        response = self.client.get(reverse("people:me"))
        self.assertEqual(list(response.context["tokens"]), [self.token])
        self.assertContains(response, "…e5f6")
        self.assertNotContains(response, self.token.serial)
        self.assertContains(response, self.url)
        self.assertContains(response, "until it is enabled again")

    def test_disables_the_token_and_notifies_the_admins(self):
        response = self.client.post(self.url, follow=True)
        self.assertFalse(self.is_active())
        self.assertNotContains(response, self.url)
        self.assertContains(response, "Contact the staff to enable it again.")
        [message] = mail.outbox
        self.assertEqual(message.to, ["admin@example.com"])
        self.assertIn("Lena <Vogt>", message.subject)
        self.assertIn(self.token.get_absolute_url(), message.body)

        self.client.post(self.url)
        self.assertFalse(self.is_active())
        self.assertEqual(len(mail.outbox), 1)

    def test_disabled_even_if_the_email_fails(self):
        with patch("people.self_service.mail_admins", side_effect=OSError), self.assertLogs(
            "people.self_service", "ERROR"
        ):
            self.assertRedirects(self.client.post(self.url), reverse("people:me"))
        self.assertFalse(self.is_active())

    def test_get_does_not_disable(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(self.is_active())

    def assert_cannot_disable(self, token, status_code, data=None):
        url = reverse("people:me-disable-token", args=[token.pk])
        self.assertEqual(self.client.post(url, data).status_code, status_code)
        token.refresh_from_db()
        self.assertTrue(token.is_active)
        self.assertEqual(mail.outbox, [])

    def test_cannot_disable_the_token_of_someone_else(self):
        token = Token.objects.create(serial="aaaa1111", person=self.other)
        self.assert_cannot_disable(token, 404)
        # Submitted values must not decide whose token it is.
        self.assert_cannot_disable(
            token, 404, {"person": self.other.pk, "token": self.token.pk}
        )
        self.assertTrue(self.is_active())

    def test_only_the_chosen_token_is_disabled(self):
        second = Token.objects.create(serial="bbbb2222", person=self.person)
        others = Token.objects.create(serial="aaaa1111", person=self.other)
        self.client.post(self.url)
        self.assertFalse(self.is_active())
        for token in (second, others):
            token.refresh_from_db()
            self.assertTrue(token.is_active)

    def test_cannot_disable_a_token_that_was_given_to_someone_else(self):
        Token.objects.filter(pk=self.token.pk).update(person=self.other)
        self.assert_cannot_disable(self.token, 404)

    def test_staff_login_does_not_give_access_to_tokens_of_others(self):
        from users.models import RFIDingUser

        self.client.force_login(
            RFIDingUser.objects.create_superuser("staff@example.com", password="pw")
        )
        token = Token.objects.create(serial="aaaa1111", person=self.other)
        self.assert_cannot_disable(token, 404)
        # Signed in as staff only: sent to the self-service login.
        self.client.post(reverse("people:me-logout"))
        self.assert_cannot_disable(token, 302)

    def test_deactivated_person_cannot_disable_tokens(self):
        Person.objects.filter(pk=self.person.pk).update(is_active=False)
        self.assert_cannot_disable(self.token, 302)

    def test_archived_token_is_not_found(self):
        Token.objects.filter(pk=self.token.pk).update(archived=timezone.now())
        self.assert_cannot_disable(self.token, 404)

    def test_needs_a_signed_in_person(self):
        self.client.post(reverse("people:me-logout"))
        self.assertRedirects(self.client.post(self.url), reverse("people:me-login"))
        with override_settings(ENABLE_SELF_SERVICE=False):
            self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(self.is_active())


class StaffLoginPageTests(TestCase):
    def test_links_to_self_service_login(self):
        response = self.client.get(reverse("login"))
        self.assertContains(response, reverse("people:me-login"))

    @override_settings(ENABLE_SELF_SERVICE=False)
    def test_hides_self_service_link_when_disabled(self):
        response = self.client.get(reverse("login"))
        self.assertNotContains(response, reverse("people:me-login"))


@override_settings(ENABLE_SELF_SERVICE=False)
class SelfServiceDisabledTests(TestCase):
    def test_pages_not_found(self):
        person = Person.objects.create(name="Lena Vogt", email="lena@example.com")
        person.generate_detail_key()
        for url in (
            reverse("people:me"),
            reverse("people:me-login"),
            reverse("people:me-verify"),
            person.get_detail_url(),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(reverse("people:me-logout")).status_code, 404)
        self.assertEqual(
            self.client.post(reverse("people:me-login"), {"email": "lena@example.com"}).status_code,
            404,
        )


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SelfServiceSessionSafetyTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Lena Vogt", email="lena@example.com")

    def request_code(self, email="lena@example.com"):
        return self.client.post(reverse("people:me-login"), {"email": email})

    def sent_code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def verify(self, code):
        return self.client.post(reverse("people:me-verify"), {"code": code})

    def test_session_key_changes_on_sign_in(self):
        self.request_code()
        before = self.client.session.session_key
        self.verify(self.sent_code())
        self.assertNotEqual(self.client.session.session_key, before)

    def test_link_sign_in_changes_the_session_key(self):
        self.person.generate_login_code()
        self.client.get(reverse("people:me-login"))
        before = self.client.session.session_key
        self.client.get(self.person.get_detail_url())
        self.assertNotEqual(self.client.session.session_key, before)
        self.assertEqual(self.client.session[SESSION_KEY]["id"], self.person.pk)

    def test_email_is_matched_in_any_case(self):
        self.request_code("LENA@Example.COM")
        self.assertEqual(mail.outbox[0].to, ["lena@example.com"])
        self.assertRedirects(self.verify(self.sent_code()), reverse("people:me"))

    def test_new_code_replaces_the_old_code_and_link(self):
        self.request_code()
        old_code = self.sent_code()
        self.person.refresh_from_db()
        old_link = self.person.get_detail_url()
        with patch("people.models.PERSON_LOGIN_CODE_RESEND_SECONDS", 0):
            self.request_code()
        new_code = self.sent_code()
        if old_code != new_code:
            self.verify(old_code)
            self.assertIsNone(self.client.session.get(SESSION_KEY))
        self.assertEqual(self.client.get(old_link).status_code, 404)
        self.assertRedirects(self.verify(new_code), reverse("people:me"))

    def test_deactivated_between_request_and_verify(self):
        self.request_code()
        Person.objects.filter(pk=self.person.pk).update(is_active=False)
        self.verify(self.sent_code())
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    def test_code_is_bound_to_the_pending_email(self):
        other = Person.objects.create(name="Other", email="other@example.com")
        code = other.generate_login_code()
        self.request_code()  # pending e-mail is Lena's now
        self.verify(code)
        session = self.client.session.get(SESSION_KEY)
        self.assertTrue(session is None or session["id"] != other.pk)

    def test_staff_login_survives_person_sign_in_and_out(self):
        from users.models import RFIDingUser

        staff = RFIDingUser.objects.create_user("staff@example.com", password="pw")
        self.client.force_login(staff)
        self.request_code()
        self.verify(self.sent_code())
        self.assertEqual(int(self.client.session["_auth_user_id"]), staff.pk)
        self.client.post(reverse("people:me-logout"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), staff.pk)
        self.assertIsNone(self.client.session.get(SESSION_KEY))

    def test_pending_email_is_cleared_after_sign_in(self):
        self.request_code()
        self.verify(self.sent_code())
        self.client.post(reverse("people:me-logout"))
        self.assertRedirects(self.client.get(reverse("people:me-verify")), reverse("people:me-login"))

    def test_attempts_reset_with_a_new_code(self):
        self.request_code()
        code = self.sent_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            self.verify(wrong)
        with patch("people.models.PERSON_LOGIN_CODE_RESEND_SECONDS", 0):
            self.request_code()
        self.assertRedirects(self.verify(self.sent_code()), reverse("people:me"))
