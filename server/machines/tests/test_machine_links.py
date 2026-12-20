import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied

from access_log.models import UnsuccessfulReason
from machines.api.common import check_access
from machines.esphome import protocol
from machines.esphome.connection import CommandError
from machines.esphome.links import LinkController
from machines.esphome.manager import load_machine_settings
from machines.models import Machine, MachineConnection
from django.contrib.auth import get_user_model

User = get_user_model()

Mode = MachineConnection.Mode
SECONDARY = 10


class FakeDevice:
    def __init__(self, pk, links=(), state="standby"):
        self.pk = pk
        self.connected = True
        self.states = {protocol.ENTITY_DEVICE_STATE: state}
        self.settings = SimpleNamespace(links=links)
        self.run_command = AsyncMock()


class FakeManager:
    def __init__(self, *devices):
        self.connections = {device.pk: device for device in devices}
        self.tasks = set()

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        return task


class LinkControllerTests(TestCase):
    def setup(self, *primaries, secondary_state="standby"):
        self.secondary = FakeDevice(SECONDARY, state=secondary_state)
        self.manager = FakeManager(self.secondary, *primaries)
        self.links = LinkController(self.manager)

    async def set_state(self, device, state):
        device.states[protocol.ENTITY_DEVICE_STATE] = state
        await self.links.state_changed(device)
        # Let the off timers run.
        await asyncio.sleep(0)
        await asyncio.gather(*self.manager.tasks, return_exceptions=True)

    def commands(self):
        return [call.args[0] for call in self.secondary.run_command.await_args_list]

    async def test_enabled_mode_follows_unlocking(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        await self.set_state(primary, "active")
        self.assertEqual(self.commands(), ["enable"])
        await self.set_state(primary, "standby")
        self.assertEqual(self.commands(), ["enable", "disable"])

    async def test_active_mode_follows_activity(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ACTIVE, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), [])
        await self.set_state(primary, "active")
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable", "disable"])

    async def test_active_until_locked_mode(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ACTIVE_UNTIL_LOCKED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), [])
        await self.set_state(primary, "active")
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable"])
        await self.set_state(primary, "standby")
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable", "disable"])

    async def test_secondary_switched_on_by_hand_is_left_on(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary, secondary_state="enabled")
        await self.set_state(primary, "enabled")
        await self.set_state(primary, "standby")
        self.assertEqual(self.commands(), [])

    async def test_secondary_switched_off_by_hand_is_not_switched_off_again(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        await self.set_state(self.secondary, "standby")
        await self.set_state(primary, "standby")
        self.assertEqual(self.commands(), ["enable"])

    async def test_stays_on_until_the_last_primary_releases_it(self):
        first = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        second = FakeDevice(2, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(first, second)
        await self.set_state(first, "enabled")
        self.secondary.states[protocol.ENTITY_DEVICE_STATE] = "enabled"
        await self.set_state(second, "enabled")
        await self.set_state(first, "standby")
        self.assertEqual(self.commands(), ["enable"])
        await self.set_state(second, "standby")
        self.assertEqual(self.commands(), ["enable", "disable"])

    async def test_off_delay_is_cancelled_when_needed_again(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ACTIVE, 60),))
        self.setup(primary)
        await self.set_state(primary, "active")
        primary.states[protocol.ENTITY_DEVICE_STATE] = "enabled"
        await self.links.state_changed(primary)
        self.assertIn(SECONDARY, self.links.off_timers)
        await self.set_state(primary, "active")
        self.assertEqual(self.links.off_timers, {})
        self.assertEqual(self.commands(), ["enable"])

    async def test_reconnecting_primary_keeps_the_secondary_on(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        primary.connected = False
        await self.links.state_changed(primary)
        self.assertIn(SECONDARY, self.links.off_timers)
        primary.connected = True
        await self.set_state(primary, "enabled")
        self.assertEqual(self.links.off_timers, {})
        self.assertEqual(self.commands(), ["enable"])

    async def test_primary_that_stays_offline_releases_the_secondary(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        primary.connected = False
        with patch("machines.esphome.links.DISCONNECT_GRACE", 0):
            await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable", "disable"])

    async def test_secondary_that_was_offline_is_switched_on_when_back(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        self.secondary.run_command.side_effect = [CommandError("offline"), None, None]
        await self.set_state(primary, "enabled")
        await self.set_state(self.secondary, "standby")
        self.assertEqual(self.commands(), ["enable", "enable"])
        await self.set_state(primary, "standby")
        self.assertEqual(self.commands(), ["enable", "enable", "disable"])

    async def test_removed_primary_and_removed_link_release_the_secondary(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        await self.set_state(primary, "enabled")
        primary.settings = SimpleNamespace(links=())
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable", "disable"])

        primary.settings = SimpleNamespace(links=((SECONDARY, Mode.ENABLED, 0),))
        await self.set_state(primary, "enabled")
        del self.manager.connections[1]
        await self.set_state(primary, "enabled")
        self.assertEqual(self.commands(), ["enable", "disable", "enable", "disable"])

    async def test_failed_enable_is_not_switched_off_later(self):
        primary = FakeDevice(1, links=((SECONDARY, Mode.ENABLED, 0),))
        self.setup(primary)
        self.secondary.run_command.side_effect = CommandError("offline")
        await self.set_state(primary, "enabled")
        await self.set_state(primary, "standby")
        # Released before the secondary came back: it is not switched on anymore.
        await self.set_state(self.secondary, "standby")
        self.assertEqual(self.commands(), ["enable"])


class LinkSettingsTests(TestCase):
    def test_primary_settings_carry_links(self):
        primary = Machine.objects.create(name="saw", ip_address="10.0.0.1", encryption_key="k")
        secondary = Machine.objects.create(
            name="vacuum", type=Machine.MachineType.SECONDARY, ip_address="10.0.0.2", encryption_key="k"
        )
        MachineConnection.objects.create(
            primary_machine=primary, secondary_machine=secondary, mode=Mode.ACTIVE, off_delay=5
        )
        settings = load_machine_settings()
        self.assertEqual(settings[primary.pk].links, ((secondary.pk, Mode.ACTIVE, 5),))
        self.assertEqual(settings[secondary.pk].links, ())

    def test_links_of_machines_that_changed_type_are_ignored(self):
        primary = Machine.objects.create(name="saw", ip_address="10.0.0.1", encryption_key="k")
        former_secondary = Machine.objects.create(name="router", ip_address="10.0.0.2", encryption_key="k")
        MachineConnection.objects.create(primary_machine=primary, secondary_machine=former_secondary)
        self.assertEqual(load_machine_settings()[primary.pk].links, ())

    def test_links_to_secondaries_in_maintenance_are_ignored(self):
        primary = Machine.objects.create(name="saw", ip_address="10.0.0.1", encryption_key="k")
        secondary = Machine.objects.create(
            name="vacuum",
            type=Machine.MachineType.SECONDARY,
            state=Machine.MachineStatus.MAINTENANCE,
            ip_address="10.0.0.2",
            encryption_key="k",
        )
        MachineConnection.objects.create(primary_machine=primary, secondary_machine=secondary)
        self.assertEqual(load_machine_settings()[primary.pk].links, ())

    @override_settings(ENABLE_CLIENT_API=True)
    def test_saving_a_secondary_reloads_its_primaries(self):
        primary = Machine.objects.create(name="saw")
        secondary = Machine.objects.create(name="vacuum", type=Machine.MachineType.SECONDARY)
        MachineConnection.objects.create(primary_machine=primary, secondary_machine=secondary)
        with patch("machines.signals.bridge.notify_machine_changed") as notify:
            with self.captureOnCommitCallbacks(execute=True):
                secondary.state = Machine.MachineStatus.MAINTENANCE
                secondary.save()
        self.assertCountEqual([call.args[0] for call in notify.call_args_list], [secondary.pk, primary.pk])

    def test_secondary_machines_refuse_access_checks(self):
        secondary = Machine.objects.create(name="vacuum", type=Machine.MachineType.SECONDARY)
        with self.assertRaises(PermissionDenied) as context:
            check_access(secondary, "aabbccdd")
        self.assertEqual(context.exception.reason, UnsuccessfulReason.SECONDARY)


class LinkViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="admin@example.com", password="x")
        self.user.user_permissions.add(
            *Permission.objects.filter(codename__in=["view_machine", "change_machine"])
        )
        self.client.force_login(self.user)
        self.primary = Machine.objects.create(name="saw")
        self.secondary = Machine.objects.create(name="vacuum", type=Machine.MachineType.SECONDARY)

    def link(self):
        return MachineConnection.objects.create(
            primary_machine=self.primary, secondary_machine=self.secondary
        )

    def test_add_link(self):
        response = self.client.post(
            reverse("machines:add-link", args=[self.secondary.pk]),
            {"primary_machine": self.primary.pk, "mode": Mode.ACTIVE, "off_delay": 10},
        )
        self.assertRedirects(response, reverse("machines:detail", args=[self.secondary.pk]))
        link = MachineConnection.objects.get()
        self.assertEqual(
            (link.primary_machine, link.secondary_machine, link.mode, link.off_delay),
            (self.primary, self.secondary, Mode.ACTIVE, 10),
        )

    def test_only_unlinked_primary_machines_can_be_added(self):
        self.link()
        other = Machine.objects.create(name="other vacuum", type=Machine.MachineType.SECONDARY)
        response = self.client.get(reverse("machines:add-link", args=[self.secondary.pk]))
        self.assertEqual(list(response.context["form"].fields["primary_machine"].queryset), [])
        response = self.client.get(reverse("machines:add-link", args=[other.pk]))
        self.assertEqual(
            list(response.context["form"].fields["primary_machine"].queryset), [self.primary]
        )

    def test_links_need_a_secondary_machine(self):
        response = self.client.get(reverse("machines:add-link", args=[self.primary.pk]))
        self.assertEqual(response.status_code, 404)

    def test_edit_link_keeps_the_primary_machine(self):
        link = self.link()
        other = Machine.objects.create(name="router")
        self.client.post(
            reverse("machines:edit-link", args=[self.secondary.pk, link.pk]),
            {"primary_machine": other.pk, "mode": Mode.ACTIVE_UNTIL_LOCKED, "off_delay": 3},
        )
        link.refresh_from_db()
        self.assertEqual(
            (link.primary_machine, link.mode, link.off_delay),
            (self.primary, Mode.ACTIVE_UNTIL_LOCKED, 3),
        )

    def test_delete_link(self):
        link = self.link()
        response = self.client.post(reverse("machines:delete-link", args=[self.secondary.pk, link.pk]))
        self.assertRedirects(response, reverse("machines:detail", args=[self.secondary.pk]))
        self.assertFalse(MachineConnection.objects.exists())

    def test_link_views_need_change_permission(self):
        link = self.link()
        self.user.user_permissions.remove(Permission.objects.get(codename="change_machine"))
        response = self.client.post(reverse("machines:delete-link", args=[self.secondary.pk, link.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(MachineConnection.objects.exists())

    def test_detail_pages_list_links(self):
        self.link()
        response = self.client.get(reverse("machines:detail", args=[self.secondary.pk]))
        self.assertContains(response, reverse("machines:detail", args=[self.primary.pk]))
        self.assertContains(response, "Linked Primary Machines")
        response = self.client.get(reverse("machines:detail", args=[self.primary.pk]))
        self.assertContains(response, reverse("machines:detail", args=[self.secondary.pk]))
        self.assertContains(response, "Linked Machines")
