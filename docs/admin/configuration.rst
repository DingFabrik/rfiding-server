Configuration
=============

RFIDing reads its settings from ``server/rfiding/settings.py``. Start from a
copy of ``settings.prod.py``. It imports ``base_settings.py`` and overrides
the values that production needs. Restart all services after you change a
setting.

Each entry below gives the default from ``base_settings.py`` or from the code.
Where ``settings.prod.py`` sets another value, the entry says so.

Django
------

These are standard `Django settings
<https://docs.djangoproject.com/en/stable/ref/settings/>`_. The list only
covers what RFIDing needs from them.

``SECRET_KEY``
^^^^^^^^^^^^^^

Signs sessions and tokens. ``settings.prod.py`` reads it from the
``DJANGO_SECRET_KEY`` environment variable and refuses to start without it.
A new key logs out all users.

``ALLOWED_HOSTS``, ``CSRF_TRUSTED_ORIGINS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``[]``

The host names of the website, and the origins that may submit forms. Example:

.. code-block:: python

    ALLOWED_HOSTS = ["rfiding.example.com"]
    CSRF_TRUSTED_ORIGINS = ["https://rfiding.example.com"]

``TIME_ZONE``
^^^^^^^^^^^^^

Default: ``"UTC"``. ``settings.prod.py``: ``"Europe/Berlin"``.

The time zone of the space. Schedules, holidays, and qualification dates use
it, so it must match where the machines are.

``DATABASES``
^^^^^^^^^^^^^

Default: SQLite in ``server/db.sqlite3``.

Use PostgreSQL or MySQL in production.

``STATIC_ROOT``
^^^^^^^^^^^^^^^

``settings.prod.py``: ``"/var/www/example.com/static/"``

The directory that ``collectstatic`` fills. The reverse proxy serves it at
``/public/``, the value of ``STATIC_URL``.

``MAILERS``
^^^^^^^^^^^

The mail server for login codes, expiry warnings, and the email space
reporter. Set ``host``, ``port``, ``username``, ``password``, and ``use_tls``
in ``OPTIONS``. Keep the ``timeout``: the server sends mail inside requests,
and a hanging mail server would block them.

``DEFAULT_FROM_EMAIL``
^^^^^^^^^^^^^^^^^^^^^^

Default: ``"webmaster@localhost"``

The sender of login codes, expiry warnings, and the email space reporter. Set
it to an address that your mail server may send from.
``manage.py check --deploy`` warns about the default.

``LOGGING``
^^^^^^^^^^^

With ``DEBUG`` off, the default emails each error and each unknown token to
``ADMINS``. Slow queries always go to stderr. The Celery worker and the
machine manager log to stderr, so their messages end up in the journal of
their systemd units.

Services
--------

``CACHES``
^^^^^^^^^^

Default: a per-process memory cache. ``settings.prod.py``: Redis database
``1``.

The processes must share the cache, or a new holiday applies in one process
and not in another. ``manage.py check --deploy`` warns about a per-process
cache.

``CHANNEL_LAYERS``
^^^^^^^^^^^^^^^^^^

Default: none. ``settings.prod.py``: Redis database ``2``.

Carries messages between the web server and the machine manager, and feeds
the live pages. Every process must point at the same Redis.

``CELERY_BROKER_URL``
^^^^^^^^^^^^^^^^^^^^^

Default: ``"redis://localhost:6379/0"``

The queue for access log entries and periodic tasks.

``HEALTH_CHECK_URL``
^^^^^^^^^^^^^^^^^^^^

Default: ``""``

The address of the website, such as ``"https://rfiding.example.com"``.
``manage.py check --tag services`` asks the web server at this address which
version it runs.

``RFIDING_BUILD_ID``
^^^^^^^^^^^^^^^^^^^^

An environment variable, not a setting. Each process computes its version
from the source code and the dependencies. If you deploy without the source
tree, set the same value, such as the git commit, for all services and for the
check.

Security
--------

``SECURE_PROXY_SSL_HEADER``, ``SECURE_SSL_REDIRECT``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``settings.prod.py``: trust ``X-Forwarded-Proto``, and redirect HTTP to HTTPS.

The redirect loops if the proxy doesn't set ``X-Forwarded-Proto``. To run
without TLS, turn off ``SECURE_SSL_REDIRECT`` and the secure cookies.
:doc:`installation` lists the values.

