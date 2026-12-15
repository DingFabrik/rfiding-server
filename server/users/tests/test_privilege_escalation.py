from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


def perm(codename):
    return Permission.objects.get(codename=codename)


class UserManagementEscalationTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(email="manager@example.com", password="pw")
        self.manager.user_permissions.add(
            perm("view_rfidinguser"), perm("add_rfidinguser"), perm("change_rfidinguser")
        )
        self.client.force_login(self.manager)
        self.admin_group = Group.objects.create(name="admins")
        self.admin_group.permissions.add(perm("delete_rfidinguser"))

    def form_data(self, user, **overrides):
        data = {
            "name": user.name or "name",
            "email": user.email,
            "is_active": "on",
            "date_joined": user.date_joined.strftime("%Y-%m-%d %H:%M:%S"),
        }
        data.update(overrides)
        return data

    def test_cannot_open_more_privileged_user(self):
        admin = User.objects.create_superuser(email="admin@example.com", password="pw")
        other = User.objects.create_user(email="other@example.com", password="pw")
        other.groups.add(self.admin_group)
        for target in (admin, other):
            for name in ("users:update", "users:admin_change_password"):
                response = self.client.get(reverse(name, kwargs={"pk": target.pk}))
                self.assertEqual(response.status_code, 403, (name, target))

    def test_cannot_edit_or_reactivate_more_privileged_inactive_user(self):
        other = User.objects.create_user(email="other@example.com", password="pw", is_active=False)
        other.groups.add(self.admin_group)
        response = self.client.get(reverse("users:update", kwargs={"pk": other.pk}))
        self.assertEqual(response.status_code, 403)
        self.client.post(reverse("users:update", kwargs={"pk": other.pk}), self.form_data(other))
        other.refresh_from_db()
        self.assertFalse(other.is_active)

    def test_cannot_change_more_privileged_users_password(self):
        other = User.objects.create_user(email="other@example.com", password="pw")
        other.groups.add(self.admin_group)
        self.client.post(
            reverse("users:admin_change_password", kwargs={"pk": other.pk}),
            {"password1": "a-new-strong-password-1", "password2": "a-new-strong-password-1"},
        )
        other.refresh_from_db()
        self.assertTrue(other.check_password("pw"))

    def test_cannot_make_self_superuser(self):
        self.client.post(
            reverse("users:update", kwargs={"pk": self.manager.pk}),
            self.form_data(self.manager, is_superuser="on"),
        )
        self.manager.refresh_from_db()
        self.assertFalse(self.manager.is_superuser)

    def test_cannot_grant_unheld_group_or_permission(self):
        for extra in (
            {"groups": [self.admin_group.pk]},
            {"user_permissions": [perm("delete_rfidinguser").pk]},
        ):
            response = self.client.post(
                reverse("users:update", kwargs={"pk": self.manager.pk}),
                self.form_data(self.manager, **extra),
            )
            self.assertEqual(response.status_code, 200, extra)  # re-rendered with error
        self.assertFalse(self.manager.has_perm("users.delete_rfidinguser"))
        self.assertFalse(self.manager.groups.exists())

    def test_can_edit_equally_privileged_user(self):
        other = User.objects.create_user(email="other@example.com", password="pw")
        response = self.client.post(
            reverse("users:update", kwargs={"pk": other.pk}),
            self.form_data(other, name="renamed", user_permissions=[perm("view_rfidinguser").pk]),
        )
        self.assertEqual(response.status_code, 302)
        other.refresh_from_db()
        self.assertEqual(other.name, "renamed")


class GroupManagementEscalationTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(email="manager@example.com", password="pw")
        self.manager.user_permissions.add(
            perm("add_group"), perm("change_group"), perm("delete_group")
        )
        self.client.force_login(self.manager)

    def test_cannot_grant_unheld_permission_to_own_group(self):
        group = Group.objects.create(name="mine")
        self.manager.groups.add(group)
        response = self.client.post(
            reverse("users:groups:update", kwargs={"pk": group.pk}),
            {"name": "mine", "permissions": [perm("delete_rfidinguser").pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(group.permissions.exists())

    def test_cannot_create_group_with_unheld_permission(self):
        self.client.post(
            reverse("users:groups:create"),
            {"name": "new", "permissions": [perm("delete_rfidinguser").pk]},
        )
        self.assertFalse(Group.objects.filter(name="new").exists())

    def test_cannot_edit_or_delete_more_privileged_group(self):
        group = Group.objects.create(name="admins")
        group.permissions.add(perm("delete_rfidinguser"))
        for name in ("users:groups:update", "users:groups:delete"):
            response = self.client.get(reverse(name, kwargs={"pk": group.pk}))
            self.assertEqual(response.status_code, 403, name)

    def test_can_grant_held_permission(self):
        group = Group.objects.create(name="mine")
        response = self.client.post(
            reverse("users:groups:update", kwargs={"pk": group.pk}),
            {"name": "mine", "permissions": [perm("change_group").pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(group.permissions.filter(codename="change_group").exists())


class MorePrivilegedTargetTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(email="manager@example.com", password="pw")
        self.manager.user_permissions.add(
            perm("view_rfidinguser"), perm("change_rfidinguser"), perm("delete_rfidinguser")
        )
        self.client.force_login(self.manager)

    def test_cannot_delete_more_privileged_users(self):
        superuser = User.objects.create_superuser(email="admin@example.com", password="pw")
        staff = User.objects.create_user(email="staff@example.com", password="pw", is_staff=True)
        stronger = User.objects.create_user(email="strong@example.com", password="pw")
        stronger.user_permissions.add(perm("add_group"))
        for target in (superuser, staff, stronger):
            response = self.client.post(reverse("users:delete", kwargs={"pk": target.pk}))
            self.assertEqual(response.status_code, 403, target)
            self.assertTrue(User.objects.filter(pk=target.pk).exists())

    def test_staff_accounts_are_protected_like_superusers(self):
        staff = User.objects.create_user(email="staff@example.com", password="pw", is_staff=True)
        for name in ("users:update", "users:admin_change_password"):
            self.assertEqual(self.client.get(reverse(name, kwargs={"pk": staff.pk})).status_code, 403)

    def test_can_delete_a_less_privileged_user(self):
        weaker = User.objects.create_user(email="weak@example.com", password="pw")
        weaker.user_permissions.add(perm("view_rfidinguser"))
        self.client.post(reverse("users:delete", kwargs={"pk": weaker.pk}))
        self.assertFalse(User.objects.filter(pk=weaker.pk).exists())

    def test_missing_targets_are_not_found(self):
        for name in ("users:update", "users:delete", "users:admin_change_password", "users:detail"):
            self.assertEqual(self.client.get(reverse(name, kwargs={"pk": 99999})).status_code, 404, name)


class WidgetTamperingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="user@example.com", password="pw")
        self.client.force_login(self.user)

    def test_cannot_add_a_widget_without_its_permission(self):
        from users.models import UserWidget, WIDGET_PERMISSIONS

        for widget in WIDGET_PERMISSIONS:
            self.client.post(reverse("users:widgets:create"), {"widget": widget, "width": 4})
            self.client.post(
                reverse("users:widgets:create"),
                {"widget": widget, "width": 4},
                HTTP_HX_REQUEST="true",
            )
        self.assertFalse(UserWidget.objects.exists())

    def test_unknown_widget_and_bad_width(self):
        from users.models import UserWidget

        for data in ({"widget": "nope", "width": 4}, {"widget": "token_counts", "width": "x"},
                     {"widget": "token_counts", "width": 9999}, {"widget": "token_counts", "width": -1}):
            self.client.post(reverse("users:widgets:create"), data)
        self.assertFalse(UserWidget.objects.exists())

    def test_reorder_with_json_that_is_not_a_list(self):
        for order in ("42", '{"1": 0}', '"abc"', "null", "true"):
            response = self.client.post(reverse("users:widgets:reorder"), {"order": order})
            self.assertEqual(response.status_code, 400, order)

    def test_reorder_cannot_move_another_users_widgets(self):
        from users.models import UserWidget

        other = User.objects.create_user(email="other@example.com", password="pw")
        widget = UserWidget.objects.create(user=other, widget="token_counts", position=5)
        self.client.post(reverse("users:widgets:reorder"), {"order": f"[{widget.pk}]"})
        widget.refresh_from_db()
        self.assertEqual(widget.position, 5)

    def test_widget_pages_need_login(self):
        self.client.logout()
        for name, kwargs in (("users:widgets:create", {}), ("users:widgets:reorder", {}),
                             ("users:widgets:update", {"pk": 1}), ("users:widgets:delete", {"pk": 1})):
            response = self.client.post(reverse(name, kwargs=kwargs))
            self.assertIn(response.status_code, (302, 403), name)
