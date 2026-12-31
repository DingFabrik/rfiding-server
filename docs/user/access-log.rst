Access log
==========

The access log records what the machines report. Open it from **Access Log**
in the menu, or from the page of a machine, a person, or a token.

Entry types
-----------

Booted
   The machine started and loaded its configuration.

Enabled
   A token unlocked a primary machine.

Opened
   A token opened a lock or a compartment.

Disabled
   The machine locked again. The entry shows how long it was unlocked. The
   server leaves the duration empty if it is longer than
   ``ACCESS_LOG_ENABLED_DURATION_MAX_SECONDS``.

Unsuccessful
   An access check failed. The entry shows the reason.

An **Enabled** or **Opened** entry is marked **Remote** if a user sent the
command from the machine's page or through ``/api/v2/machine/control``. The
entry shows the user instead of a token. It has no user if the request had only
a control key.

The **Logging** settings of each machine decide which types it writes.

The server writes one entry for several identical events within
``ACCESS_LOG_DUPLICATE_SECONDS`` (default ``10``) seconds. A person who holds
a token to the reader three times in a row gets one entry.

Denial reasons
--------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Reason
     - Meaning
   * - Unknown token
     - No token has this serial.
   * - Inactive token
     - The token is inactive or archived, or its person is inactive.
   * - Unknown compartment
     - The locker has no active compartment with this compartment ID.
   * - Machine is a lock group
     - The reader of a locker sent a check without a compartment.
   * - Machine is a secondary machine
     - Secondary machines switch only with their primary machines.
   * - Restricted on holidays
     - Today is a holiday, and the machine is not allowed on holidays.
   * - Outside of allowed times
     - The current time is outside the machine's schedule.
   * - Not qualified
     - The person has no qualification for the machine.
   * - Qualification blocked
     - The qualification is at the level **Never**.
   * - Qualification expired
     - The qualification has expired.
   * - Machine in maintenance
     - The machine is in maintenance, and the person is not a maintainer.
   * - Machine blocked
     - The machine needs no qualification, and its permission level is
       **Never**.
   * - Space is closed
     - The permission level is **If Open**, and the space is closed.
   * - Tag type differs from the known one
     - The chip has another type than the token's **Tag Type**. The token may
       be a copy.
   * - Internal error
     - The server failed while it checked access. The server log has the
       details.

:doc:`access-rules` describes the order of the checks.

Retention
---------

The access log keeps entries forever by default. To limit how long it keeps
personal data, set one of these settings and schedule the matching periodic
task:

- ``ACCESS_LOG_ANONYMIZE_DAYS`` with ``access_log.tasks.anonymize_old_access_log``
  removes the token and the user from entries that are older than that many days.
- ``ACCESS_LOG_DELETE_DAYS`` with ``access_log.tasks.delete_old_access_log``
  deletes entries that are older than that many days.

:doc:`/admin/installation` shows how to schedule periodic tasks.

Audit log
---------

The audit log is separate from the access log. It records every change that a
user makes to people, tokens, token types, machines, qualifications, and
users, with the user and the old and new values. Open it from **Audit Log**
in the menu. The audit log masks email addresses.
