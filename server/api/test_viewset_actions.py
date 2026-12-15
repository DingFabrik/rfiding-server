"""The admin API's custom actions: permissions, bad input and what they change.

Every write action checks a permission of its own; each is tested both without
and with it, so removing a check fails a test.
"""

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from rest_framework.test import APIClient

from access_log.models import LOG_TYPE_ENABLED, AccessLog
from api.test_security import grant
from api.tests import authenticate
from comments.models import Comment
from machines.models import Machine
from people.models import Person, Qualification
from space.models import SpaceState
from tokens.models import BlacklistedToken, Token, TokenType, UnknownToken
from users.models import RFIDingUser, UserWidget

API = "/api/rest/v1"


class ApiTestCase(TestCase):
    def setUp(self):
        self.user = RFIDingUser.objects.create_user(email="staff@example.com", password="pw")
        self.client = APIClient()
        authenticate(self.client, self.user)
        self.person = Person.objects.create(name="Ada", email="ada@example.com")
        self.machine = Machine.objects.create(name="Laser", mac_address="aa:bb:cc:dd:ee:ff")

    def grant(self, *perms):
        for perm in perms:
            app_label, codename = perm.split(".")
            grant(self.user, app_label, codename)
        # Permissions are cached on the user object the token refers to.
        self.user = RFIDingUser.objects.get(pk=self.user.pk)
        authenticate(self.client, self.user)

    def post(self, url, data=None):
        return self.client.post(url, data or {}, format="json")


class TokenActionTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.token = Token.objects.create(serial="ab", person=self.person, purpose="key")
        # The model permissions every POST to this viewset needs; actions check their own on top.
        self.grant("tokens.view_token", "tokens.add_token")

    def test_toggle_active_needs_change_permission(self):
        url = f"{API}/tokens/{self.token.pk}/toggle_active/"
        self.assertEqual(self.post(url).status_code, 403)
        self.token.refresh_from_db()
        self.assertTrue(self.token.is_active)
        self.grant("tokens.change_token")
        response = self.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["is_active"])

    def test_archive_needs_delete_permission(self):
        url = f"{API}/tokens/{self.token.pk}/archive/"
        self.assertEqual(self.post(url).status_code, 403)
        self.grant("tokens.delete_token")
        self.assertEqual(self.post(url).status_code, 200)
        self.token.refresh_from_db()
        self.assertIsNotNone(self.token.archived)
        self.assertFalse(self.token.is_active)

    def test_actions_on_missing_tokens(self):
        self.grant("tokens.change_token")
        for pk in ("999", "abc", "9" * 30):
            self.assertEqual(self.post(f"{API}/tokens/{pk}/toggle_active/").status_code, 404)

    def test_assign_needs_add_permission(self):
        self.user.user_permissions.clear()
        self.grant("tokens.view_token")
        response = self.post(f"{API}/tokens/assign/", {"serial": "cd", "person": self.person.pk, "purpose": "x"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Token.objects.filter(serial="cd").exists())

    def test_assign_removes_the_unknown_token_whatever_the_case(self):
        self.grant("tokens.add_token")
        UnknownToken.objects.create(serial="cd", machine=self.machine)
        response = self.post(f"{API}/tokens/assign/", {"serial": "CD", "person": self.person.pk, "purpose": "x"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["serial"], "cd")
        self.assertFalse(UnknownToken.objects.exists())

    def test_assign_rejects_missing_or_duplicate_serials(self):
        self.grant("tokens.add_token")
        for serial in (None, "", "AB"):
            data = {"person": self.person.pk, "purpose": "x"}
            if serial is not None:
                data["serial"] = serial
            response = self.post(f"{API}/tokens/assign/", data)
            self.assertEqual(response.status_code, 400, serial)
        self.assertEqual(Token.objects.count(), 1)

    def test_assign_rejects_overlong_serials(self):
        self.grant("tokens.add_token")
        response = self.post(f"{API}/tokens/assign/", {"serial": "a" * 21, "person": self.person.pk, "purpose": "x"})
        self.assertEqual(response.status_code, 400)

    def test_next_label(self):
        token_type = TokenType.objects.create(name="Card", label_prefix="C-", label_id_padding=3)
        Token.objects.create(serial="t1", person=self.person, type=token_type, label_id=7)
        Token.objects.create(serial="t2", person=self.person, label_id=3)
        url = f"{API}/tokens/next-label/"
        self.assertEqual(self.client.get(url, {"type": token_type.pk}).data, {"label_id": 8, "label": "C-008"})
        self.assertEqual(self.client.get(url).data, {"label_id": 4, "label": "4"})
        for value in ("999", "abc", "²", "9" * 30):
            self.assertEqual(self.client.get(url, {"type": value}).status_code, 404, value)

    def test_next_label_for_an_unused_type(self):
        token_type = TokenType.objects.create(name="Fob")
        response = self.client.get(f"{API}/tokens/next-label/", {"type": token_type.pk})
        self.assertEqual(response.data["label_id"], 1)


class UnknownTokenActionTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.unknown = UnknownToken.objects.create(serial="ff", machine=self.machine)
        self.grant("tokens.view_unknowntoken", "tokens.add_unknowntoken")

    def test_clear_needs_delete_permission(self):
        self.assertEqual(self.post(f"{API}/unknown-tokens/clear/").status_code, 403)
        self.assertTrue(UnknownToken.objects.exists())
        self.grant("tokens.delete_unknowntoken")
        self.assertEqual(self.post(f"{API}/unknown-tokens/clear/").status_code, 204)
        self.assertFalse(UnknownToken.objects.exists())

    def test_blacklist_needs_add_permission(self):
        url = f"{API}/unknown-tokens/{self.unknown.pk}/blacklist/"
        self.assertEqual(self.post(url).status_code, 403)
        self.grant("tokens.add_blacklistedtoken", "tokens.view_unknowntoken")
        response = self.post(url)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["serial"], "ff")
        self.assertFalse(UnknownToken.objects.exists())
        self.assertTrue(BlacklistedToken.objects.filter(serial="ff").exists())

    def test_blacklist_unknown_id(self):
        self.grant("tokens.add_blacklistedtoken", "tokens.view_unknowntoken")
        self.assertEqual(self.post(f"{API}/unknown-tokens/999/blacklist/").status_code, 404)


class PersonActionTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.grant("people.view_person", "people.add_person")

    def test_toggle_active_needs_change_permission(self):
        url = f"{API}/people/{self.person.pk}/toggle_active/"
        self.assertEqual(self.post(url).status_code, 403)
        self.grant("people.change_person")
        self.assertFalse(self.post(url).data["is_active"])
        # Still reachable while inactive: the list filter doesn't hide it from actions.
        self.assertTrue(self.post(url).data["is_active"])

    def test_comments_need_comment_permission(self):
        url = f"{API}/people/{self.person.pk}/comments/"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.post(url, {"text": "hi"}).status_code, 403)
        self.assertFalse(Comment.objects.exists())

    def test_comment_with_only_its_text(self):
        self.grant("people.comment_person")
        url = f"{API}/people/{self.person.pk}/comments/"
        response = self.post(url, {"text": "Needs a new card"})
        self.assertEqual(response.status_code, 201)
        comment = Comment.objects.get()
        self.assertEqual((comment.content_object, comment.author), (self.person, self.user))
        self.assertEqual([c["text"] for c in self.client.get(url).data], ["Needs a new card"])

    def test_comment_cannot_be_redirected_to_another_object(self):
        self.grant("people.comment_person")
        other = Person.objects.create(name="Bob")
        response = self.post(
            f"{API}/people/{self.person.pk}/comments/",
            {"text": "x", "object_id": other.pk, "author": 999},
        )
        self.assertEqual(response.status_code, 201)
        comment = Comment.objects.get()
        self.assertEqual((comment.object_id, comment.author), (self.person.pk, self.user))

    def test_empty_comment_is_rejected(self):
        self.grant("people.comment_person")
        for data in ({}, {"text": ""}, {"text": "   "}):
            self.assertEqual(self.post(f"{API}/people/{self.person.pk}/comments/", data).status_code, 400)
        self.assertFalse(Comment.objects.exists())


class MachineActionTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.grant("machines.view_machine", "machines.add_machine")
        Qualification.objects.create(machine=self.machine, person=self.person, is_instructor=True)

    def test_qualification_lists_need_view_permission(self):
        for action in ("qualifications", "instructors"):
            self.assertEqual(self.client.get(f"{API}/machines/{self.machine.pk}/{action}/").status_code, 403)
        self.grant("people.view_qualification")
        for action in ("qualifications", "instructors"):
            response = self.client.get(f"{API}/machines/{self.machine.pk}/{action}/")
            self.assertEqual(response.data["count"], 1)

    def test_qualification_lists_of_missing_machines(self):
        self.grant("people.view_qualification")
        for pk in ("999", "abc"):
            for action in ("qualifications", "instructors"):
                self.assertEqual(self.client.get(f"{API}/machines/{pk}/{action}/").status_code, 404)

    def test_qualify_needs_permission(self):
        other = Person.objects.create(name="Bob")
        url = f"{API}/machines/{self.machine.pk}/qualify/"
        self.assertEqual(self.post(url, {"person": other.pk}).status_code, 403)
        self.grant("people.qualify_person")
        self.assertEqual(self.post(url, {"person": other.pk}).status_code, 201)
        self.assertTrue(Qualification.objects.filter(machine=self.machine, person=other).exists())

    def test_qualify_cannot_appoint_instructors_without_permission(self):
        self.grant("people.qualify_person")
        other = Person.objects.create(name="Bob")
        response = self.post(
            f"{API}/machines/{self.machine.pk}/qualify/",
            {"person": other.pk, "is_instructor": True, "is_maintainer": True},
        )
        self.assertEqual(response.status_code, 201)
        qualification = Qualification.objects.get(person=other)
        self.assertFalse(qualification.is_instructor or qualification.is_maintainer)

    def test_qualify_from_a_form(self):
        self.grant("people.qualify_person")
        other = Person.objects.create(name="Bob")
        response = self.client.post(f"{API}/machines/{self.machine.pk}/qualify/", {"person": other.pk})
        self.assertEqual(response.status_code, 201)

    def test_qualify_cannot_target_another_machine(self):
        self.grant("people.qualify_person")
        elsewhere = Machine.objects.create(name="Saw")
        other = Person.objects.create(name="Bob")
        self.post(f"{API}/machines/{self.machine.pk}/qualify/", {"person": other.pk, "machine": elsewhere.pk})
        self.assertFalse(Qualification.objects.filter(machine=elsewhere).exists())

    def test_qualify_twice_is_rejected(self):
        self.grant("people.qualify_person")
        response = self.post(f"{API}/machines/{self.machine.pk}/qualify/", {"person": self.person.pk})
        self.assertEqual(response.status_code, 400)

    def test_qualify_bad_person(self):
        self.grant("people.qualify_person")
        for person in (None, 999, "abc", [1]):
            response = self.post(f"{API}/machines/{self.machine.pk}/qualify/", {"person": person})
            self.assertEqual(response.status_code, 400, person)

    def test_comments(self):
        url = f"{API}/machines/{self.machine.pk}/comments/"
        self.assertEqual(self.post(url, {"text": "x"}).status_code, 403)
        self.grant("machines.comment_machine")
        self.assertEqual(self.post(url, {"text": "Belt is worn"}).status_code, 201)
        self.assertEqual([c["text"] for c in self.client.get(url).data], ["Belt is worn"])

    def test_statistics(self):
        AccessLog.objects.create(machine=self.machine, type=LOG_TYPE_ENABLED)
        response = self.client.get(f"{API}/machines/{self.machine.pk}/statistics/", {"days": 7})
        self.assertEqual(len(response.data["access_by_day"]), 7)
        self.assertEqual(response.data["access_by_day"][-1]["count"], 1)


class CommentViewSetTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.content_type = ContentType.objects.get_for_model(Person)

    def test_listing_needs_both_ids(self):
        self.grant("people.view_person")
        for params in ({}, {"content_type": self.content_type.pk}, {"object_id": self.person.pk},
                       {"content_type": "abc", "object_id": self.person.pk},
                       {"content_type": self.content_type.pk, "object_id": "abc"},
                       {"content_type": self.content_type.pk, "object_id": "-1"}):
            self.assertEqual(self.client.get(f"{API}/comments/", params).status_code, 400, params)

    def test_listing_unknown_content_type(self):
        response = self.client.get(f"{API}/comments/", {"content_type": 99999, "object_id": 1})
        self.assertEqual(response.status_code, 404)

    def test_listing_needs_view_permission_of_the_object(self):
        Comment.objects.create(content_object=self.person, author=self.user, text="secret")
        params = {"content_type": self.content_type.pk, "object_id": self.person.pk}
        self.assertEqual(self.client.get(f"{API}/comments/", params).status_code, 403)
        self.grant("people.view_person")
        self.assertEqual([c["text"] for c in self.client.get(f"{API}/comments/", params).data["results"]], ["secret"])

    def test_listing_comments_of_user_accounts_needs_that_permission(self):
        # Content types are not limited to commentable models: the view permission still applies.
        user_type = ContentType.objects.get_for_model(RFIDingUser)
        params = {"content_type": user_type.pk, "object_id": self.user.pk}
        self.assertEqual(self.client.get(f"{API}/comments/", params).status_code, 403)

    def test_create(self):
        data = {"content_type": self.content_type.pk, "object_id": self.person.pk, "text": "hi"}
        self.assertEqual(self.post(f"{API}/comments/", data).status_code, 403)
        self.grant("people.comment_person")
        response = self.post(f"{API}/comments/", data)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["author"], self.user.pk)

    def test_create_on_missing_object(self):
        self.grant("people.comment_person")
        data = {"content_type": self.content_type.pk, "object_id": 999, "text": "hi"}
        response = self.post(f"{API}/comments/", data)
        self.assertEqual(response.status_code, 400)
        self.assertIn("object_id", response.data)

    def test_create_on_a_model_without_comments(self):
        data = {"content_type": ContentType.objects.get_for_model(RFIDingUser).pk, "object_id": self.user.pk, "text": "x"}
        self.assertEqual(self.post(f"{API}/comments/", data).status_code, 403)
        self.assertFalse(Comment.objects.exists())