``SECURE_HSTS_SECONDS``
^^^^^^^^^^^^^^^^^^^^^^^

``settings.prod.py``: ``3600``

Raise it to a year (``31536000``) once HTTPS works for all users and all
machines.

``REST_FRAMEWORK["NUM_PROXIES"]``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``0``. ``settings.prod.py``: ``1``.

The number of reverse proxies in front of the web server. Rate limits and the
login lockout use the client address that the last proxy added to
``X-Forwarded-For``. A wrong value lets clients fake their address.

``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default:

.. code-block:: python

    {
        "user": "1000/hour",
        "machine_register": "30/hour",
        "space_state_secret": "10/hour",
    }

``user`` limits REST API clients. ``machine_register`` limits registration
requests per address. ``space_state_secret`` limits wrong space secrets per
address. Access checks are never limited.

``AXES_FAILURE_LIMIT``, ``AXES_COOLOFF_TIME``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``5`` failed logins, ``1`` hour.

After that many failed logins for one email address from one IP address, the
website blocks the pair for that many hours.

Space
-----

``SPACE_NAME``
^^^^^^^^^^^^^^

Default: ``"Makerspace"``

The name of the space. The website, emails, and space reporters show it.

``SPACE_CONTACT``
^^^^^^^^^^^^^^^^^

Default: ``"01234 / 123456"``, a placeholder. ``settings.prod.py``: ``""``

A phone number or an address of the space. The public page ``/space/status``
shows it. An empty value hides it.

``SPACE_STATE_SECRET``
^^^^^^^^^^^^^^^^^^^^^^

The secret that clients send to open or close the space.
``settings.prod.py`` reads it from the ``SPACE_STATE_SECRET`` environment
variable and refuses to start without it.

``SPACE_REPORTERS``
^^^^^^^^^^^^^^^^^^^

Default: ``[]``

Where the server announces a change of the space state. Each entry names a
reporter class in ``TYPE`` and its options in ``SETTINGS``:

.. code-block:: python

    SPACE_REPORTERS = [
        {
            "TYPE": "space.reporters.SlackReporter",
            "SETTINGS": {
                "SLACK_TOKEN": "xoxb-...",
                "SLACK_CHANNEL": "#space",
                "SLACK_BOT_NAME": "Door",
            },
        },
        {
            "TYPE": "space.reporters.EmailReporter",
            "SETTINGS": {"RECIPIENTS": ["board@example.com"]},
        },
        {
            "TYPE": "space.reporters.HttpReporter",
            "SETTINGS": {"URL": "https://example.com/state", "PARAMS": {"key": "..."}},
        },
    ]

``HttpReporter`` sends a GET request to ``URL`` with ``state=1`` or
``state=0``. To call two different addresses instead, set ``OPEN_URL`` and
``CLOSE_URL``. ``ConsoleReporter`` prints the state, for tests.

The reporters run inside the request that changes the state, with a timeout
of 5 seconds each. A failing reporter is logged and doesn't stop the change.

Machines
--------

``ENABLE_CLIENT_API``
^^^^^^^^^^^^^^^^^^^^^

Default: ``False``

Turns on the ESPHome native API. Run ``manage.py machine_manager`` when you
set it. ``manage.py check`` warns when machines have an encryption key and
this setting is off.

``ESPHOME_VERIFY_SERVER``
^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``True``

The server proves to each machine on the native API that the connection comes
from the server. :doc:`/client/api/native` describes how. Set it to ``False``
for firmware that doesn't implement the ``rfiding_authenticate`` action. The
connection is still encrypted and authenticated with the encryption key.

``ENFORCE_API_KEYS``
^^^^^^^^^^^^^^^^^^^^

Default: ``False``

With ``True``, the HTTP API rejects machines without an **API Key**. With
``False``, a machine without an API key needs no ``Api-Key`` header. A machine
with an API key always needs the header. Set it to ``True`` once every machine
has an API key. :doc:`/client/machine-setup` shows how to add one.

``ENABLE_API_V1``, ``ENABLE_API_V2``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``True``

Turn the HTTP API versions on or off. Turn off v1 when no machine uses it.

``ENABLE_PUBLIC_MACHINE_PAGES``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``True``

