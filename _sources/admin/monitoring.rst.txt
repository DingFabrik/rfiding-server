Monitoring
==========

Both checks need the secrets from ``/etc/rfiding.env``. Prepare your shell as
:doc:`commands` describes.

Configuration check
-------------------

.. code-block:: bash

    ./manage.py check --deploy --database default

Besides Django's security checks, RFIDing checks for settings that make
features fail without an error:

- a cache or channels layer that the processes don't share,
- machines with an encryption key while ``ENABLE_CLIENT_API`` is off,
- email or Slack notifications without a mail server or a Slack token,
- notifications without templates,
- qualification expiry without its periodic tasks,
- a missing or weak ``SPACE_STATE_SECRET``.

Run it after every change to the settings.

Service check
-------------

.. code-block:: bash

    ./manage.py check --deploy --tag services --fail-level WARNING

The check asks each service which version of the code it runs:

- the web server, at ``HEALTH_CHECK_URL``,
- the Celery worker,
- the machine manager, if ``ENABLE_CLIENT_API`` is set.

It fails for every service that doesn't answer or runs an older version. Run
it every few minutes from your monitoring system, and alert when the exit
status is not ``0``. A cron job works too. It must load the secrets itself,
because cron doesn't read your shell. Cron then emails the output of a failed
check to ``MAILTO``. This example goes into ``/etc/cron.d/rfiding``, with the
command on one line:

.. code-block:: text

    MAILTO=admin@example.com
    */5 * * * * rfiding cd /opt/rfiding-server/server && set -a && . /etc/rfiding.env && set +a && ../.venv/bin/python manage.py check --deploy --tag services --fail-level WARNING > /dev/null

A service that still runs an older version
usually missed its restart after an upgrade.

Logs
----

Each service logs to stderr. With systemd, read the logs with ``journalctl``:

.. code-block:: bash

    journalctl -u rfiding-machine-manager -f

The machine manager logs every connect and disconnect, and every machine that
rejects the server verification. The Celery worker and the machine manager
also log database queries that take longer than ``SLOW_QUERY_THRESHOLD_MS``.

With ``DEBUG`` off, Django emails errors to ``ADMINS``. The same handler
emails each unknown token, so set ``ADMINS`` only for people who want those
mails.

Machine status
--------------

The page of each machine on the native API shows its live state. A machine
that stays at **Connecting…** is not reachable. The **Booted** entries in the
access log show when a machine restarted. Many boots in a short time point to
a power or Wi-Fi problem at that machine.

Profiling
---------

`Silk <https://github.com/jazzband/django-silk>`_ records requests with their
SQL queries, so you can investigate slow pages. It is not installed by
default.

#. Install the ``profiling`` dependency group:

   .. code-block:: bash

       poetry install --only main,profiling

#. Uncomment ``enable_silk(INSTALLED_APPS, MIDDLEWARE)`` in ``settings.py``.
#. Restart the web server.

Superusers can then view the recordings at ``/silk/``. Silk records only a
sample of requests, set by ``SILKY_INTERCEPT_PERCENT``. Recordings include
request bodies and SQL parameters, so turn Silk off when you are done.
