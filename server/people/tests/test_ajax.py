from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from machines.models import Machine
from people.models import Person, Qualification

User = get_user_model()


class PersonAutocompleteViewTests(TestCase):
    url = reverse("people:autocomplete")

    def setUp(self):
        self.user = User.objects.create_superuser(
            email="admin@example.com", password="pass"
        )
        self.client.force_login(self.user)
        self.person = Person.objects.create(name="Alice", email="alice@example.com")
        self.inactive = Person.objects.create(
            name="Bob", email="bob@example.com", is_active=False
        )

    def test_requires_permission(self):
        self.client.logout()
        anonymous_response = self.client.get(self.url, {"term": "Alice"})
        self.assertEqual(anonymous_response.status_code, 302)

    def test_empty_term_returns_no_results(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["people"]), [])
        self.assertNotContains(response, "person-result-row")

    def test_matches_by_name(self):
        response = self.client.get(self.url, {"term": "Ali"})
        self.assertEqual(list(response.context["people"]), [self.person])
        self.assertContains(response, f'data-id="{self.person.id}"')
        self.assertContains(response, 'data-label="Alice (alice@example.com)"')

    def test_matches_by_email(self):
        response = self.client.get(self.url, {"term": "alice@example"})
        self.assertEqual(list(response.context["people"]), [self.person])

    def test_excludes_inactive_people(self):
        response = self.client.get(self.url, {"term": "Bob"})
        self.assertEqual(list(response.context["people"]), [])
        self.assertContains(response, "No matches.")

    def test_result_limit(self):
        for i in range(25):
            Person.objects.create(name=f"Term{i}", email=f"term{i}@example.com")
        response = self.client.get(self.url, {"term": "Term"})
        self.assertEqual(len(response.context["people"]), 20)


class QualifyablePersonAutocompleteViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            email="admin@example.com", password="pass"
        )
        self.client.force_login(self.user)
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.qualified = Person.objects.create(name="Qualified", email="q@example.com")
        Qualification.objects.create(person=self.qualified, machine=self.machine)
        self.unqualified = Person.objects.create(
            name="Unqualified", email="u@example.com"
        )
        self.url = reverse(
            "people:autocomplete-qualifyable", kwargs={"machine": self.machine.pk}
        )

    def test_excludes_already_qualified_people(self):
        response = self.client.get(self.url, {"term": "ualified"})
        self.assertNotContains(response, "Qualified (q@example.com)")
        self.assertContains(response, "Unqualified (u@example.com)")

    def test_blank_term_returns_empty_fragment(self):
        for term in ("", "   "):
            response = self.client.get(self.url, {"term": term})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"")

    def test_person_without_member_id_or_email_has_no_none_label(self):
        Person.objects.create(name="Nomail", email=None, member_id=None)
        response = self.client.get(self.url, {"term": "Nomail"})
        self.assertContains(response, 'data-label="Nomail"')
        self.assertNotContains(response, "None")

    def test_ignores_malformed_selected_ids(self):
        response = self.client.get(
            self.url, {"term": "Unqualified", "person_ids": ["", "abc"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unqualified (u@example.com)")

    def test_excludes_already_selected_people(self):
        response = self.client.get(
            self.url, {"term": "Unqualified", "person_ids": [str(self.unqualified.pk)]}
        )
        self.assertNotContains(response, "Unqualified (u@example.com)")

    def test_requires_permission(self):
        self.client.logout()
        response = self.client.get(self.url, {"term": "ualified"})
        self.assertEqual(response.status_code, 302)


class InstructorAutocompleteViewTests(TestCase):
    url = reverse_lazy("people:autocomplete-instructor")

    def setUp(self):
        self.client.force_login(
            User.objects.create_superuser(email="admin@example.com", password="pass")
        )
        self.machine = Machine.objects.create(name="Laser")
        self.other_machine = Machine.objects.create(name="Mill")
        self.instructor = self.qualify("Ann Teacher", is_instructor=True)
        self.qualified = self.qualify("Bob User")

    def qualify(self, name, machine=None, **fields):
        person = Person.objects.create(name=name, email=f"{name.split()[0]}@example.com")
        Qualification.objects.create(
            person=person, machine=machine or self.machine, **fields
        )
        return person

    def names(self, term, *machines):
        response = self.client.get(
            self.url, {"term": term, "machine_ids": [m.pk for m in machines]}
        )
        self.assertEqual(response.status_code, 200)
        return [person.name for person in response.context["people"]]

    def test_suggests_only_instructors_when_one_matches(self):
        self.assertEqual(self.names("example.com", self.machine), ["Ann Teacher"])
        self.assertEqual(self.names("", self.machine), ["Ann Teacher"])

    def test_falls_back_to_qualified_people(self):
        self.assertEqual(self.names("bob", self.machine), ["Bob User"])

    def test_ignores_people_who_cannot_instruct_on_the_machine(self):
        self.qualify("Cleo Elsewhere", machine=self.other_machine)
        self.qualify("Dan Expired", expired=timezone.now())
        self.qualify("Eve Overdue", expires_at=timezone.now())
        inactive = self.qualify("Finn Inactive")
        Person.objects.filter(pk=inactive.pk).update(is_active=False)
        Person.objects.create(name="Gus Unqualified", email="gus@example.com")
        for term in ("Cleo", "Dan", "Eve", "Finn", "Gus"):
            self.assertEqual(self.names(term, self.machine), [], term)

    def test_no_machine_gives_no_suggestions(self):
        self.assertEqual(self.names("Ann"), [])

    def test_rows_tell_which_machines_the_role_is_missing_for(self):
        Qualification.objects.create(person=self.instructor, machine=self.other_machine)
        response = self.client.get(
            self.url, {"term": "Ann", "machine_ids": self.machine.pk}
        )
        self.assertContains(response, f'data-instructor-machines="{self.machine.pk} "')
        self.assertContains(
            response, f'data-qualified-machines="{self.other_machine.pk} "'
        )

    def test_requires_qualify_permission(self):
        self.client.force_login(
            User.objects.create_user(email="user@example.com", password="pass")
        )
        self.assertEqual(self.client.get(self.url).status_code, 403)
