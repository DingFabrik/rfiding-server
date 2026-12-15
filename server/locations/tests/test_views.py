from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from locations.models import Location
from machines.models import Machine
from users.models import RFIDingUser


class LocationViewTests(TestCase):
    def setUp(self):
        self.admin = RFIDingUser.objects.create_superuser("admin@example.com", "pw")
        self.client.force_login(self.admin)
        self.hall = Location.objects.create(name="Hall")
        self.room = Location.objects.create(name="Room <b>1</b>", parent=self.hall)

    def test_detail_links_parent_and_escapes_names(self):
        response = self.client.get(self.room.get_absolute_url())
        self.assertContains(response, reverse("locations:detail", args=[self.hall.pk]))
        self.assertContains(response, "Room &lt;b&gt;1&lt;/b&gt;")
        self.assertNotContains(response, "<b>1</b>")
        self.assertTrue(response.context["can_edit"] and response.context["can_delete"])
        self.assertEqual(str(self.room), "Room <b>1</b>")

    def test_missing_location(self):
        for name in ("detail", "update", "delete"):
            self.assertEqual(self.client.get(reverse(f"locations:{name}", args=[999])).status_code, 404)

    def test_update(self):
        url = reverse("locations:update", args=[self.room.pk])
        self.assertTrue(self.client.get(url).context["can_delete"])
        response = self.client.post(url, {"name": "Room 2", "description": "", "parent": ""})
        self.assertRedirects(response, self.room.get_absolute_url())
        self.room.refresh_from_db()
        self.assertEqual((self.room.name, self.room.parent), ("Room 2", None))

    def test_update_rejects_bad_input(self):
        url = reverse("locations:update", args=[self.room.pk])
        for data in ({"name": ""}, {"name": "x" * 101}, {"name": "ok", "parent": 999}, {"name": "ok", "parent": "x"}):
            self.assertEqual(self.client.post(url, data).status_code, 200, data)
        self.room.refresh_from_db()
        self.assertEqual(self.room.name, "Room <b>1</b>")

    def test_own_parent_still_renders(self):
        # Nothing walks up the tree, so a cycle can't hang a page.
        self.hall.parent = self.room
        self.hall.save()
        self.assertEqual(self.client.get(self.hall.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(reverse("locations:list")).status_code, 200)

    def test_delete_keeps_the_machines_there(self):
        machine = Machine.objects.create(name="Saw", location=self.room)
        url = reverse("locations:delete", args=[self.hall.pk])
        self.assertTrue(self.client.get(url).context["can_delete"])
        self.assertRedirects(self.client.post(url), reverse("locations:list"))
        # Child locations go with it, machines only lose the location.
        self.assertFalse(Location.objects.exists())
        machine.refresh_from_db()
        self.assertIsNone(machine.location)

    def test_view_permission_does_not_allow_changes(self):
        user = RFIDingUser.objects.create_user(email="viewer@example.com", password="pw")
        user.user_permissions.add(Permission.objects.get(codename="view_location"))
        self.client.force_login(user)
        response = self.client.get(self.room.get_absolute_url())
        self.assertFalse(response.context["can_edit"] or response.context["can_delete"])
        self.assertEqual(self.client.post(reverse("locations:update", args=[self.room.pk]), {"name": "x"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("locations:delete", args=[self.room.pk])).status_code, 403)
        self.assertEqual(Location.objects.count(), 2)
