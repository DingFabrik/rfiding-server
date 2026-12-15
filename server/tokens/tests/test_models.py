from django.db import IntegrityError, transaction
from django.test import TestCase

from machines.api.common import check_access
from machines.models import Machine
from people.models import Person
from tokens.forms import TokenForm
from tokens.models import Token, TokenType, UnknownToken
from tokens.serializers import TokenSerializer


class TokenSerialTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Test", email="test@example.com")
        self.type = TokenType.objects.create(name="Card")

    def form(self, serial):
        return TokenForm(
            data={"serial": serial, "person": self.person.pk, "is_active": True, "type": self.type.pk}
        )

    def test_upper_case_serial_matches_what_machines_send(self):
        self.form("ABCD1234").save()
        machine = Machine.objects.create(name="m", needs_qualification=False)
        # Machines lower-case the tokenUid before the check.
        self.assertEqual(check_access(machine, "abcd1234")["access"], 1)

    def test_form_rejects_second_active_token_with_same_serial(self):
        self.form("abcd1234").save()
        self.assertFalse(self.form("ABCD1234").is_valid())

    def test_api_rejects_second_active_token_with_same_serial(self):
        self.form("abcd1234").save()
        serializer = TokenSerializer(
            data={"serial": "ABCD1234", "person": self.person.pk, "purpose": "x", "type": self.type.pk}
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("serial", serializer.errors)

    def test_archived_serial_can_be_reused(self):
        self.form("abcd1234").save()
        Token.objects.get().archive()
        self.assertTrue(self.form("abcd1234").is_valid())


class UnknownTokenTests(TestCase):
    def test_one_row_per_serial_and_machine(self):
        machine = Machine.objects.create(name="m")
        UnknownToken.objects.create(serial="abcd", machine=machine)
        # Two checks of the same tag at once: get_or_create falls back to this row.
        with self.assertRaises(IntegrityError), transaction.atomic():
            UnknownToken.objects.create(serial="abcd", machine=machine)
        UnknownToken.objects.get_or_create(serial="abcd", machine=machine)
        self.assertEqual(UnknownToken.objects.count(), 1)
