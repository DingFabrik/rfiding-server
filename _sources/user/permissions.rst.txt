Permissions
===========

Users log in to the management website. What a user may see and change
depends on their permissions. Give permissions to **groups**, and add users to
the groups. A superuser has every permission.

Manage users and groups
-----------------------

- Open **Users** to add a user, reset a password, or add the user to groups.
- Open **Groups** to create a group and choose its permissions.

Model permissions
-----------------

Each kind of record has four permissions: view, add, change, and delete. For
example, ``people.view_person`` allows a user to see the list of people, and
``people.change_person`` allows a user to edit them.

Special permissions
-------------------

These permissions control actions beyond the four basic ones:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Permission
     - Allows
   * - ``people.qualify_person``
     - Qualify people on machines, and remove qualifications.
   * - ``people.change_instructor``
     - Set **Is Instructor** and **Is Maintainer** on qualifications.
   * - ``people.comment_person``
     - Comment on people.
   * - ``machines.view_machine_state``
     - See the live state of machines.
   * - ``machines.view_machine_logs``
     - Read the live log of a machine's board.
   * - ``machines.send_machine_commands``
     - Send commands, such as **Enable** or **Restart Machine**, to a
       machine.
   * - ``machines.comment_machine``
     - Comment on machines.

Example groups
--------------

These groups cover a typical space. Adjust them to your rules.

Board
   All permissions.

Front desk
   View, add, and change people and tokens. View machines and the access log.

Instructors
   View people and machines. ``people.qualify_person``.

Workshop leads
   The permissions of **Instructors**, plus ``people.change_instructor``,
   ``machines.change_machine``, ``machines.view_machine_state``, and
   ``machines.send_machine_commands``.

Login protection
----------------

After 5 failed logins for one email address from one IP address, the website
blocks further logins for that pair for 1 hour. A successful login resets the
count. The settings ``AXES_FAILURE_LIMIT`` and ``AXES_COOLOFF_TIME`` change
these values.

REST API access
---------------

The REST API uses the same permissions. A client acts as the user who
authorized it. :doc:`/client/api/rest` describes how to connect a client.
