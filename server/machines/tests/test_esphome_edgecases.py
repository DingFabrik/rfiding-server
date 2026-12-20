"""Edge cases and failure handling of the machine manager, its device connections and the bridge.

test_esphome.py covers the normal procedures; these tests cover what a flaky network,
an unexpected firmware, a briefly unavailable Redis or a confused client can do.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aioesphomeapi import (
    APIConnectionError,
    ExecuteServiceResponse,
    HomeassistantServiceCall,
    LogLevel,
    SupportsResponseType,
)
from channels.exceptions import ChannelFull
from channels.layers import InMemoryChannelLayer
from django.test import TestCase, override_settings

from machines.esphome import bridge, manager as manager_module, protocol
from machines.esphome.connection import CommandError, DeviceConnection, parse_log_message
from machines.esphome.manager import DeviceManager, load_machine_settings
from machines.models import Machine

from .test_esphome import (
    ENTITIES,
    LOCKER_CONFIG,
    SERVICES,
    FakeConnection,
    fake_service,
    make_settings,
    state,
)


class ParseLogMessageTests(TestCase):
    def test_strips_terminal_colours(self):
        self.assertEqual(parse_log_message(b"\x1b[0;32m[I][app]: ready\x1b[0m"), "[I][app]: ready")

    def test_invalid_utf8_is_shown_as_hex(self):
        self.assertEqual(parse_log_message(b"\xff\xfe"), "fffe")

    def test_empty_message(self):
        self.assertEqual(parse_log_message(b""), "")


class ConnectionTestCase(TestCase):
    def setUp(self):
        client_patcher = patch("machines.esphome.connection.APIClient")
        reconnect_patcher = patch("machines.esphome.connection.ReconnectLogic")
        self.client_cls = client_patcher.start()
        self.reconnect_cls = reconnect_patcher.start()
        self.addCleanup(client_patcher.stop)
        self.addCleanup(reconnect_patcher.stop)
        self.reconnect = self.reconnect_cls.return_value
        self.reconnect.start = AsyncMock()
        self.reconnect.stop = AsyncMock()
        self.client = self.client_cls.return_value
        self.client.disconnect = AsyncMock()
        self.services = list(SERVICES)
        self.client.device_info_and_list_entities = AsyncMock(
            side_effect=lambda: (SimpleNamespace(project_version="1.2.3"), ENTITIES, self.services)
        )
        self.client.execute_service = AsyncMock(return_value=ExecuteServiceResponse(success=True))
        self.manager = MagicMock()
        self.manager.publish_status = AsyncMock()
        self.manager.forward_log = AsyncMock()
        self.manager.has_log_listeners.return_value = False

    async def connect(self, settings=None):
        connection = DeviceConnection(settings or make_settings(), self.manager)
        await connection._on_connect()
        await self.settle(connection)
        self.client.execute_service.reset_mock()
        self.manager.publish_status.reset_mock()
        return connection

    async def settle(self, connection):
        while connection._tasks:
            await asyncio.gather(*connection._tasks, return_exceptions=True)

    def executed(self, name):
        return [
            call for call in self.client.execute_service.await_args_list if call.args[0].name == name
        ]


class ConnectionLifecycleTests(ConnectionTestCase):
    def test_str_names_machine_and_address(self):
        connection = DeviceConnection(make_settings(name="Laser", address="10.0.0.7"), self.manager)
        self.assertEqual(str(connection), "Laser (10.0.0.7)")

    def test_machine_without_mac_address_skips_the_mac_check(self):
        DeviceConnection(make_settings(mac_address=None), self.manager)
        self.assertIsNone(self.client_cls.call_args.kwargs["expected_mac"])

    def test_mac_address_is_normalised_for_the_check(self):
        DeviceConnection(make_settings(mac_address="AA-BB-CC-DD-EE-FF"), self.manager)
        self.assertEqual(self.client_cls.call_args.kwargs["expected_mac"], "aabbccddeeff")

    async def test_start_and_stop(self):
        connection = await self.connect()
        await connection.start()
        self.reconnect.start.assert_awaited_once()
        await connection.stop()
        self.reconnect.stop.assert_awaited_once()
        self.client.disconnect.assert_awaited_once()
        self.assertFalse(connection.connected)
        self.assertEqual(connection.status()["state"], "disconnected")

    async def test_reconnect_starts_fresh(self):
        connection = await self.connect()
        connection._on_state(state(1, "enabled"))
        await connection._on_disconnect(False)
        await connection._on_connect()
        await self.settle(connection)
        # States of the old connection are not shown as current.
        self.assertEqual(connection.status()["state"], "unknown")

    async def test_firmware_version_may_be_missing(self):
        self.client.device_info_and_list_entities = AsyncMock(
            return_value=(SimpleNamespace(project_version=""), ENTITIES, SERVICES)
        )
        connection = await self.connect()
        self.assertIsNone(connection.status()["firmware_version"])

    async def test_open_log_window_starts_streaming_on_connect(self):
        self.manager.has_log_listeners.return_value = True
        await self.connect()
        self.client.subscribe_logs.assert_called_once()
        self.assertEqual(self.client.subscribe_logs.call_args.args[1], LogLevel.LOG_LEVEL_DEBUG)

    async def test_firmware_without_verification_is_warned_about_and_never_asked(self):
        self.services = [s for s in SERVICES if s.name != protocol.ACTION_AUTHENTICATE]
        with self.assertLogs("machines.esphome.connection", "WARNING") as logs:
            connection = await self.connect()
        self.assertIn("does not support server verification", logs.output[0])
        connection._on_state(state(2, "nonce"))
        await self.settle(connection)
        self.assertEqual(self.executed(protocol.ACTION_AUTHENTICATE), [])
        self.assertFalse(connection.status()["verified"])

    async def test_failing_background_task_is_logged(self):
        connection = await self.connect()
        self.manager.publish_status.side_effect = RuntimeError("boom")
        with self.assertLogs("machines.esphome.connection", "ERROR") as logs:
            connection._on_state(state(1, "enabled"))
            await self.settle(connection)
        self.assertIn("failed", logs.output[0])


class ConnectionStateTests(ConnectionTestCase):
    async def test_device_state_changes_reach_the_linked_machines(self):
        connection = await self.connect()
        connection._on_state(state(1, "enabled"))
        self.manager.device_state_changed.assert_called_once_with(connection)
        await connection._on_disconnect(False)
        self.assertEqual(self.manager.device_state_changed.call_count, 2)

    async def test_unknown_entities_are_ignored(self):
        connection = await self.connect()
        connection._on_state(state(99, "whatever"))
        await self.settle(connection)
        self.manager.publish_status.assert_not_awaited()
        self.assertNotIn(99, connection.states)

    async def test_missing_state_is_none(self):
        connection = await self.connect()
        connection._on_state(state(4, 120.5))
        connection._on_state(SimpleNamespace(key=4, state=0.0, missing_state=True))
        self.assertIsNone(connection.status()["power"])

    async def test_device_confirming_verification_needs_no_signature(self):
        connection = await self.connect()
        connection._on_state(state(3, True))
        await self.settle(connection)
        self.assertTrue(connection.verified)
        self.assertEqual(self.executed(protocol.ACTION_AUTHENTICATE), [])

    async def test_device_rejecting_a_signed_challenge_does_not_loop(self):
        connection = await self.connect()
        connection._on_state(state(2, "nonce"))
        await self.settle(connection)
        # The device says "not verified" for the challenge we already signed.
        for _ in range(3):
            connection._on_state(state(3, True))
            connection._on_state(state(3, False))
            await self.settle(connection)
        self.assertEqual(len(self.executed(protocol.ACTION_AUTHENTICATE)), 1)

    async def test_empty_challenge_is_not_signed(self):
        connection = await self.connect()
        connection._on_state(state(2, ""))
        await self.settle(connection)
        self.assertEqual(self.executed(protocol.ACTION_AUTHENTICATE), [])

    async def test_challenge_arriving_after_disconnect_is_not_signed(self):
        connection = await self.connect()
        connection.states[protocol.ENTITY_CHALLENGE] = "nonce"
        await connection._on_disconnect(True)
        await connection.authenticate()
        self.client.execute_service.assert_not_awaited()

    async def test_rejected_signature_is_logged_and_not_verified(self):
        connection = await self.connect()
        self.client.execute_service.return_value = ExecuteServiceResponse(
            success=False, error_message="bad signature"
        )
        with self.assertLogs("machines.esphome.connection", "WARNING") as logs:
            connection._on_state(state(2, "nonce"))
            await self.settle(connection)
        self.assertIn("bad signature", logs.output[0])
        self.assertFalse(connection.verified)

    async def test_status_skips_compartments_that_are_not_plain_numbers(self):
        config = {"compartments": [{"id": "1", "name": "a"}, {"id": "²", "name": "b"}, {"id": "x", "name": "c"}]}
        connection = await self.connect(make_settings(config=config))
        self.assertEqual([c["id"] for c in connection.status()["compartments"]], ["1"])

    async def test_status_sorts_compartments_by_number(self):
        config = {"compartments": [{"id": "10", "name": "a"}, {"id": "2", "name": "b"}, {"id": "1", "name": "c"}]}
        connection = await self.connect(make_settings(config=config))
        self.assertEqual([c["id"] for c in connection.status()["compartments"]], ["1", "2", "10"])

    async def test_status_without_compartments(self):
        connection = await self.connect(make_settings(config={}))
        self.assertEqual(connection.status()["compartments"], [])


class ConnectionRequestTests(ConnectionTestCase):
    async def request(self, connection, call):
        connection._on_service_call(call)
        await self.settle(connection)

    async def test_template_data_overrides_data(self):
        connection = await self.connect()
        call = HomeassistantServiceCall(
            service=protocol.REQUEST_CHECK_ACCESS,
            data={"token": "a"},
            data_template={"token": "b"},
            call_id=1,
        )
        with patch("machines.esphome.connection.handle_request", return_value={}) as handler:
            await self.request(connection, call)
        self.assertEqual(handler.call_args.args[2], {"token": "b"})

    async def test_unexpected_error_is_answered_without_details(self):
        connection = await self.connect()
        call = HomeassistantServiceCall(service=protocol.REQUEST_CONFIG, call_id=3)
        with patch(
            "machines.esphome.connection.handle_request", side_effect=RuntimeError("db password wrong")
        ), self.assertLogs("machines.esphome.connection", "ERROR"):
            await self.request(connection, call)
        self.client.send_homeassistant_action_response.assert_called_once_with(
            3, False, "Internal error", b""
        )

    async def test_unserialisable_result_is_an_internal_error(self):
        connection = await self.connect()
        call = HomeassistantServiceCall(service=protocol.REQUEST_CONFIG, call_id=4)
        with patch(
            "machines.esphome.connection.handle_request", return_value={"x": object()}
        ), self.assertLogs("machines.esphome.connection", "ERROR"):
            await self.request(connection, call)
        self.client.send_homeassistant_action_response.assert_called_once_with(
            4, False, "Internal error", b""
        )

    async def test_request_without_call_id_is_handled_but_not_answered(self):
        connection = await self.connect()
        call = HomeassistantServiceCall(service=protocol.REQUEST_DISABLED, call_id=0)
        with patch("machines.esphome.connection.handle_request", return_value={}) as handler:
            await self.request(connection, call)
        handler.assert_called_once()
        self.client.send_homeassistant_action_response.assert_not_called()

    async def test_answer_to_a_dropped_connection_is_only_logged(self):
        connection = await self.connect()
        self.client.send_homeassistant_action_response.side_effect = APIConnectionError("gone")
        call = HomeassistantServiceCall(service=protocol.REQUEST_CHECK_ACCESS, call_id=5)
        with patch("machines.esphome.connection.handle_request", return_value={}), self.assertLogs(
            "machines.esphome.connection", "WARNING"
        ):
            await self.request(connection, call)

    async def test_requests_are_answered_independently(self):
        connection = await self.connect()
        calls = [
            HomeassistantServiceCall(service=protocol.REQUEST_CHECK_ACCESS, data={"token": str(i)}, call_id=i)
            for i in range(1, 21)
        ]
        with patch(
            "machines.esphome.connection.handle_request",
            side_effect=lambda pk, service, data: {"token": data["token"]},
        ):
            for call in calls:
                connection._on_service_call(call)
            await self.settle(connection)
        answered = {
            c.args[0]: c.args[3] for c in self.client.send_homeassistant_action_response.call_args_list
        }
        self.assertEqual(answered, {i: f'{{"token": "{i}"}}'.encode() for i in range(1, 21)})

    async def test_logs_are_forwarded(self):
        connection = await self.connect()
        connection._on_log(SimpleNamespace(level=3, message=b"\x1b[33mwarm\x1b[0m"))
        await self.settle(connection)
        self.manager.forward_log.assert_awaited_once_with(1, 3, "warm")


class ConnectionActionTests(ConnectionTestCase):
    async def test_connection_error_becomes_command_error(self):
        connection = await self.connect()
        self.client.execute_service.side_effect = APIConnectionError("socket closed")
        with self.assertRaisesMessage(CommandError, "socket closed"):
            await connection.run_command(protocol.ACTION_ENABLE)

    async def test_failed_action_without_message(self):
        connection = await self.connect()
        self.client.execute_service.return_value = ExecuteServiceResponse(success=False)
        with self.assertRaisesMessage(CommandError, "rfiding_authenticate failed"):
            await connection.call_action(protocol.ACTION_AUTHENTICATE, {"signature": "x"})

    async def test_action_that_returns_data_asks_for_it(self):
        self.services = [*SERVICES, fake_service("info", SupportsResponseType.ONLY)]
        connection = await self.connect()
        await connection.call_action("info")
        self.assertIs(self.executed("info")[0].kwargs["return_response"], True)

    async def test_action_from_old_api_without_response_support(self):
        self.services = [*SERVICES, fake_service("legacy", None)]
        connection = await self.connect()
        await connection.call_action("legacy")
        self.assertIsNone(self.executed("legacy")[0].kwargs["return_response"])

    async def test_firmware_with_other_action_arguments(self):
        connection = await self.connect()
        # What the real client raises when the declared arguments don't fit the data.
        for error in (KeyError("config"), TypeError("expected str"), ValueError("bad value")):
            self.client.execute_service.side_effect = error
            with self.assertRaisesMessage(CommandError, "takes other arguments"):
                await connection.call_action(protocol.ACTION_SET_CONFIG, {"config": "{}"})

    async def test_config_push_survives_firmware_with_other_arguments(self):
        connection = await self.connect()
        self.client.execute_service.side_effect = KeyError("settings")
        with self.assertLogs("machines.esphome.connection", "WARNING"):
            self.assertFalse(await connection.push_config())

    async def test_config_push_needs_connection_and_support(self):
        connection = DeviceConnection(make_settings(), self.manager)
        self.assertFalse(await connection.push_config())
        self.services = [s for s in SERVICES if s.name != protocol.ACTION_SET_CONFIG]
        connection = await self.connect()
        self.assertFalse(await connection.push_config())
        self.client.execute_service.assert_not_awaited()

    async def test_reload_falls_back_to_the_device_action(self):
        self.services = [s for s in SERVICES if s.name != protocol.ACTION_SET_CONFIG]
        connection = await self.connect()
        await connection.run_command(protocol.ACTION_RELOAD_CONFIG)
        self.assertEqual(len(self.executed(protocol.ACTION_RELOAD_CONFIG)), 1)

    async def test_reload_falls_back_when_the_push_fails(self):
        connection = await self.connect()
        self.client.execute_service.side_effect = [
            ExecuteServiceResponse(success=False, error_message="too big"),
            None,
        ]
        with self.assertLogs("machines.esphome.connection", "WARNING"):
            await connection.run_command(protocol.ACTION_RELOAD_CONFIG)
        self.assertEqual(len(self.executed(protocol.ACTION_RELOAD_CONFIG)), 1)

    async def test_unknown_commands_are_refused(self):
        connection = await self.connect()
        for command in ("self_destruct", "", None, protocol.ACTION_AUTHENTICATE, protocol.ACTION_SET_CONFIG):
            with self.assertRaisesMessage(CommandError, "Unknown command"):
                await connection.run_command(command)
        self.client.execute_service.assert_not_awaited()

    async def test_compartment_ids_from_clients_are_checked(self):
        config = {"compartments": [*LOCKER_CONFIG["compartments"], {"id": "²", "name": "odd"}]}
        connection = await self.connect(make_settings(config=config))
        for compartment in ("²", "A", 2.0, True, "02", " 1", "", {"id": "1"}, ["1"]):
            with self.assertRaisesMessage(CommandError, "Unknown compartment"):
                await connection.run_command(protocol.ACTION_OPEN_COMPARTMENT, compartment)
        self.client.execute_service.assert_not_awaited()

    async def test_machine_without_compartments_opens_none(self):
        connection = await self.connect(make_settings(config={}))
        with self.assertRaisesMessage(CommandError, "Unknown compartment"):
            await connection.run_command(protocol.ACTION_OPEN_COMPARTMENT, "1")


class LogStreamingTests(ConnectionTestCase):
    async def test_offline_machine_does_not_stream(self):
        connection = DeviceConnection(make_settings(), self.manager)
        connection.set_log_streaming(True)
        self.client.subscribe_logs.assert_not_called()

    async def test_enable_once_and_disable(self):
        connection = await self.connect()
        unsubscribe = MagicMock()
        stop_device = MagicMock()
        self.client.subscribe_logs.side_effect = [unsubscribe, stop_device]
        connection.set_log_streaming(True)
        connection.set_log_streaming(True)
        self.assertEqual(self.client.subscribe_logs.call_count, 1)
        connection.set_log_streaming(False)
        unsubscribe.assert_called_once()
        # Tells the device to stop sending, then drops that subscription too.
        self.assertEqual(self.client.subscribe_logs.call_args.args[1], LogLevel.LOG_LEVEL_NONE)
        stop_device.assert_called_once()
        connection.set_log_streaming(False)
        self.assertEqual(self.client.subscribe_logs.call_count, 2)

    async def test_connection_dropping_while_changing_streaming_is_logged(self):
        connection = await self.connect()
        self.client.subscribe_logs.side_effect = APIConnectionError("not connected")
        with self.assertLogs("machines.esphome.connection", "WARNING"):
            connection.set_log_streaming(True)
        self.assertIsNone(connection._unsubscribe_logs)
        # The next attempt subscribes again.
        self.client.subscribe_logs.side_effect = None
        connection.set_log_streaming(True)
        self.assertIsNotNone(connection._unsubscribe_logs)

    async def test_disconnect_forgets_the_subscription(self):
        connection = await self.connect()
        connection.set_log_streaming(True)
        await connection._on_disconnect(False)
        await connection._on_connect()
        connection.set_log_streaming(True)
        self.assertEqual(self.client.subscribe_logs.call_count, 2)


class LoadSettingsTests(TestCase):
    def test_single_machine(self):
        first = Machine.objects.create(name="a", encryption_key="k", ip_address="10.0.0.1")
        Machine.objects.create(name="b", encryption_key="k", ip_address="10.0.0.2")
        self.assertEqual(list(load_machine_settings(first.pk)), [first.pk])
        self.assertEqual(load_machine_settings(999), {})

    def test_locker_lists_its_compartments(self):
        locker = Machine.objects.create(
            name="locker", type="lock_group", encryption_key="k", ip_address="10.0.0.1"
        )
        Machine.objects.create(name="c1", type="compartment", parent=locker, compartment_id="1")
        Machine.objects.create(name="c2", type="compartment", parent=locker, compartment_id="")
        settings = load_machine_settings(locker.pk)[locker.pk]
        self.assertEqual([c["id"] for c in settings.config["compartments"]], ["1"])

    def test_empty_api_key_means_none(self):
        machine = Machine.objects.create(name="a", encryption_key="k", ip_address="10.0.0.1", api_key="")
        self.assertIsNone(load_machine_settings(machine.pk)[machine.pk].api_key)


class ManagerTestCase(TestCase):
    def setUp(self):
        # In setUp, not as a class decorator: that wouldn't reach the subclasses' tests.
        patcher = patch("machines.esphome.manager.DeviceConnection", FakeConnection)
        patcher.start()
        self.addCleanup(patcher.stop)
        FakeConnection.instances = []
        self.settings = {1: make_settings(1), 2: make_settings(2, address="10.0.0.2")}
        self.layer = InMemoryChannelLayer()
        self.manager = DeviceManager(
            channel_layer=self.layer,
            load_settings=lambda pk=None: {
                key: value for key, value in self.settings.items() if pk is None or key == pk
            },
        )

    async def settle(self):
        while self.manager._tasks:
            await asyncio.gather(*self.manager._tasks, return_exceptions=True)

    async def request(self, message):
        reply_channel = await self.layer.new_channel()
        await self.manager.dispatch({**message, "reply_channel": reply_channel})
        return await self.layer.receive(reply_channel)


class ManagerRunTests(ManagerTestCase):
    async def test_needs_a_channel_layer(self):
        with patch("machines.esphome.manager.get_channel_layer", return_value=None):
            manager = DeviceManager()
        with self.assertRaisesMessage(RuntimeError, "CHANNEL_LAYERS"):
            await manager.run()

    async def test_shutdown_stops_every_connection_even_if_one_fails(self):
        await self.manager.sync()
        first, second = self.manager.connections.values()
        first.stop.side_effect = RuntimeError("socket already closed")
        self.manager.channel = await self.layer.new_channel()
        await self.layer.group_add(protocol.MANAGER_GROUP, self.manager.channel)
        pending = self.manager._spawn(asyncio.sleep(60))
        await self.manager.shutdown()
        second.stop.assert_awaited_once()
        self.assertEqual(self.manager.connections, {})
        await asyncio.gather(pending, return_exceptions=True)
        self.assertTrue(pending.cancelled())
        self.assertNotIn(self.manager.channel, self.layer.groups.get(protocol.MANAGER_GROUP, {}))

    async def test_shutdown_before_start(self):
        await self.manager.shutdown()
        self.assertEqual(self.manager.connections, {})

    async def test_cancelling_run_shuts_down(self):
        task = asyncio.create_task(self.manager.run())
        while len(self.manager.connections) < 2:
            await asyncio.sleep(0)
        connections = list(self.manager.connections.values())
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        for connection in connections:
            connection.stop.assert_awaited_once()

    async def test_failing_initial_sync_ends_run_so_the_service_restarts(self):
        self.manager.load_settings = MagicMock(side_effect=RuntimeError("database is down"))
        with self.assertRaisesMessage(RuntimeError, "database is down"):
            await self.manager.run()

    async def test_receive_loop_survives_a_channel_layer_outage(self):
        await self.manager.sync()
        self.manager.channel = "manager-channel"
        messages = [
            ConnectionError("redis gone"),
            {"type": "machine.command", "machine": 1, "command": "enable"},
        ]

        async def receive(channel):
            if not messages:
                await asyncio.sleep(60)
            item = messages.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        self.layer.receive = receive
        with patch.object(manager_module, "RECEIVE_RETRY_DELAY", 0), self.assertLogs(
            "machines.esphome.manager", "ERROR"
        ):
            loop = asyncio.create_task(self.manager._receive_loop())
            while not self.manager.connections[1].run_command.await_count:
                await asyncio.sleep(0)
            loop.cancel()
            await asyncio.gather(loop, return_exceptions=True)
        # The machines stayed connected through the outage.
        for connection in self.manager.connections.values():
            connection.stop.assert_not_awaited()

    async def test_maintenance_loop_resyncs_and_survives_errors(self):
        await self.manager.sync()
        self.manager.channel = await self.layer.new_channel()
        calls = []

        def load(pk=None):
            calls.append(pk)
            if len(calls) == 1:
                raise RuntimeError("database is down")
            return {1: make_settings(1)}

        self.manager.load_settings = load
        self.manager.log_listeners = {1: {"old": 0}}
        with patch.object(protocol, "RESYNC_INTERVAL", 0), self.assertLogs(
            "machines.esphome.manager", "ERROR"
        ):
            loop = asyncio.create_task(self.manager._maintenance_loop())
            while set(self.manager.connections) != {1}:
                await asyncio.sleep(0)
            loop.cancel()
            await asyncio.gather(loop, return_exceptions=True)
        self.assertEqual(set(self.manager.connections), {1})
        self.assertEqual(self.manager.log_listeners, {})
        # Re-joins the group, which expires in the Redis channel layer.
        self.assertIn(self.manager.channel, self.layer.groups[protocol.MANAGER_GROUP])

    async def test_failing_task_is_logged(self):
        async def fail():
            raise RuntimeError("boom")

        with self.assertLogs("machines.esphome.manager", "ERROR"):
            self.manager._spawn(fail())
            await self.settle()


class ManagerDispatchTests(ManagerTestCase):
    async def test_unknown_request(self):
        reply = await self.request({"type": "machine.self_destruct"})
        self.assertEqual(reply["ok"], False)
        self.assertIn("Unknown request", reply["error"])

    async def test_message_without_type(self):
        reply = await self.request({})
        self.assertFalse(reply["ok"])

    async def test_unexpected_error_is_replied_without_details(self):
        await self.manager.sync()
        self.manager.connections[1].run_command.side_effect = RuntimeError("secret detail")
        with self.assertLogs("machines.esphome.manager", "ERROR"):
            reply = await self.request({"type": "machine.command", "machine": 1, "command": "enable"})
        self.assertEqual(reply, {"type": "machine.reply", "ok": False, "error": "Internal error"})

    async def test_message_without_reply_channel_is_handled_silently(self):
        await self.manager.sync()
        await self.manager.dispatch({"type": "machine.command", "machine": 1, "command": "enable"})
        self.manager.connections[1].run_command.assert_awaited_once()
        await self.manager.dispatch({"type": "bogus"})

    async def test_command_for_missing_machine(self):
        for machine in (None, 99, "1"):
            reply = await self.request({"type": "machine.command", "machine": machine, "command": "enable"})
            self.assertEqual(reply["error"], "Machine is not connected over the API")

    async def test_status_reply(self):
        await self.manager.sync()
        reply = await self.request({"type": "machine.status", "machine": 1})
        self.assertEqual(reply["status"]["state"], "standby")

    async def test_changed_machine_that_is_no_longer_managed_is_dropped(self):
        await self.manager.sync()
        removed = self.manager.connections[2]
        del self.settings[2]
        await self.manager.dispatch({"type": "machine.changed", "machine": 2})
        self.assertNotIn(2, self.manager.connections)
        removed.stop.assert_awaited_once()
        # And one that was never managed.
        await self.manager.dispatch({"type": "machine.changed", "machine": 42})
        self.assertNotIn(42, self.manager.connections)

    async def test_new_machine_is_connected_when_changed(self):
        self.settings = {}
        await self.manager.sync()
        self.settings[3] = make_settings(3)
        await self.manager.dispatch({"type": "machine.changed", "machine": 3})
        self.manager.connections[3].start.assert_awaited_once()

    async def test_burst_of_changes_restarts_an_offline_machine_once(self):
        await self.manager.sync()
        before = len(FakeConnection.instances)
        await asyncio.gather(
            *(self.manager.dispatch({"type": "machine.changed", "machine": 1}) for _ in range(10))
        )
        self.assertEqual(len(FakeConnection.instances), before + 1)
        live = [c for c in FakeConnection.instances if c.pk == 1 and not c.stop.await_count]
        self.assertEqual(live, [self.manager.connections[1]])

    async def test_failing_database_during_change_is_replied(self):
        self.manager.load_settings = MagicMock(side_effect=RuntimeError("database is down"))
        with self.assertLogs("machines.esphome.manager", "ERROR"):
            reply = await self.request({"type": "machine.changed", "machine": 1})
        self.assertEqual(reply["error"], "Internal error")


class ManagerLogTests(ManagerTestCase):
    async def test_subscription_before_the_machine_connects(self):
        await self.manager.dispatch({"type": "machine.logs.subscribe", "machine": 7, "channel": "c"})
        self.assertTrue(self.manager.has_log_listeners(7))

    async def test_unsubscribe_unknown_listener(self):
        await self.manager.dispatch({"type": "machine.logs.unsubscribe", "machine": 7, "channel": "c"})
        self.assertFalse(self.manager.has_log_listeners(7))

    async def test_expiry_keeps_streaming_while_one_listener_remains(self):
        await self.manager.sync()
        for channel in ("old", "new"):
            await self.manager.dispatch({"type": "machine.logs.subscribe", "machine": 1, "channel": channel})
        self.manager.log_listeners[1]["old"] = 0
        connection = self.manager.connections[1]
        connection.set_log_streaming.reset_mock()
        self.manager._expire_log_listeners()
        self.assertEqual(list(self.manager.log_listeners[1]), ["new"])
        connection.set_log_streaming.assert_not_called()

    async def test_listeners_of_a_removed_machine_are_dropped_without_error(self):
        await self.manager.dispatch({"type": "machine.logs.subscribe", "machine": 9, "channel": "c"})
        self.manager.log_listeners[9]["c"] = 0
        self.manager._expire_log_listeners()
        self.assertNotIn(9, self.manager.log_listeners)

    async def test_full_listener_is_dropped_and_others_still_get_logs(self):
        await self.manager.sync()
        good = await self.layer.new_channel()
        for channel in ("stuck", good):
            await self.manager.dispatch({"type": "machine.logs.subscribe", "machine": 1, "channel": channel})
        original_send = self.layer.send

        async def send(channel, message):
            if channel == "stuck":
                raise ChannelFull()
            await original_send(channel, message)

        self.layer.send = send
        await self.manager.forward_log(1, 2, "line")
        self.assertEqual((await self.layer.receive(good))["message"], "line")
        self.assertEqual(list(self.manager.log_listeners[1]), [good])

    async def test_logs_without_listeners_go_nowhere(self):
        other = await self.layer.new_channel()
        self.manager.log_listeners[2] = {other: 0}
        with patch.object(self.layer, "send", AsyncMock()) as send:
            await self.manager.forward_log(1, 2, "line")
        send.assert_not_awaited()


class ManagerStatusTests(ManagerTestCase):
    async def test_removed_machine_is_published_as_disconnected(self):
        await self.manager.sync()
        listener = await self.layer.new_channel()
        await self.layer.group_add(protocol.machine_group(2), listener)
        del self.settings[2]
        await self.manager.sync()
        message = await self.layer.receive(listener)
        self.assertEqual(message["status"], bridge.DISCONNECTED_STATUS)

    async def test_failing_publish_does_not_stop_a_sync(self):
        await self.manager.sync()
        self.layer.group_send = AsyncMock(side_effect=ConnectionError("redis gone"))
        self.settings = {3: make_settings(3)}
        with self.assertLogs("machines.esphome.manager", "ERROR"):
            await self.manager.sync()
        # Both removals and the new connection went through.
        self.assertEqual(set(self.manager.connections), {3})

    async def test_same_settings_change_nothing(self):
        await self.manager.sync()
        connections = dict(self.manager.connections)
        await self.manager.sync()
        await self.settle()
        self.assertEqual(self.manager.connections, connections)
        for connection in connections.values():
            connection.push_config.assert_not_awaited()
            connection.stop.assert_not_awaited()


@override_settings(ENABLE_CLIENT_API=True)
class BridgeEdgeCaseTests(TestCase):
    def setUp(self):
        self.layer = InMemoryChannelLayer()
        patcher = patch("machines.esphome.bridge.get_channel_layer", return_value=self.layer)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def manager_messages(self):
        channel = await self.layer.new_channel()
        await self.layer.group_add(protocol.MANAGER_GROUP, channel)
        return channel

    async def test_no_channel_layer(self):
        with patch("machines.esphome.bridge.get_channel_layer", return_value=None):
            with self.assertRaisesMessage(bridge.ManagerUnavailable, "No channel layer"):
                await bridge.aget_version()
            # Notifications are best effort.
            with self.assertLogs("machines.esphome.bridge", "ERROR"):
                await bridge.anotify_machine_changed(1)

    async def test_reply_without_result_is_a_failure(self):
        async def reply_nothing():
            channel = await self.manager_messages()
            message = await self.layer.receive(channel)
            await self.layer.send(message["reply_channel"], {"type": "machine.reply"})

        responder = asyncio.create_task(reply_nothing())
        await asyncio.sleep(0)
        with self.assertRaisesMessage(bridge.CommandFailed, "Unknown error"):
            await bridge.arequest("machine.status", machine=1)
        await responder

    async def test_notifications_reach_the_manager(self):
        channel = await self.manager_messages()
        await bridge.anotify_machine_changed(4)
        await bridge.asubscribe_logs(4, "browser")
        await bridge.aunsubscribe_logs(4, "browser")
        messages = [await self.layer.receive(channel) for _ in range(3)]
        self.assertEqual(
            messages,
            [
                {"type": "machine.changed", "machine": 4},
                {"type": "machine.logs.subscribe", "machine": 4, "channel": "browser"},
                {"type": "machine.logs.unsubscribe", "machine": 4, "channel": "browser"},
            ],
        )

    async def test_failing_notification_is_only_logged(self):
        self.layer.group_send = AsyncMock(side_effect=ConnectionError("redis gone"))
        with self.assertLogs("machines.esphome.bridge", "ERROR"):
            await bridge.anotify_machine_changed(1)

    @override_settings(ENABLE_CLIENT_API=False)
    async def test_disabled_client_api_sends_nothing(self):
        self.layer.group_send = AsyncMock()
        await bridge.anotify_machine_changed(1)
        self.layer.group_send.assert_not_awaited()


@override_settings(ENABLE_CLIENT_API=True)
class BridgeSyncWrapperTests(TestCase):
    def test_send_command(self):
        with patch("machines.esphome.bridge.arequest", AsyncMock(return_value={"ok": True})) as request:
            bridge.send_command(1, "enable", "2")
        request.assert_awaited_once_with("machine.command", machine=1, command="enable", compartment="2")

    def test_get_status(self):
        with patch(
            "machines.esphome.bridge.arequest", AsyncMock(return_value={"status": {"state": "standby"}})
        ):
            self.assertEqual(bridge.get_status(1), {"state": "standby"})

    def test_notify_machine_changed(self):
        with patch("machines.esphome.bridge.anotify", AsyncMock()) as notify:
            bridge.notify_machine_changed(5)
        notify.assert_awaited_once_with("machine.changed", machine=5)

    @override_settings(ENABLE_CLIENT_API=False)
    def test_notify_machine_changed_disabled(self):
        with patch("machines.esphome.bridge.anotify", AsyncMock()) as notify:
            bridge.notify_machine_changed(5)
        notify.assert_not_awaited()
