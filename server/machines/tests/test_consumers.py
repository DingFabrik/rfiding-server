from unittest.mock import AsyncMock, patch

from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.test import TransactionTestCase
from django.utils import translation

from machines.consumers import MachineLogConsumer, MachineStateConsumer
from machines.esphome import bridge, protocol
from machines.models import Machine
from access_log.models import AccessLog

User = get_user_model()


def build_scope(mac_address, user):
    return {
        "type": "websocket",
        "user": user,
        "url_route": {"kwargs": {"mac_address": mac_address}},
    }


async def grant(user, *codenames):
    permissions = [p async for p in Permission.objects.filter(codename__in=codenames)]
    await user.user_permissions.aadd(*permissions)
    return await User.objects.aget(pk=user.pk)


def communicator_for(consumer, user, mac_address="aa:bb:cc:dd:ee:ff", path="state"):
    communicator = WebsocketCommunicator(
        consumer.as_asgi(), f"/ws/machines/{mac_address}/{path}"
    )
    communicator.scope.update(build_scope(mac_address, user))
    return communicator


class MachineStateConsumerTests(TransactionTestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.user = User.objects.create_user(email="user@example.com", password="pass")

    async def test_anonymous_user_is_rejected(self):
        communicator = communicator_for(MachineStateConsumer, AnonymousUser())
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_user_without_permission_is_rejected(self):
        communicator = communicator_for(MachineStateConsumer, self.user)
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_unknown_machine_is_rejected(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(
            MachineStateConsumer, self.user, mac_address="11:22:33:44:55:66"
        )
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_sends_current_status_on_connect(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineStateConsumer, self.user)
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        # The machine manager is not running in tests.
        self.assertIn("Offline", await communicator.receive_from())
        await communicator.disconnect()

    async def test_status_uses_the_users_language(self):
        consumer = MachineStateConsumer()
        consumer.machine, consumer.language = self.machine, "en"
        consumer.send = AsyncMock()
        # A leftover German activation must not leak into an English user's page.
        with translation.override("de"):
            await consumer.send_status({"state": "standby"})
        self.assertIn("Send Command", consumer.send.call_args.args[0])

    async def test_state_pushed_by_manager_is_rendered(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineStateConsumer, self.user)
        await communicator.connect()
        await communicator.receive_from()

        await get_channel_layer().group_send(
            protocol.machine_group(self.machine.pk),
            {
                "type": "machine.state",
                "status": {"connected": True, "verified": True, "state": "enabled"},
            },
        )
        response = await communicator.receive_from()
        self.assertIn("Enabled", response)
        self.assertNotIn("Unverified", response)
        await communicator.disconnect()

    async def test_diagnostics_update_without_the_command_menu(self):
        consumer = MachineStateConsumer()
        consumer.machine, consumer.language = self.machine, "de"
        consumer.send = AsyncMock()
        wifi = {"name": "WiFi <Signal>", "value": -67.46, "decimals": 1, "unit": "dBm"}
        text = {"name": "Reset Reason", "value": "Power On", "decimals": None, "unit": ""}
        status = {"state": "standby", "diagnostics": []}

        await consumer.send_status(status)
        html = consumer.send.call_args.args[0]
        self.assertIn("command_dropdown", html)
        self.assertRegex(html, r'id="machine_diagnostics"[^>]* hidden>')

        await consumer.send_status({**status, "diagnostics": [wifi, text]})
        html = consumer.send.call_args.args[0]
        self.assertNotIn("command_dropdown", html)
        self.assertNotRegex(html, r'id="machine_diagnostics"[^>]* hidden>')
        self.assertIn("WiFi &lt;Signal&gt;", html)
        self.assertIn("-67,5 dBm", html)
        self.assertIn("Power On", html)

        consumer.send.reset_mock()
        await consumer.send_status({**status, "diagnostics": [wifi, text]})
        consumer.send.assert_not_awaited()

        await consumer.send_status({"state": "enabled", "diagnostics": [wifi, text]})
        html = consumer.send.call_args.args[0]
        self.assertIn("command_dropdown", html)
        self.assertNotIn("machine_diagnostics", html)

    async def test_unverified_server_is_shown(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineStateConsumer, self.user)
        await communicator.connect()
        await communicator.receive_from()

        await get_channel_layer().group_send(
            protocol.machine_group(self.machine.pk),
            {
                "type": "machine.state",
                "status": {"connected": True, "verified": False, "state": "standby"},
            },
        )
        self.assertIn("Unverified", await communicator.receive_from())
        await communicator.disconnect()

    async def test_no_badge_when_verification_is_off(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineStateConsumer, self.user)
        await communicator.connect()
        await communicator.receive_from()

        await get_channel_layer().group_send(
            protocol.machine_group(self.machine.pk),
            {
                "type": "machine.state",
                "status": {"connected": True, "verified": None, "state": "standby"},
            },
        )
        self.assertNotIn("Unverified", await communicator.receive_from())
        await communicator.disconnect()

    async def test_command_ignored_without_send_permission(self):
        self.user = await grant(self.user, "view_machine_state")
        with patch(
            "machines.consumers.bridge.asend_command", new_callable=AsyncMock
        ) as send:
            communicator = communicator_for(MachineStateConsumer, self.user)
            await communicator.connect()
            await communicator.receive_from()
            await communicator.send_json_to({"command": "enable"})
            await communicator.receive_nothing(timeout=0.1)
            send.assert_not_awaited()
            await communicator.disconnect()

    async def test_command_forwarded_with_send_permission(self):
        self.user = await grant(
            self.user, "view_machine_state", "send_machine_commands"
        )
        with patch(
            "machines.consumers.bridge.asend_command", new_callable=AsyncMock
        ) as send:
            communicator = communicator_for(MachineStateConsumer, self.user)
            await communicator.connect()
            await communicator.receive_from()
            await communicator.send_json_to({"command": "enable"})
            await communicator.receive_nothing(timeout=0.1)
            send.assert_awaited_once_with(self.machine.pk, "enable", None)
            await communicator.disconnect()

    async def test_enable_is_logged_as_remote_with_the_user(self):
        self.user = await grant(
            self.user, "view_machine_state", "send_machine_commands"
        )
        with patch("machines.consumers.bridge.asend_command", new_callable=AsyncMock):
            communicator = communicator_for(MachineStateConsumer, self.user)
            await communicator.connect()
            await communicator.receive_from()
            await communicator.send_json_to({"command": "restart"})
            await communicator.send_json_to({"command": "enable"})
            await communicator.receive_nothing(timeout=0.5)
            await communicator.disconnect()
        log = await AccessLog.objects.aget()
        self.assertEqual((log.type, log.token_id, log.remote, log.user_id), ("enabled", None, True, self.user.pk))

    async def test_failed_command_is_reported(self):
        self.user = await grant(
            self.user, "view_machine_state", "send_machine_commands"
        )
        with patch(
            "machines.consumers.bridge.asend_command",
            new_callable=AsyncMock,
            side_effect=bridge.CommandFailed("Machine is offline"),
        ):
            communicator = communicator_for(MachineStateConsumer, self.user)
            await communicator.connect()
            await communicator.receive_from()
            await communicator.send_json_to({"command": "enable"})
            self.assertIn("Machine is offline", await communicator.receive_from())
            await communicator.disconnect()


class MachineLogConsumerTests(TransactionTestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.user = User.objects.create_user(email="user@example.com", password="pass")

    async def test_anonymous_user_is_rejected(self):
        communicator = communicator_for(MachineLogConsumer, AnonymousUser(), path="logs")
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_state_permission_alone_is_rejected(self):
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineLogConsumer, self.user, path="logs")
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_subscribes_streams_and_unsubscribes(self):
        self.user = await grant(self.user, "view_machine_logs")
        with (
            patch(
                "machines.consumers.bridge.asubscribe_logs", new_callable=AsyncMock
            ) as subscribe,
            patch(
                "machines.consumers.bridge.aunsubscribe_logs", new_callable=AsyncMock
            ) as unsubscribe,
        ):
            communicator = communicator_for(MachineLogConsumer, self.user, path="logs")
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await communicator.receive_nothing(timeout=0.1)
            subscribe.assert_awaited_once()
            self.assertEqual(subscribe.await_args.args[0], self.machine.pk)
            channel_name = subscribe.await_args.args[1]

            await get_channel_layer().send(
                channel_name,
                {"type": "machine.log", "level": 1, "message": "Something broke"},
            )
            response = await communicator.receive_from()
            self.assertIn("Something broke", response)
            self.assertIn("text-error", response)

            await communicator.disconnect()
            unsubscribe.assert_awaited_once_with(self.machine.pk, channel_name)


class MachineConsumerHostileInputTests(TransactionTestCase):
    def setUp(self):
        self.machine = Machine.objects.create(
            mac_address="aa:bb:cc:dd:ee:ff", hostname="test", name="test"
        )
        self.user = User.objects.create_user(email="user@example.com", password="pass")

    async def connected(self):
        self.user = await grant(self.user, "view_machine_state", "send_machine_commands")
        communicator = communicator_for(MachineStateConsumer, self.user)
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await communicator.receive_from()
        return communicator

    async def test_messages_that_are_not_command_objects_are_ignored(self):
        with patch("machines.consumers.bridge.asend_command", new_callable=AsyncMock) as send:
            communicator = await self.connected()
            for message in ("[1, 2]", '"enable"', "42", "null", "{broken", '{"command": null}'):
                await communicator.send_to(text_data=message)
            await communicator.receive_nothing(timeout=0.1)
            send.assert_not_awaited()
            # Still connected and working.
            await communicator.send_json_to({"command": "enable"})
            await communicator.receive_nothing(timeout=0.1)
            send.assert_awaited_once_with(self.machine.pk, "enable", None)
            await communicator.disconnect()

    async def test_bad_commands_are_reported_not_sent(self):
        with (
            patch("machines.consumers.bridge.arequest", new_callable=AsyncMock) as request,
            patch(
                "machines.consumers.bridge.aget_status",
                new_callable=AsyncMock,
                return_value=dict(bridge.DISCONNECTED_STATUS),
            ),
        ):
            communicator = await self.connected()
            for command in ("format_disk", ["enable"], {"x": 1}, 1, True):
                await communicator.send_json_to({"command": command})
                self.assertIn("Unknown command", await communicator.receive_from())
            request.assert_not_awaited()
            await communicator.disconnect()

    async def test_log_messages_are_escaped(self):
        self.user = await grant(self.user, "view_machine_logs")
        with (
            patch("machines.consumers.bridge.asubscribe_logs", new_callable=AsyncMock) as subscribe,
            patch("machines.consumers.bridge.aunsubscribe_logs", new_callable=AsyncMock),
        ):
            communicator = communicator_for(MachineLogConsumer, self.user, path="logs")
            await communicator.connect()
            await communicator.receive_nothing(timeout=0.1)
            await get_channel_layer().send(
                subscribe.await_args.args[1],
                {"type": "machine.log", "level": 3, "message": "<img src=x onerror=alert(1)>"},
            )
            response = await communicator.receive_from()
            self.assertNotIn("<img", response)
            self.assertIn("&lt;img", response)
            await communicator.disconnect()

    async def test_inactive_machine_is_rejected(self):
        await Machine.objects.filter(pk=self.machine.pk).aupdate(state=Machine.MachineStatus.INACTIVE)
        self.user = await grant(self.user, "view_machine_state")
        communicator = communicator_for(MachineStateConsumer, self.user)
        connected, _ = await communicator.connect()
        self.assertFalse(connected)
        await communicator.disconnect()

    async def test_malformed_mac_in_the_url_is_rejected(self):
        self.user = await grant(self.user, "view_machine_state")
        for mac in ("zz", "", "aa:bb:cc:dd:ee:ff:00", "%"):
            communicator = communicator_for(MachineStateConsumer, self.user, mac_address=mac)
            connected, _ = await communicator.connect()
            self.assertFalse(connected, mac)
            await communicator.disconnect()

    async def test_log_consumer_ignores_client_messages(self):
        self.user = await grant(self.user, "view_machine_logs")
        with (
            patch("machines.consumers.bridge.asubscribe_logs", new_callable=AsyncMock) as subscribe,
            patch("machines.consumers.bridge.aunsubscribe_logs", new_callable=AsyncMock),
        ):
            communicator = communicator_for(MachineLogConsumer, self.user, path="logs")
            await communicator.connect()
            for message in ("{broken", "[1]", '{"command": "enable"}'):
                await communicator.send_to(text_data=message)
            self.assertTrue(await communicator.receive_nothing(timeout=0.1))
            # Still connected: log lines keep arriving.
            await get_channel_layer().send(
                subscribe.await_args.args[1], {"type": "machine.log", "level": 3, "message": "still here"}
            )
            self.assertIn("still here", await communicator.receive_from())
            await communicator.disconnect()
