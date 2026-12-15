from django.test import TestCase
from machines.models import Machine
from people.models import Person, Qualification


class PersonNotifierTests(TestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.person_with_email = Person.objects.create(name="test", email="test@example.com")
        self.person_without_email = Person.objects.create(name="test2", email=None)

    def test_email_notifier_can_notify(self):
        from people.notifiers import EmailNotifier

        notifier = EmailNotifier()
        self.assertTrue(notifier.can_notify(self.person_with_email))
        self.assertFalse(notifier.can_notify(self.person_without_email))

    def test_email_notifier_uses_fallback_template(self):
        from django.core import mail

        from people.notifiers import EmailNotifier

        notifier = EmailNotifier()
        sent = notifier.send(self.person_with_email, "some_unconfigured_type")
        self.assertTrue(sent)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.person_with_email.name, mail.outbox[0].body)

    def test_slack_notifier_cannot_notify_without_contact_info(self):
        from people.notifiers import SlackNotifier

        notifier = SlackNotifier()
        self.assertFalse(notifier.can_notify(self.person_with_email))

    def test_notify_person_returns_channels_actually_sent(self):
        from people.notifications import notify_person

        sent_via = notify_person(self.person_with_email, "some_unconfigured_type")
        self.assertEqual(sent_via, ["email"])

    def test_notify_person_uses_configured_template(self):
        from django.core import mail
        from django.test import override_settings

        from people.notifiers import EmailNotifier

        templates = {
            "qualification_expiration": {
                "email": {
                    "subject": "Bye {{ machine_name }}",
                    "body": "{{ person_name }} loses access to {{ machine_name }} on {{ expires_at }}",
                },
            },
        }
        with override_settings(PERSON_NOTIFICATION_TEMPLATES=templates):
            notifier = EmailNotifier()
            notifier.send(
                self.person_with_email,
                "qualification_expiration",
                {"machine_name": "Laser Cutter", "expires_at": "2026-01-01"},
            )
        self.assertEqual(mail.outbox[0].subject, "Bye Laser Cutter")
        self.assertIn("Laser Cutter", mail.outbox[0].body)

    def test_send_qualification_expiration_notification(self):
        from django.core import mail

        qualification = Qualification.objects.create(
            machine=self.machine, person=self.person_with_email
        )
        from people.notifications import send_qualification_expiration_notification

        sent_via = send_qualification_expiration_notification(qualification)
        self.assertEqual(sent_via, ["email"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.machine.name, mail.outbox[0].body)


class NotifierEdgeCaseTests(TestCase):
    def setUp(self):
        from unittest.mock import MagicMock

        from people.notifiers import SlackNotifier

        self.notifier = SlackNotifier(settings={"SLACK_TOKEN": "xoxb-test"})
        self.notifier._client = self.client_mock = MagicMock()
        self.client_mock.users_lookupByEmail.return_value = {"user": {"id": "U1"}}
        self.client_mock.conversations_open.return_value = {"channel": {"id": "D1"}}

    def test_email_text_is_not_html_escaped(self):
        from django.core import mail

        from people.notifiers import EmailNotifier

        person = Person.objects.create(name="O'Brien & <Co>", email="o@example.com")
        EmailNotifier().send(person, "x")
        self.assertIn("O'Brien & <Co>", mail.outbox[0].body)

    def test_email_header_injection_is_refused(self):
        from django.core.mail import BadHeaderError
        from django.test import override_settings

        from people.notifiers import EmailNotifier

        person = Person.objects.create(name="Evil\nBcc: victim@example.com", email="o@example.com")
        templates = {"default": {"email": {"subject": "Hi {{ person_name }}", "body": "x"}}}
        with override_settings(PERSON_NOTIFICATION_TEMPLATES=templates), self.assertRaises(BadHeaderError):
            EmailNotifier().send(person, "x")

    def test_slack_looks_up_the_conversation_once(self):
        person = Person.objects.create(name="Ada", slack_email="ada@example.com")
        self.assertTrue(self.notifier.send(person, "x"))
        self.assertTrue(self.notifier.send(person, "x"))
        self.client_mock.users_lookupByEmail.assert_called_once_with(email="ada@example.com")
        person.refresh_from_db()
        self.assertEqual(person.slack_conversation_id, "D1")
        self.assertEqual(self.client_mock.chat_postMessage.call_args.kwargs["channel"], "D1")

    def test_slack_text_cannot_mention_or_link(self):
        person = Person.objects.create(name="<!channel> O'Brien & <https://evil|x>", slack_conversation_id="D2")
        self.notifier.send(person, "x")
        text = self.client_mock.chat_postMessage.call_args.kwargs["text"]
        self.assertIn("&lt;!channel&gt; O'Brien &amp; &lt;https://evil|x&gt;", text)

    def test_slack_without_contact(self):
        person = Person.objects.create(name="Ada")
        self.assertFalse(self.notifier.send(person, "x"))
        self.client_mock.users_lookupByEmail.assert_not_called()

    def test_slack_client_uses_the_token(self):
        from unittest.mock import patch

        from people.notifiers import SlackNotifier

        with patch("slack_sdk.WebClient") as client:
            notifier = SlackNotifier(settings={"SLACK_TOKEN": "xoxb-1"})
            self.assertIs(notifier.client, notifier.client)
        client.assert_called_once_with(token="xoxb-1")

    def test_failing_channel_does_not_stop_the_others(self):
        from unittest.mock import patch

        from people.notifications import notify_person
        from people.notifiers import EmailNotifier

        person = Person.objects.create(name="Ada", email="ada@example.com", slack_email="ada@example.com")
        self.client_mock.users_lookupByEmail.side_effect = RuntimeError("slack down")
        notifiers = [self.notifier, EmailNotifier()]
        with patch("people.notifications.get_person_notifiers", return_value=notifiers), self.assertLogs(
            "people.notifications", "ERROR"
        ):
            self.assertEqual(notify_person(person, "x"), ["email"])

    def test_enabled_channels(self):
        from unittest.mock import patch

        from people import notifications

        with patch.object(notifications, "PERSON_ENABLE_EMAIL", False), patch.object(notifications, "PERSON_ENABLE_SLACK_EMAIL", True):
            self.assertEqual([n.channel for n in notifications.get_person_notifiers()], ["slack"])
        with patch.object(notifications, "PERSON_ENABLE_EMAIL", True), patch.object(notifications, "PERSON_ENABLE_SLACK_EMAIL", False):
            self.assertEqual([n.channel for n in notifications.get_person_notifiers()], ["email"])
