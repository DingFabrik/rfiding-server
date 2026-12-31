Self-service
============

With ``ENABLE_SELF_SERVICE`` set, people can see their own qualifications
without a user account. Share the address
``/people/me/login`` with your members.

Sign in
-------

#. Open ``/people/me/login``.
#. Enter the email address that the space has on file. Depending on
   ``PERSON_LOGIN_FIELDS``, the page asks for the member ID instead, or for
   both. Inactive people can't sign in.
#. Click **Send code**.

   The server sends an email with a 6-digit code and a link.

#. Enter the code, or click the link in the email.

The code is valid for 15 minutes and works once. After 5 wrong codes, the
person must request a new one. The page allows a new code after 60 seconds.
A sign-in lasts 24 hours.

The page says that it sent a code even when no person matches. So
nobody can use the form to find out who is a member.

What the page shows
-------------------

**My qualifications** lists each machine that the person is qualified for, with:

- the permission level: **Always**, **If Open** (only while the space is open),
  or **Never**,
- the date of the last use,
- the date on which the qualification expires, or "Does not expire",
- a **Needs attention** mark for qualifications that expire within 30 days,
  or that have expired.

An expired qualification shows "Ask an instructor to renew."

**No qualification needed** lists the active machines that everyone can use,
with their permission level.

**My tokens** lists the person's tokens with their label, or the last 4
characters of the serial.

**Last accesses** lists when the person's tokens enabled a machine or opened a
lock, and when a machine refused them, with the reason and
the token.

Disable a lost token
--------------------

#. Click **Disable** next to the token.
#. Read the warning, and click **Disable token**.

Machines refuse the token at once. The person can't enable it again: a user
does that on the token's page. The server sends an email with a link to that
page to the addresses in ``ADMINS``. Without ``ADMINS``, it sends no email.

Settings
--------

.. list-table::
   :header-rows: 1
   :widths: 45 15 40

   * - Setting
     - Default
     - Meaning
   * - ``PERSON_LOGIN_FIELDS``
     - ``"email"``
     - What a person enters to get a code: ``"email"``, ``"member_id"`` or
       ``"both"``.
   * - ``PERSON_LOGIN_CODE_VALID_MINUTES``
     - ``15``
     - How long a code and its link are valid.
   * - ``PERSON_LOGIN_CODE_MAX_ATTEMPTS``
     - ``5``
     - Wrong codes before the code stops working.
   * - ``PERSON_LOGIN_CODE_RESEND_SECONDS``
     - ``60``
     - Wait before the page sends another code.
   * - ``PERSON_SESSION_VALID_HOURS``
     - ``24``
     - How long a person stays signed in.
   * - ``PERSON_PAGE_EXPIRY_WARNING_DAYS``
     - ``30``
     - Days before expiry at which the page marks a qualification.
   * - ``SELF_SERVICE_ACCESS_LOG_COUNT``
     - ``30``
     - How many of the last accesses the page lists. ``0`` hides the list.

The server sends the email through ``MAILERS``. Without a working mail
server, nobody can sign in.
