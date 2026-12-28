"""Every web page answers 403 to signed-in users without the permission it needs."""

from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, URLResolver, get_resolver, reverse

from holidays.models import Holiday
from locations.models import Location
from machines.models import Machine, MachineConnection, MachineRegistrationRequest
from people.models import Person, Qualification
from tokens.models import BlacklistedToken, Token, TokenType
from users.models import RFIDingUser

# Page -> the permissions it needs, all of them.
PAGE_PERMISSIONS = {
    "access_log:list": ["access_log.view_accesslog"],
    "access_log:for-token": ["access_log.view_accesslog"],
    "access_log:for-person": ["access_log.view_accesslog"],
    "access_log:for-machine": ["access_log.view_accesslog"],
    "statistics": ["access_log.view_accesslog"],
    "auditlog": ["auditlog.view_logentry"],
    "holidays:list": ["holidays.view_holiday"],
    "holidays:create": ["holidays.add_holiday"],
    "holidays:update": ["holidays.change_holiday"],
    "holidays:delete": ["holidays.delete_holiday"],
    "locations:list": ["locations.view_location"],
    "locations:detail": ["locations.view_location"],
    "locations:create": ["locations.add_location"],
    "locations:update": ["locations.change_location"],
    "locations:delete": ["locations.delete_location"],
    "machines:list": ["machines.view_machine"],
    "machines:detail": ["machines.view_machine"],
    "machines:create": ["machines.add_machine"],
    "machines:update": ["machines.change_machine"],
    "machines:configure": ["machines.change_machine"],
    "machines:status": ["machines.view_machine"],
    "machines:delete": ["machines.delete_machine"],
    "machines:logs": ["machines.view_machine", "machines.view_machine_logs"],
    "machines:autocomplete-qualifyable": ["machines.view_machine"],
    "machines:qualifications": ["people.view_qualification"],
    "machines:qualify": ["people.qualify_person"],
    "machines:instructors": ["people.view_qualification"],
    "machines:statistics": ["machines.view_machine"],
    "machines:delete-request": ["machines.delete_machineregistrationrequest"],
    "machines:popover": ["machines.view_machine"],
    "machines:add-comment": ["machines.comment_machine"],
    "machines:add-link": ["machines.change_machine"],
    "machines:edit-link": ["machines.change_machine"],
    "machines:delete-link": ["machines.change_machine"],
    "people:list": ["people.view_person"],
    "people:detail": ["people.view_person"],
    "people:create": ["people.add_person"],
    "people:update": ["people.change_person"],
    "people:toggle-active": ["people.change_person"],
    "people:delete": ["people.delete_person"],
    "people:qualify": ["people.qualify_person"],
    "people:edit-qualification": ["people.qualify_person"],
    "people:revoke-qualification": ["people.qualify_person"],
    "people:qualifications": ["people.view_qualification"],
    "people:statistics": ["people.view_person", "access_log.view_accesslog"],
    "people:autocomplete": ["people.view_person"],
    "people:autocomplete-qualifyable": ["people.view_person"],
    "people:autocomplete-instructor": ["people.qualify_person"],
    "people:person-popover": ["people.view_person"],
    "people:add-comment": ["people.comment_person"],
    "tokens:list": ["tokens.view_token"],
    "tokens:detail": ["tokens.view_token"],
    "tokens:create": ["tokens.add_token"],
    "tokens:update": ["tokens.change_token"],
    "tokens:toggle-active": ["tokens.change_token"],
    "tokens:delete": ["tokens.delete_token"],
    "tokens:assign": ["tokens.add_token"],
    "tokens:unknown": ["tokens.view_unknowntoken"],
    "tokens:clear-unknown": ["tokens.delete_unknowntoken"],
    "tokens:blacklisted": ["tokens.view_blacklistedtoken"],
    "tokens:blacklist-token": ["tokens.add_blacklistedtoken"],
    "tokens:delete-blacklisted": ["tokens.delete_blacklistedtoken"],
    "tokens:person-for-token-popover": ["people.view_person"],
    "tokens:next-label-id": ["tokens.view_token"],
    "tokens:types:list": ["tokens.view_tokentype"],
    "tokens:types:create": ["tokens.add_tokentype"],
    "tokens:types:update": ["tokens.change_tokentype"],
    "tokens:types:delete": ["tokens.delete_tokentype"],
    "users:list": ["users.view_rfidinguser"],
    "users:create": ["users.add_rfidinguser"],
    "users:detail": ["users.change_rfidinguser"],
    "users:update": ["users.change_rfidinguser"],
    "users:delete": ["users.delete_rfidinguser"],
    "users:admin_change_password": ["users.change_rfidinguser"],
    "users:groups:list": ["auth.view_group"],
    "users:groups:create": ["auth.add_group"],
    "users:groups:update": ["auth.change_group"],
    "users:groups:delete": ["auth.delete_group"],
}

# Open to everyone, or to every signed-in user for their own data.
PAGES_WITHOUT_PERMISSION = {
    "home", "search-universal", "health-version", "login", "logout", "password_change", "password_change_done",
    "about", "changelog", "changelog-detail", "space:status",
    "people:public-detail", "people:me", "people:me-login", "people:me-verify", "people:me-logout",
    "people:me-disable-token",
    "users:profile", "users:change_password",
    "users:widgets:home", "users:widgets:create", "users:widgets:reorder", "users:widgets:update",
    "users:widgets:delete",
}

