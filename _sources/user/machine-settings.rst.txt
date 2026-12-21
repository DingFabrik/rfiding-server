Machine settings
================

The machine form groups its settings in sections:

General
   **Name**, **Type**, **Location**, and **State**. For a compartment, also
   **Parent Machine** and **Compartment ID**.

Access
   **Needs Qualification**, **Permission Level**, and the qualification
   expiry. :doc:`access-rules` explains them.

Schedule
   **Allowed on Holidays** and the time windows in which the machine can be
   used.

Session
   **Run Timer**, and **Minimum Power** in watts. The machine counts as
   active while it draws more than the minimum power. When it stays inactive
   for the run timer, it locks.

Device
   The board: **Chip**, **Hostname**, **IP-Address**, **MAC Address**,
   **Encryption Key**, and **API Key**.

Logging
   Which events the machine writes to the access log.

Public machine pages
--------------------

With ``ENABLE_PUBLIC_MACHINE_PAGES`` set, visitors who are not logged in see a
page for each machine. It shows the location, the opening times, and the
instructors.
