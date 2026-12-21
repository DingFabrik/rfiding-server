Troubleshooting
===============

Start with the two checks from :doc:`monitoring`. They find most problems in
the configuration and the services.

Access
------

A token gets "No Access!"
   Open the access log of the machine. The **Unsuccessful** entry names the
   reason. :doc:`/user/access-log` explains each reason.

A token gets "No Access!", and the access log has no entry
   The Celery worker writes the access log. Check that it runs. Also check
   the **Log Unsuccessful** setting of the machine.

A new token doesn't appear in the unknown tokens
   Check that the serial is not blacklisted. The server also ignores serials
   that are not hex or that are longer than 20 characters.

A token that worked yesterday is denied with "Tag type differs from the known one"
   The person has a new token with the same UID, or someone uses a copy. If
   the new token is genuine, clear **Tag Type** on the token.

Everybody is denied with "Space is closed"
   The space state is closed. Check the client that changes it.
   ``/api/v2/space/status`` shows the current state.

Machines
--------

A new board doesn't appear under **Pending Registration Requests**
   Check that the board reaches ``rfiding_server_url``. Read its log with
   ``esphome logs``. The server accepts 30 registration requests per hour from
   one address. Behind a proxy, a wrong ``NUM_PROXIES`` makes all boards share
   one address.

A machine page stays at **Connecting…**
   - Check that the machine manager runs, and that ``ENABLE_CLIENT_API`` is
     set.
   - Check that **IP-Address** is the board's current address, and that the
     server reaches port 6053 on it.
   - Check that **Encryption Key** matches the key in the firmware.

A machine page shows *Unverified*
   The firmware doesn't implement the server verification, or the machine has
   no **API Key**. Set ``ESPHOME_VERIFY_SERVER = False``, or flash firmware
   with the verification. :doc:`/client/api/native` describes it.

The HTTP API answers ``403`` to every request of a machine
   The **API Key** of the machine doesn't match ``rfiding_api_key`` in the
   firmware. Old firmware doesn't send a key at all, so flash the current one.
   With ``ENFORCE_API_KEYS`` set, the server also rejects every machine that
   has no **API Key**.

The HTTP API answers ``404`` for a machine that exists
   The machine is **Inactive**, or the firmware sends another MAC address than
   the one stored.

A secondary machine keeps running
   The machine manager restarted while the secondary machine was on. Switch it
   off by hand.

Website
-------

The pages have no styles
   The reverse proxy doesn't serve ``STATIC_ROOT`` at ``/public/``, or
   ``collectstatic`` didn't run. Without ``npm run build``, ``collectstatic``
   has no stylesheet to copy.

The browser redirects in a loop
   ``SECURE_SSL_REDIRECT`` is on, and the server doesn't know that the request
   came over HTTPS. Set ``X-Forwarded-Proto`` in the proxy.

The browser redirects to HTTPS, but the server has no TLS
   Turn off ``SECURE_SSL_REDIRECT`` and the secure cookies.
   :doc:`installation` lists the values.

A service doesn't start, and its log says that an environment variable must be set
   The unit doesn't load ``/etc/rfiding.env``, or the file has no
   ``DJANGO_SECRET_KEY`` or ``SPACE_STATE_SECRET``.

Forms fail with "CSRF verification failed"
   Add the address of the website, with ``https://``, to
   ``CSRF_TRUSTED_ORIGINS``.

Live pages don't update
   The proxy doesn't pass WebSocket upgrades for ``/ws/``, or
   ``CHANNEL_LAYERS`` is not set to Redis.

A user is locked out
   After 5 failed logins, the website blocks the email address from that IP
   address for 1 hour. Wait, or run ``./manage.py axes_reset``.

People don't get login codes or warnings
   Check ``MAILERS``, ``DEFAULT_FROM_EMAIL``, and the log of the web server. For warnings, also check
   that ``people.tasks.notify_expiring_qualifications`` is scheduled, and that
   the Celery worker and Celery beat run.

Get help
--------

Open an issue in the `rfiding-server repository
<https://github.com/DingFabrik/rfiding-server/issues>`_. Include the release,
the output of both checks, and the log lines around the problem. Remove
secrets, names, and email addresses first.