class MiscActionTests(ApiTestCase):
    def test_current_space_state(self):
        self.grant("space.view_spacestate")
        url = f"{API}/space-states/current/"
        self.assertFalse(self.client.get(url).data["is_open"])
        SpaceState.objects.create(is_open=True)
        self.assertTrue(self.client.get(url).data["is_open"])

    def test_access_log_filters_by_token_person_and_machine(self):
        self.grant("access_log.view_accesslog")
        token = Token.objects.create(serial="ab", person=self.person)
        AccessLog.objects.create(machine=self.machine, token=token, type=LOG_TYPE_ENABLED)
        AccessLog.objects.create(machine=self.machine, type=LOG_TYPE_ENABLED)
        url = f"{API}/access-logs/"
        self.assertEqual(self.client.get(url, {"token": token.pk}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"person": self.person.pk}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"machine": self.machine.pk}).data["count"], 2)
        self.assertEqual(self.client.get(url, {"machine": "abc"}).data["count"], 0)

    def test_widget_reorder_only_touches_own_widgets(self):
        mine = [UserWidget.objects.create(user=self.user, widget="space_status", position=i) for i in range(2)]
        other_user = RFIDingUser.objects.create_user(email="other@example.com", password="pw")
        theirs = UserWidget.objects.create(user=other_user, widget="space_status", position=5)
        response = self.post(f"{API}/widgets/reorder/", {"order": [mine[1].pk, theirs.pk, "x", mine[0].pk]})
        self.assertEqual(response.status_code, 204)
        positions = {w.pk: w.position for w in UserWidget.objects.all()}
        self.assertEqual(positions, {mine[1].pk: 0, mine[0].pk: 3, theirs.pk: 5})

    def test_widget_reorder_rejects_non_lists(self):
        for order in ("12", 5, {"a": 1}, None):
            response = self.post(f"{API}/widgets/reorder/", {"order": order})
            self.assertEqual(response.status_code, 400, order)


