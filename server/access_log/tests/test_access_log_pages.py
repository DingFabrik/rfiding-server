from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from access_log.models import AccessLog, LOG_TYPE_ENABLED
from machines.models import Machine
from people.models import Person
from tokens.models import Token


class AccessLogPagesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            email="admin@example.com", password="pass"
        )
        self.client.force_login(self.user)
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.person = Person.objects.create(name="test", email="test@example.com")
        self.token = Token.objects.create(serial="456", person=self.person)
        self.log = AccessLog.objects.create(
            machine=self.machine, token=self.token, type=LOG_TYPE_ENABLED
        )

    def test_list_page(self):
        response = self.client.get(reverse("access_log:list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["access_logs"]), [self.log])
        self.assertContains(response, self.machine.get_absolute_url())
        self.assertContains(response, self.token.serial)

    def test_remote_entry_shows_the_user(self):
        user = get_user_model().objects.create_user(email="remote@example.com", name="Grace")
        AccessLog.objects.create(machine=self.machine, type=LOG_TYPE_ENABLED, remote=True, user=user)
        self.assertContains(self.client.get(reverse("access_log:list")), "Remote &middot; Grace")

    def test_pages_list_only_their_subject(self):
        other_machine = Machine.objects.create(name="other")
        other_person = Person.objects.create(name="other")
        other_token = Token.objects.create(serial="789", person=other_person)
        other_log = AccessLog.objects.create(machine=other_machine, token=other_token, type=LOG_TYPE_ENABLED)
        for name, subjects in (
            ("machine", (self.machine, other_machine)),
            ("person", (self.person, other_person)),
            ("token", (self.token, other_token)),
        ):
            for subject, log in zip(subjects, (self.log, other_log), strict=True):
                with self.subTest(page=name, subject=subject):
                    response = self.client.get(reverse(f"access_log:for-{name}", kwargs={name: subject.pk}))
                    self.assertEqual(list(response.context["access_logs"]), [log])

    def test_missing_subject_is_not_found(self):
        for name in ("machine", "person", "token"):
            with self.subTest(page=name):
                response = self.client.get(reverse(f"access_log:for-{name}", kwargs={name: 99999}))
                self.assertEqual(response.status_code, 404)

    def test_for_machine_page_hides_machine_column(self):
        response = self.client.get(
            reverse("access_log:for-machine", kwargs={"machine": self.machine.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Go to machine")
        self.assertContains(response, "Token")
        self.assertNotContains(response, "<th>Machine</th>", html=True)

    def test_for_person_page_shows_machine_and_token(self):
        response = self.client.get(
            reverse("access_log:for-person", kwargs={"person": self.person.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Go to person")
        self.assertContains(response, "<th>Machine</th>", html=True)
        self.assertContains(response, "<th>Token</th>", html=True)

    def test_for_token_page_hides_token_column(self):
        response = self.client.get(
            reverse("access_log:for-token", kwargs={"token": self.token.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Go to token")
        self.assertContains(response, "<th>Machine</th>", html=True)
        self.assertNotContains(response, "<th>Token</th>", html=True)

    def test_for_machine_page_empty_state(self):
        other_machine = Machine.objects.create(
            mac_address="11:22:33:44:55:66", hostname="empty", name="empty"
        )
        response = self.client.get(
            reverse("access_log:for-machine", kwargs={"machine": other_machine.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "has not been used yet")
