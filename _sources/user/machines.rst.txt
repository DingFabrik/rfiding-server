Machines
========

:doc:`/client/machine-setup` describes how to flash a new board and create its
machine record. This page covers the daily work with machines that exist.
:doc:`machine-settings` explains each field of the machine form.

Put a machine into maintenance
------------------------------

#. Open the machine and click **Edit**.
#. Set **State** to **Maintenance**.
#. Enter the reason in **Maintenance Message**.
#. Click **Save**.

From then on, only maintainers and system maintainers can unlock the machine.
Set **State** back to **Active** when the repair is done.

Restrict the opening times
--------------------------

#. Open the machine and click **Edit**.
#. In **Schedule**, click **Add time window**.
#. Choose the weekdays, the start time, and the end time.
#. Click **Save**.

Add more windows for other days. A machine without windows can be used at any
time.

Send commands
-------------

A machine on the ESPHome native API shows its live state on its page. Users
with the permission **Send Machine Commands** can send these commands from
**Device commands**:

- **Enable**: unlocks a primary machine without a token. A lock shows
  **Unlock** instead.
- **Disable**: locks a primary machine that is enabled.
- **Open compartment**: opens one door of a locker.
- **Restart Machine**: restarts the board.
- **Reload Config**: sends the current configuration to the board.

The access log records **Enable**, **Unlock**, and **Open compartment** as
**Remote** entries. See :doc:`access-log`.

Most commands are available only while the machine is in standby, so nobody
restarts a machine that someone is using.

The **Diagnostics** card shows the current power consumption and the readings
that the board reports about itself, such as its Wi-Fi signal. **Live** means
that the page receives new values as they change. The card is hidden while there
are no values.

Users with the permission **View Machine Logs** can open **Logs** to read the
board's live log.

Lockers
-------

A locker is one board with several compartments.

#. Create the locker with the **Type** **Locker**.
#. On the locker page, click **Add Compartment** once per door.

   The form fills in the next free **Compartment ID**. It must match the
   number of the door in the firmware.

#. Give each compartment a **Name**, such as "Drill bits".
#. Set the access rules of each compartment. Each compartment has its own
   qualifications.

The locker page lists the compartments, whether each door is closed, and when
each one was last opened.

Link a secondary machine
------------------------

A link switches a secondary machine, such as dust extraction, together with a
primary machine.

#. Open the secondary machine and click **Link Machine**.
#. Choose the primary machine.
#. Choose when the secondary machine switches on:

   - **While the primary machine is unlocked**: from the access check until
     the primary machine locks again.
   - **While the primary machine is active**: only while the primary machine
     draws more than its minimum power.

#. Set **Off Delay** to the number of seconds that the secondary machine
   keeps running afterwards.
#. Click **Save**.

Several primary machines can share one secondary machine. It runs while any of
them needs it. Both machines need the ESPHome native API.

.. note::

   The machine manager remembers which secondary machines it switched on.
   After a restart of the machine manager, it no longer switches those off by
   itself.

Control keys
------------

A control key lets another system, such as a chat bot, send commands to one
machine through ``/api/v2/machine/control``. Create one in the Django admin
under **Control Keys**, and give it a **Purpose**. The key is a UUID. Delete it
to revoke the access. :doc:`/client/api/v2` describes the request.
