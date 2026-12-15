from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient

from api.tests import authenticate
from machines.models import Machine
from people.models import Person, Qualification
from users.models import RFIDingUser


def grant(user, app_label, codename):
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label=app_label, codename=codename)
    )


class OAuthScopeTests(TestCase):
    def setUp(self):
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        grant(self.user, "people", "view_person")
        grant(self.user, "people", "change_person")
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.client = APIClient()
        self.url = f"/api/rest/v1/people/{self.person.pk}/"

    def test_read_scope_can_read(self):
        authenticate(self.client, self.user, scope="read")
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_read_scope_cannot_write(self):
        authenticate(self.client, self.user, scope="read")
        response = self.client.patch(self.url, {"name": "Changed"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.person.refresh_from_db()
        self.assertEqual(self.person.name, "Ada")

    def test_read_scope_cannot_call_write_actions(self):
        authenticate(self.client, self.user, scope="read")
        response = self.client.post(f"{self.url}toggle_active/")
        self.assertEqual(response.status_code, 403)
        self.person.refresh_from_db()
        self.assertTrue(self.person.is_active)

    def test_write_scope_cannot_read(self):
        authenticate(self.client, self.user, scope="write")
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_read_write_scope_can_write(self):
        authenticate(self.client, self.user)
        response = self.client.patch(self.url, {"name": "Changed"}, format="json")
        self.assertEqual(response.status_code, 200)

    def test_read_scope_cannot_change_own_password(self):
        # change-password overrides get_permissions(); the scope must still apply.
        authenticate(self.client, self.user, scope="read")
        response = self.client.post(
            f"/api/rest/v1/users/{self.user.pk}/change-password/",
            {"old_password": "pw", "password": "a-new-long-passphrase-42"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)


class PersonSystemMaintainerTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.url = f"/api/rest/v1/people/{self.person.pk}/"
        self.client = APIClient()

    def test_change_person_cannot_make_system_maintainer(self):
        user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        grant(user, "people", "change_person")
        authenticate(self.client, user)
        response = self.client.patch(
            self.url,
            {"is_system_maintainer": True, "slack_conversation_id": "C123"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.person.refresh_from_db()
        self.assertFalse(self.person.is_system_maintainer)
        self.assertIsNone(self.person.slack_conversation_id)

    def test_superuser_can_make_system_maintainer(self):
        admin = RFIDingUser.objects.create_superuser(email="admin@example.com", password="pw")
        authenticate(self.client, admin)
        response = self.client.patch(self.url, {"is_system_maintainer": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.person.refresh_from_db()
        self.assertTrue(self.person.is_system_maintainer)


class QualificationInstructorApiTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="m", name="m"
        )
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        grant(self.user, "people", "qualify_person")
        self.client = APIClient()
        authenticate(self.client, self.user)

    def qualify(self):
        return self.client.post(
            "/api/rest/v1/qualifications/",
            {
                "person": self.person.pk,
                "machine": self.machine.pk,
                "is_instructor": True,
                "is_maintainer": True,
            },
            format="json",
        )

    def test_qualify_person_cannot_appoint_instructor(self):
        self.assertEqual(self.qualify().status_code, 201)
        qualification = Qualification.objects.get()
        self.assertFalse(qualification.is_instructor)
        self.assertFalse(qualification.is_maintainer)

    def test_change_instructor_can_appoint_instructor(self):
        grant(self.user, "people", "change_instructor")
        self.user = RFIDingUser.objects.get(pk=self.user.pk)
        authenticate(self.client, self.user)
        self.assertEqual(self.qualify().status_code, 201)
        qualification = Qualification.objects.get()
        self.assertTrue(qualification.is_instructor)
        self.assertTrue(qualification.is_maintainer)

    def test_machine_qualify_action_respects_change_instructor(self):
        # The model permissions map any POST on the machine viewset to add_machine.
        grant(self.user, "machines", "add_machine")
        self.user = RFIDingUser.objects.get(pk=self.user.pk)
        authenticate(self.client, self.user)
        response = self.client.post(
            f"/api/rest/v1/machines/{self.machine.pk}/qualify/",
            {"person": self.person.pk, "is_instructor": True},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(Qualification.objects.get().is_instructor)


class AuditLogApiPermissionTests(TestCase):
    def setUp(self):
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        self.client = APIClient()

    def test_view_token_is_not_enough(self):
        grant(self.user, "tokens", "view_token")
        authenticate(self.client, self.user)
        self.assertEqual(self.client.get("/api/rest/v1/audit-log/").status_code, 403)

    def test_view_logentry_is_required(self):
        grant(self.user, "auditlog", "view_logentry")
        authenticate(self.client, self.user)
        self.assertEqual(self.client.get("/api/rest/v1/audit-log/").status_code, 200)


class OAuthPasswordGrantTests(TestCase):
    """The password grant is disabled (RFC 9700), even for valid credentials."""

    def setUp(self):
        from oauth2_provider.models import Application

        self.user = RFIDingUser.objects.create_user(
            email="staff@example.com", password="the-right-password"
        )
        self.application = Application.objects.create(
            name="test",
            client_type=Application.CLIENT_CONFIDENTIAL,
            authorization_grant_type=Application.GRANT_PASSWORD,
            client_secret="client-secret",
            hash_client_secret=False,
        )

    def request_token(self, password):
        return self.client.post(
            "/api/rest/v1/oauth/token/",
            {
                "grant_type": "password",
                "username": "staff@example.com",
                "password": password,
                "client_id": self.application.client_id,
                "client_secret": "client-secret",
                "scope": "read",
            },
        )

    def test_password_grant_is_rejected(self):
        response = self.request_token("the-right-password")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertNotIn("access_token", response.json())

    def test_wrong_password_is_rejected(self):
        response = self.request_token("wrong")
        self.assertEqual(response.status_code, 400, response.content)


class UserPasswordValidationApiTests(TestCase):
    def setUp(self):
        self.admin = RFIDingUser.objects.create_superuser(
            email="admin@example.com", password="an-admin-passphrase-42"
        )
        self.client = APIClient()
        authenticate(self.client, self.admin)

    def test_create_rejects_weak_password(self):
        response = self.client.post(
            "/api/rest/v1/users/",
            {"email": "new@example.com", "name": "New", "password": "123"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)
        self.assertFalse(RFIDingUser.objects.filter(email="new@example.com").exists())

    def test_change_password_rejects_weak_password(self):
        response = self.client.post(
            f"/api/rest/v1/users/{self.admin.pk}/change-password/",
            {"old_password": "an-admin-passphrase-42", "password": "password"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_patch_cannot_change_own_password_without_old_one(self):
        response = self.client.patch(
            f"/api/rest/v1/users/{self.admin.pk}/",
            {"password": "a-new-long-passphrase-42"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("an-admin-passphrase-42"))


class PersonSecretFieldTests(TestCase):
    def setUp(self):
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        grant(self.user, "people", "view_person")
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.person.generate_login_code()
        self.client = APIClient()
        authenticate(self.client, self.user)

    def test_self_service_credentials_are_not_exposed(self):
        for url in ("/api/rest/v1/people/", f"/api/rest/v1/people/{self.person.pk}/"):
            with self.subTest(url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                body = response.content.decode()
                self.assertNotIn(self.person.detail_key, body)
                self.assertNotIn(self.person.login_code_hash, body)
                self.assertNotIn("login_code", body)

    def test_detail_key_status_is_still_exposed(self):
        data = self.client.get(f"/api/rest/v1/people/{self.person.pk}/").json()
        self.assertTrue(data["detail_key_valid"])
        self.assertIsNotNone(data["detail_key_expires_at"])


class QualificationApiEdgeTests(TestCase):
    def setUp(self):
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.other = Person.objects.create(name="Bob", email="bob@example.com")
        self.machine = Machine.objects.create(name="m")
        self.qualification = Qualification.objects.create(person=self.person, machine=self.machine)
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        grant(self.user, "people", "qualify_person")
        self.client = APIClient()
        authenticate(self.client, self.user)
        self.url = f"/api/rest/v1/qualifications/{self.qualification.pk}/"

    def test_patch_cannot_appoint_instructor_without_permission(self):
        response = self.client.patch(self.url, {"is_instructor": True, "is_maintainer": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.qualification.refresh_from_db()
        self.assertFalse(self.qualification.is_instructor or self.qualification.is_maintainer)

    def test_duplicate_is_a_bad_request(self):
        response = self.client.post(
            "/api/rest/v1/qualifications/",
            {"person": self.person.pk, "machine": self.machine.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Qualification.objects.count(), 1)

    def test_computed_expiry_fields_are_read_only(self):
        response = self.client.patch(
            self.url,
            {"expired": "2020-01-01T00:00:00Z", "last_used": "2020-01-01T00:00:00Z", "expires_at": None},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.qualification.refresh_from_db()
        self.assertIsNone(self.qualification.expired)
        self.assertIsNone(self.qualification.last_used)

    def test_qualification_cannot_be_moved_to_another_person_or_machine(self):
        other_machine = Machine.objects.create(name="n")
        response = self.client.patch(
            self.url, {"person": self.other.pk, "machine": other_machine.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.qualification.refresh_from_db()
        self.assertEqual(self.qualification.person, self.person)
        self.assertEqual(self.qualification.machine, self.machine)

    def test_bad_values(self):
        for data in (
            {"person": "abc", "machine": self.machine.pk},
            {"person": 99999, "machine": self.machine.pk},
            {"person": self.other.pk, "machine": self.machine.pk, "permission_level": "root"},
            {"person": [self.other.pk], "machine": self.machine.pk},
            {"person": None, "machine": self.machine.pk},
        ):
            response = self.client.post("/api/rest/v1/qualifications/", data, format="json")
            self.assertEqual(response.status_code, 400, data)
        self.assertEqual(Qualification.objects.count(), 1)

    def test_filters_with_bad_ids_do_not_crash(self):
        grant(self.user, "people", "view_qualification")
        self.user = RFIDingUser.objects.get(pk=self.user.pk)
        authenticate(self.client, self.user)
        for query in ("?person=abc", "?machine=1;DROP", "?person=", "?person=-1", "?machine=99999999999999999999"):
            response = self.client.get("/api/rest/v1/qualifications/" + query)
            self.assertIn(response.status_code, (200, 400), query)

    def test_view_permission_needed_to_list(self):
        reader = RFIDingUser.objects.create_user(email="reader@example.com", password="pw")
        authenticate(self.client, reader)
        self.assertEqual(self.client.get("/api/rest/v1/qualifications/").status_code, 403)