Shows each machine to visitors who are not logged in, with its location, its
opening times, and its instructors.

``TOKEN_ID_LEGACY_LENGTH``
^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``None``. ``settings.prod.py``: ``8``.

Old firmware sent only the first 8 characters of longer token UIDs. With this
setting, a short and a full UID match if the short one starts the full one. A
full UID then replaces the short serial, so tokens get their full UIDs over
time. Set it to ``None`` once all machines run new firmware. Until then, any
token whose UID starts like a short serial takes that record over.

Access log
----------

``ACCESS_LOG_DUPLICATE_SECONDS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``10``

Identical events within this many seconds get one entry.

``ACCESS_LOG_ENABLED_DURATION_MAX_SECONDS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``18000`` (5 hours)

A **Disabled** entry gets no duration if the machine was unlocked for longer.
A longer duration usually means that a lock event was lost.

``ACCESS_LOG_ANONYMIZE_DAYS``, ``ACCESS_LOG_DELETE_DAYS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``0`` (off)

The age in days after which ``access_log.tasks.anonymize_old_access_log``
removes the token and the user from entries, and ``access_log.tasks.delete_old_access_log``
deletes entries. The tasks fail if their setting is ``0``.

People and notifications
------------------------

``ENABLE_SELF_SERVICE``
^^^^^^^^^^^^^^^^^^^^^^^

Default: ``True``

Lets people sign in with an emailed code to see their qualifications.
:doc:`/user/self-service` describes the page and its settings.

People can also disable their own tokens there. Django then emails the
addresses in ``ADMINS``, for example ``["admin@example.com"]``, from the address
in ``SERVER_EMAIL``. ``ADMINS`` is empty by default, so set it to get these
emails. The same addresses get the error emails that :doc:`monitoring`
describes.

``PERSON_LOGIN_FIELDS``
^^^^^^^^^^^^^^^^^^^^^^^

Default: ``"email"``

What people enter to request the sign-in email: ``"email"``, ``"member_id"``,
or ``"both"``. With ``"both"``, the two must belong to the same person. The
email always goes to the address on file.

Member IDs are easy to guess. With ``"member_id"``, anyone can make the server
send sign-in emails to members.

``PERSON_DEFAULT_LANGUAGE``
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: the first entry of ``LANGUAGES`` (``"en"``)

The language of new people.

``PERSON_ENABLE_EMAIL``, ``PERSON_ENABLE_SLACK_EMAIL``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``True``

Show the **E-Mail address** and **Slack e-mail** fields of people, and send
notifications through those channels.

``PERSON_SLACK_TOKEN``
^^^^^^^^^^^^^^^^^^^^^^

Default: ``None``

The Slack bot token for messages to people. The bot needs the scopes to look
up users by email, open conversations, and post messages.

``PERSON_NOTIFICATION_TEMPLATES``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``{}``

The text of notifications. Without a template, people get "You have a new
notification". The templates use Django template syntax:

.. code-block:: python

    PERSON_NOTIFICATION_TEMPLATES = {
        "qualification_expiration": {
            "email": {
                "subject": "Your qualification for {{ machine_name }} expires",
                "body": "Hello {{ person_name }},\n\nuse {{ machine_name }} before {{ expires_at }}.",
            },
            "slack": {"text": "Your qualification for {{ machine_name }} expires on {{ expires_at }}."},
        },
    }

All templates can use ``person_name``, ``person_email``, and ``space_name``.
An entry named ``default`` applies to types without their own entry.

``QUALIFICATION_EXPIRY_WARNING_DAYS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``7``

How many days ahead ``people.tasks.notify_expiring_qualifications`` warns
people, and how many days ahead the website marks a qualification as
expiring soon.

``PERSON_DETAIL_KEY_VALID_HOURS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``24``

How long a personal page link stays valid. A user creates the link in the
Django admin with the action **Generate a new self-service detail page key**.

Profiling
---------

``SLOW_QUERY_THRESHOLD_MS``
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``500``

The Celery worker and the machine manager log every database query that
takes at least this many milliseconds. ``None`` turns it off.

``SILKY_INTERCEPT_PERCENT``
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Default: ``100``. ``settings.prod.py``: ``10``.

The share of requests that Silk records. :doc:`monitoring` describes Silk.