class UserManagementTests(ApiTestCase):
    """Creating, changing and deleting accounts and groups without escalating privileges."""

    def setUp(self):
        super().setUp()
        self.grant(
            "users.view_rfidinguser", "users.add_rfidinguser", "users.change_rfidinguser",
            "users.delete_rfidinguser", "auth.view_group", "auth.add_group", "auth.change_group",
            "auth.delete_group",
        )
        self.target = RFIDingUser.objects.create_user(email="target@example.com", password="old-pass-phrase-1")

    def test_create_with_and_without_password(self):
        response = self.post(f"{API}/users/", {"email": "new@example.com", "password": "a-long-new-phrase-77"})
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.data)
        self.assertTrue(RFIDingUser.objects.get(email="new@example.com").check_password("a-long-new-phrase-77"))
        self.assertEqual(self.post(f"{API}/users/", {"email": "nopw@example.com"}).status_code, 201)
        # No password set means no password works, not the empty one.
        user = RFIDingUser.objects.get(email="nopw@example.com")
        self.assertFalse(user.check_password(""))

    def test_create_cannot_make_superusers(self):
        response = self.post(
            f"{API}/users/", {"email": "evil@example.com", "is_superuser": True, "is_staff": True}
        )
        self.assertEqual(response.status_code, 201)
        user = RFIDingUser.objects.get(email="evil@example.com")
        self.assertFalse(user.is_superuser or user.is_staff)

    def test_reset_another_users_password(self):
        url = f"{API}/users/{self.target.pk}/"
        response = self.client.patch(url, {"password": "fresh-pass-phrase-2"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.target.refresh_from_db()
        self.assertTrue(self.target.check_password("fresh-pass-phrase-2"))
        # A change without a password leaves it alone.
        self.client.patch(url, {"first_name": "T"}, format="json")
        self.target.refresh_from_db()
        self.assertTrue(self.target.check_password("fresh-pass-phrase-2"))

    def test_cannot_take_over_a_more_privileged_account(self):
        grant(self.target, "machines", "delete_machine")
        url = f"{API}/users/{self.target.pk}/"
        for request in (
            lambda: self.client.patch(url, {"email": "mine@example.com"}, format="json"),
            lambda: self.post(f"{url}change-password/", {"password": "fresh-pass-phrase-2"}),
            lambda: self.client.delete(url),
        ):
            self.assertEqual(request().status_code, 403)
        self.target.refresh_from_db()
        self.assertEqual(self.target.email, "target@example.com")
        self.assertTrue(self.target.check_password("old-pass-phrase-1"))

    def test_staff_accounts_are_superuser_only(self):
        self.target.is_staff = True
        self.target.save()
        self.assertEqual(self.client.delete(f"{API}/users/{self.target.pk}/").status_code, 403)

    def test_delete_user(self):
        self.assertEqual(self.client.delete(f"{API}/users/{self.target.pk}/").status_code, 204)
        self.assertFalse(RFIDingUser.objects.filter(pk=self.target.pk).exists())

    def test_change_password_needs_a_password(self):
        for data in ({}, {"password": ""}, {"password": None}):
            response = self.post(f"{API}/users/{self.target.pk}/change-password/", data)
            self.assertEqual(response.status_code, 400, data)
        self.target.refresh_from_db()
        self.assertTrue(self.target.check_password("old-pass-phrase-1"))

    def test_change_own_password_needs_the_old_one(self):
        url = f"{API}/users/{self.user.pk}/change-password/"
        for old in (None, "", "wrong", ["pw"]):
            data = {"password": "fresh-pass-phrase-2"}
            if old is not None:
                data["old_password"] = old
            self.assertEqual(self.post(url, data).status_code, 400, old)
        response = self.post(url, {"old_password": "pw", "password": "fresh-pass-phrase-2"})
        self.assertEqual(response.status_code, 204)

    def test_me(self):
        self.assertEqual(self.client.get(f"{API}/users/me/").data["email"], "staff@example.com")

    def test_group_cannot_grant_what_you_do_not_have(self):
        from django.contrib.auth.models import Group, Permission

        foreign = Permission.objects.get(codename="delete_machine")
        own = Permission.objects.get(codename="view_group")
        response = self.post(f"{API}/groups/", {"name": "Escalate", "permissions": [foreign.pk]})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Group.objects.filter(name="Escalate").exists())
        response = self.post(f"{API}/groups/", {"name": "Fine", "permissions": [own.pk]})
        self.assertEqual(response.status_code, 201)

        group = Group.objects.get(name="Fine")
        url = f"{API}/groups/{group.pk}/"
        self.assertEqual(
            self.client.patch(url, {"permissions": [own.pk, foreign.pk]}, format="json").status_code, 403
        )
        self.assertEqual(list(group.permissions.all()), [own])

        # A group already holding more than you is not yours to change or delete.
        group.permissions.add(foreign)
        self.assertEqual(self.client.patch(url, {"name": "Mine"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        group.permissions.remove(foreign)
        self.assertEqual(self.client.patch(url, {"name": "Mine"}, format="json").status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 204)


class IdFilterTests(ApiTestCase):
    def test_qualifications_and_control_keys_by_machine(self):
        from machines.models import MachineControlKey

        self.grant("people.view_qualification", "machines.view_machinecontrolkey")
        other = Machine.objects.create(name="Saw")
        Qualification.objects.create(machine=self.machine, person=self.person)
        Qualification.objects.create(machine=other, person=self.person)
        MachineControlKey.objects.create(machine=self.machine, purpose="door")
        for url in (f"{API}/qualifications/", f"{API}/machine-control-keys/"):
            self.assertEqual(self.client.get(url, {"machine": self.machine.pk}).data["count"], 1, url)
            self.assertEqual(self.client.get(url, {"machine": "1 OR 1=1"}).data["count"], 0, url)
        self.assertEqual(self.client.get(f"{API}/qualifications/", {"person": self.person.pk}).data["count"], 2)


class BlacklistedTokenTests(ApiTestCase):
    def test_serial_can_be_blacklisted_only_once(self):
        self.grant("tokens.add_blacklistedtoken")
        url = f"{API}/blacklisted-tokens/"
        response = self.post(url, {"serial": "ABCD"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["serial"], "abcd")
        for serial in ("abcd", "ABCD"):
            response = self.post(url, {"serial": serial})
            self.assertEqual(response.status_code, 400, serial)
            self.assertIn("serial", response.data)
        self.assertEqual(BlacklistedToken.objects.count(), 1)
