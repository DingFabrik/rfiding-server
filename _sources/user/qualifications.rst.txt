Qualifications
==============

A qualification allows one person to use one machine. :doc:`access-rules`
explains how the server uses it.

Qualify people
--------------

You can qualify several people on one machine, or one person on several
machines.

#. Open the machine and click **Qualify People**. To start from a person
   instead, open the person and click **Add Qualifications**.
#. Choose the people or the machines.
#. Choose the **Permission Level**.
#. Choose the instructor in **Instructed By**.
#. Click **Save**.

The server skips people who are already qualified on the machine.

Instructors
-----------

A qualification with **Is Instructor** set marks the person as an instructor
for the machine. The machine page and the public machine page list the
instructors, so members know who can instruct them.

Only users with the permission **Can manage instructors** can set
**Is Instructor** and **Is Maintainer**.

Maintainers
-----------

A qualification with **Is Maintainer** set lets the person use the machine
while it is in maintenance. Use it for the people who repair the machine.

Block a person on one machine
-----------------------------

Set the qualification's **Permission Level** to **Never**. The person loses
access to that machine, and the record that they were instructed stays.

Expiry
------

A machine can make its qualifications expire. Set one or both fields in the
**Access** section of the machine:

Qualification Expiry (Unused)
   Days after the qualification was created, for a person who never used the
   machine.

Qualification Expiry (After Use)
   Days after the person last used the machine. Each successful access check
   starts the count again.

Leave a field empty to turn that expiry off. The qualification shows
**Expires At**, the date on which it expires if the person doesn't use the
machine.

An administrator must schedule ``people.tasks.expire_qualifications``. The
server denies access after **Expires At** even before that task runs.

Expiry warnings
^^^^^^^^^^^^^^^

``people.tasks.notify_expiring_qualifications`` sends an email or Slack
message to each person whose qualification expires within the next 7 days.
The message goes out once. Clear **Notified At** to send it again.

Renew an expired qualification
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

An expired qualification grants no access. After the person was
instructed again, delete the expired qualification and qualify the person
again.
