Access rules
============

This page describes how the server decides an access check. Every reader asks
the server, and no reader keeps a list of tokens. A change on the website
therefore applies to the next token that any reader reads.

Permission levels
-----------------

A qualification has one of three permission levels:

If Open
   Access only while the space is open. This is the default.

Always
   Access at any time, for example for a key holder.

Never
   No access. Use it to block a person on one machine and keep the record of
   how they were instructed.

A machine without **Needs Qualification** grants access to every active person
with an active token. For such a machine, the machine's own **Permission
Level** applies instead, with the same three values.

Maintenance
-----------

A machine in the state **Maintenance** grants access only to these people:

- People whose qualification for the machine has **Is Maintainer** set.
- People with **Is System Maintainer** set. They need no qualification for the
  machine at all.

A machine in the state **Inactive** gets no answer at all. The server ignores
its requests.

Space state
-----------

The space state is either open or closed. A door switch, a bot, or a person
changes it through the :doc:`/client/api/space`. A qualification at the level
**If Open** grants access only while the space is open.

Holidays
--------

A holiday is a date. With **Repeats Annually** set, it applies on the same day
every year. A machine without **Allowed on Holidays** denies all access on a
holiday.

Schedules
---------

The schedule of a machine is a list of time windows. Each window has
weekdays, a start time, and an end time. A machine without time windows can be
used at any time. Outside its windows, it denies all access.

When the server grants access, it also sends the end of the current window.
The firmware locks the machine at that time.

Order of the checks
-------------------

The server checks these conditions in this order. The first one that fails
denies access:

#. The machine is not a locker and not a secondary machine.
#. Today is not a holiday, or the machine is allowed on holidays.
#. The current time is inside a window of the machine's schedule.
#. The serial belongs to a token that is active and not archived, and the
   token's person is active.
#. The chip type that the reader reports matches the token's **Tag Type**.
#. The person has a qualification for the machine. The qualification is not at
   the level **Never** and has not expired. During maintenance, it must also
   have **Is Maintainer** set. A system maintainer skips this check during
   maintenance.
#. The space is open, if the permission level is **If Open**.

A machine without **Needs Qualification** replaces checks 6 and 7 with these
checks:

#. The machine is not in maintenance, or the person is a system maintainer.
#. The machine's own permission level is not **Never**.
#. The space is open, if that permission level is **If Open**.

What the reader shows
---------------------

The reader shows "No Access!" for most denials, so nobody can use a reader to
find out which serials exist. The access log stores the exact reason.
:doc:`access-log` lists the reasons.

Copied tokens
-------------

**Tag Type** is the type of the token's chip, such as ``mifare_classic``. The
first access check that reports a type stores it. The server then denies a
token with the same UID and another chip type. A copy on another type of chip
therefore gets no access. The server can't detect a copy on the same type of
chip. Clear **Tag Type** when a person gets a real replacement of another
type. :doc:`/planning/tokens` lists the types.
