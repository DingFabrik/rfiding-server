"""Switches secondary machines (p.e. dust extraction) on and off with their primary machines."""

import asyncio
import logging

from machines.models import MachineConnection

from . import protocol
from .connection import CommandError

logger = logging.getLogger(__name__)

ON_STATES = {"enabled", "active"}
# Seconds a disconnected primary keeps its secondaries on: rides out Wi-Fi drops, but a
# primary switched off at its main switch doesn't leave the dust collector running.
DISCONNECT_GRACE = 60

Mode = MachineConnection.Mode


class LinkController:
    """Keeps track of the secondary machines the server switched on.

    shortcut: this lives in the manager's memory, so after a restart secondary machines
    that were switched on automatically are no longer switched off automatically.
    """

    def __init__(self, manager):
        self.manager = manager
        # {secondary pk: pks of the primaries that currently want it on}
        self.holders = {}
        # (primary, secondary) of ACTIVE_UNTIL_LOCKED links whose primary became active.
        self.latched = set()
        # Secondaries the server switched on. Ones switched on by hand are left alone.
        self.auto_on = set()
        # Secondaries that should be on, but could not be switched on yet (p.e. offline).
        self.pending = set()
        self.off_timers = {}

    def _state(self, pk):
        connection = self.manager.connections.get(pk)
        if connection is None or not connection.connected:
            return None
        return connection.states.get(protocol.ENTITY_DEVICE_STATE)

    async def state_changed(self, connection):
        """Re-evaluates a machine after its state or its links changed, or it was removed."""
        pk = connection.pk
        current = self.manager.connections.get(pk)
        state = self._state(pk)
        if state is not None and state not in ON_STATES:
            # Switched off, by hand or by us: it is no longer ours to switch off.
            self.auto_on.discard(pk)
            self._cancel_timer(pk)
        if state is not None and pk in self.pending and self.holders.get(pk):
            # Back online: switch it on now.
            if state in ON_STATES:
                self.pending.discard(pk)
            else:
                await self._enable(pk)
        links = {
            secondary: (mode, off_delay)
            for secondary, mode, off_delay in (current.settings.links if current else ())
        }
        held = {secondary for secondary, primaries in self.holders.items() if pk in primaries}
        disconnected = current is not None and not current.connected
        if current is not None and state is None:
            # Not reported yet after connecting: keep them. Disconnected: release after a grace.
            wanted = set() if disconnected else held & links.keys()
        else:
            wanted = {
                secondary
                for secondary, (mode, _) in links.items()
                if self._wants_on(pk, secondary, mode, state)
            }
        self.latched = {(p, s) for p, s in self.latched if p != pk or s in links}
        for secondary in wanted - held:
            await self._hold(pk, secondary)
        for secondary in held - wanted:
            off_delay = links.get(secondary, (None, 0))[1]
            self._release(pk, secondary, max(off_delay, DISCONNECT_GRACE) if disconnected else off_delay)

    def _wants_on(self, primary, secondary, mode, state):
        if mode == Mode.ENABLED:
            return state in ON_STATES
        if mode == Mode.ACTIVE:
            return state == "active"
        key = (primary, secondary)
        if state == "active":
            self.latched.add(key)
        elif state not in ON_STATES:
            self.latched.discard(key)
        return key in self.latched

    async def _hold(self, primary, secondary):
        self.holders.setdefault(secondary, set()).add(primary)
        self._cancel_timer(secondary)
        if secondary in self.auto_on or self._state(secondary) in ON_STATES:
            return
        await self._enable(secondary)

    async def _enable(self, secondary):
        self.auto_on.add(secondary)
        if await self._send(secondary, protocol.ACTION_ENABLE):
            self.pending.discard(secondary)
        else:
            self.auto_on.discard(secondary)
            self.pending.add(secondary)

    def _release(self, primary, secondary, off_delay):
        primaries = self.holders.get(secondary, set())
        primaries.discard(primary)
        if primaries:
            return
        self.holders.pop(secondary, None)
        self.pending.discard(secondary)
        if secondary in self.auto_on:
            self._cancel_timer(secondary)
            self.off_timers[secondary] = self.manager._spawn(
                self._switch_off(secondary, off_delay)
            )

    async def _switch_off(self, secondary, off_delay):
        await asyncio.sleep(off_delay)
        self.off_timers.pop(secondary, None)
        if self.holders.get(secondary) or secondary not in self.auto_on:
            return
        self.auto_on.discard(secondary)
        await self._send(secondary, protocol.ACTION_DISABLE)

    def _cancel_timer(self, secondary):
        timer = self.off_timers.pop(secondary, None)
        if timer is not None:
            timer.cancel()

    async def _send(self, secondary, command):
        connection = self.manager.connections.get(secondary)
        if connection is None:
            logger.warning("Cannot %s secondary machine %s: not connected", command, secondary)
            return False
        try:
            await connection.run_command(command)
        except CommandError as e:
            logger.warning("Could not %s %s: %s", command, connection, e)
            return False
        logger.info("Ran %s on linked machine %s", command, connection)
        return True