# Not pages of the dashboard: these have their own authentication and tests.
OTHER_NAMESPACES = {"admin", "api", "rest", "silk", "djdt"}


def page_names(resolver=None, prefix=""):
    for pattern in (resolver or get_resolver()).url_patterns:
        if isinstance(pattern, URLResolver):
            if pattern.namespace not in OTHER_NAMESPACES:
                yield from page_names(pattern, f"{prefix}{pattern.namespace}:" if pattern.namespace else prefix)
        elif pattern.name:
            yield prefix + pattern.name


# Without this, the machine page falls back to its public version.
@override_settings(ENABLE_PUBLIC_MACHINE_PAGES=False)
class PagePermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        machine = Machine.objects.create(name="Laser", mac_address="aa:bb:cc:dd:ee:ff")
        person = Person.objects.create(name="Ada")
        token = Token.objects.create(serial="ab", person=person)
        qualification = Qualification.objects.create(person=person, machine=machine)
        machine_page = {"pk": machine.pk}
        secondary = Machine.objects.create(name="Vacuum", type=Machine.MachineType.SECONDARY)
        link = {
            "pk": secondary.pk,
            "link": MachineConnection.objects.create(
                primary_machine=machine, secondary_machine=secondary
            ).pk,
        }
        person_page = {"pk": person.pk}
        cls.kwargs = {
            "access_log:for-token": {"token": token.pk},
            "access_log:for-person": {"person": person.pk},
            "access_log:for-machine": {"machine": machine.pk},
            "machines:autocomplete-qualifyable": {"person": person.pk},
            "machines:add-link": {"pk": secondary.pk},
            "machines:edit-link": link,
            "machines:delete-link": link,
            "machines:delete-request": {
                "pk": MachineRegistrationRequest.objects.create(
                    mac_address="11:22:33:44:55:66", hostname="new", ip_address="10.0.0.1"
                ).pk
            },
            "people:autocomplete-qualifyable": {"machine": machine.pk},
            "people:edit-qualification": {**person_page, "qualification": qualification.pk},
            "people:revoke-qualification": {**person_page, "qualification": qualification.pk},
            "tokens:assign": {"serial": "cd"},
            "tokens:blacklist-token": {"serial": "cd"},
            "tokens:delete-blacklisted": {"pk": BlacklistedToken.objects.create(serial="ef").pk},
        }
        objects = {
            "holidays": {"pk": Holiday.objects.create(name="Today", date="2026-05-01").pk},
            "locations": {"pk": Location.objects.create(name="Workshop").pk},
            "machines": machine_page,
            "people": person_page,
            "tokens": {"pk": token.pk},
            "tokens:types": {"pk": TokenType.objects.create(name="Card").pk},
            "users": {"pk": RFIDingUser.objects.create_user(email="other@example.com", password="pw").pk},
            "users:groups": {"pk": Group.objects.create(name="Staff").pk},
        }
        # The remaining pages either take the pk of their app's object, or nothing.
        for name in PAGE_PERMISSIONS:
            namespace = name.rpartition(":")[0]
            if name not in cls.kwargs and cls.takes_pk(name):
                cls.kwargs[name] = objects[namespace]

    @staticmethod
    def takes_pk(name):
        try:
            reverse(name)
        except NoReverseMatch:
            return True
        return False

    def get_url(self, name):
        return reverse(name, kwargs=self.kwargs.get(name))

    def sign_in(self, permissions):
        self.user.user_permissions.set(permissions)
        self.client.force_login(self.user)

    def permission(self, name):
        app_label, codename = name.split(".")
        return Permission.objects.get(content_type__app_label=app_label, codename=codename)

    def test_every_page_is_listed(self):
        """A new page has to be added to one of the lists above."""
        self.assertEqual(set(page_names()), set(PAGE_PERMISSIONS) | PAGES_WITHOUT_PERMISSION)

    def test_forbidden_without_the_permission(self):
        """Even with every other permission, so a page checking the wrong one is found too."""
        every_permission = set(Permission.objects.all())
        for name, required in PAGE_PERMISSIONS.items():
            for missing in required:
                self.sign_in(every_permission - {self.permission(missing)})
                for method in (self.client.get, self.client.post):
                    with self.subTest(page=name, missing=missing, method=method.__name__):
                        self.assertEqual(method(self.get_url(name)).status_code, 403)

    def test_allowed_with_only_the_permission(self):
        for name, required in PAGE_PERMISSIONS.items():
            self.sign_in([self.permission(permission) for permission in required])
            with self.subTest(page=name):
                # Not found: popovers without an ID. Not allowed: pages that only take a POST.
                self.assertIn(self.client.get(self.get_url(name)).status_code, (200, 302, 404, 405))

    def test_anonymous_users_have_to_sign_in(self):
        for name in PAGE_PERMISSIONS:
            with self.subTest(page=name):
                url = self.get_url(name)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("login")), response["Location"])
