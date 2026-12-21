Installation
============

This guide installs RFIDing on one Linux server and gets it ready for the
first machine. :doc:`architecture` explains what each service does.

Requirements
------------

- A Linux server. :doc:`/planning/server` describes its size and upkeep.
- Python 3.13 or newer, installed for the whole system. The services can't use
  a Python in a home directory.
- `Poetry <https://python-poetry.org/>`_, installed for the whole system:
  ``sudo pipx install --global poetry``.
- Node.js and npm, to build the stylesheet and the JavaScript.
- Redis.
- A database. SQLite works for a test. Use PostgreSQL or MySQL in production,
  and create a database and a user for RFIDing.
- A reverse proxy that terminates TLS and serves the static files, such as
  nginx or Caddy.
- A TLS certificate for the host name of the website.

The examples on this page install to ``/opt/rfiding-server`` and run as the
user ``rfiding``. Each section says which account runs its commands.

Prepare the server
------------------

Run these commands from your administrator account.

#. Create the user ``rfiding``:

   .. code-block:: bash

       sudo useradd --system --create-home --home-dir /var/lib/rfiding \
           --shell /bin/bash rfiding

#. Create the directories for the code and for the static files:

   .. code-block:: bash

       sudo install -d -o rfiding -g rfiding /opt/rfiding-server
       sudo install -d -o rfiding -g rfiding /var/www/rfiding/static

#. Create ``/etc/rfiding.env``, readable only by ``root`` and ``rfiding``, and
   write two random secrets to it:

   .. code-block:: bash

       sudo install -m 640 -o root -g rfiding /dev/null /etc/rfiding.env
       python3 -c 'import secrets
       for name in ("DJANGO_SECRET_KEY", "SPACE_STATE_SECRET"):
           print(f"{name}={secrets.token_urlsafe(50)}")' | sudo tee /etc/rfiding.env > /dev/null

   The production settings refuse to start without these secrets.
   ``DJANGO_SECRET_KEY`` signs the logins. ``SPACE_STATE_SECRET`` is the
   secret that a door switch or a bot sends to open or close the space.

Install the code
----------------

Run the commands in this section and in the next two sections as ``rfiding``.
Open a shell for that user:

.. code-block:: bash

    sudo -iu rfiding

#. Clone the repository:

   .. code-block:: bash

       git clone https://github.com/DingFabrik/rfiding-server.git /opt/rfiding-server
       cd /opt/rfiding-server

#. Check out the release that this documentation describes, |release|.
   ``git tag`` lists the releases:

   .. code-block:: bash

       git checkout <release tag>

   Without this step you run ``dev``, the development branch. If |release| has
   no tag yet, stay on ``dev``.

#. Install the dependencies into ``/opt/rfiding-server/.venv``:

   .. code-block:: bash

       poetry config virtualenvs.in-project true --local
       poetry install --only main

   By default, Poetry creates the environment in the home directory, where the
   services can't read it. ``--only main`` skips the development tools: tests,
   docs, and the debug toolbar.

#. If you use PostgreSQL or MySQL, install its driver into the same
   environment:

   .. code-block:: bash

       poetry run pip install "psycopg[binary]"

   For MySQL, install ``mysqlclient`` instead.

#. Build the frontend:

   .. code-block:: bash

       npm ci
       npm run build

#. Activate the environment. Run all ``manage.py`` commands from the
   ``server`` directory, inside this environment:

   .. code-block:: bash

       source .venv/bin/activate
       cd server

Configure
---------

#. Copy the example settings:

   .. code-block:: bash

       cp rfiding/settings.prod.py rfiding/settings.py

#. Set these values in ``rfiding/settings.py``. :doc:`configuration` lists
   every setting.

   - ``ALLOWED_HOSTS`` and ``CSRF_TRUSTED_ORIGINS``: the host name of the
     website, such as ``["rfiding.example.com"]`` and
     ``["https://rfiding.example.com"]``.
   - ``TIME_ZONE``: the time zone of the space.
   - ``DATABASES``: your database.
   - ``STATIC_ROOT``: the directory that your reverse proxy serves at
     ``/public/``. This guide uses ``/var/www/rfiding/static/``.
   - ``CACHES``, ``CHANNEL_LAYERS``, and ``CELERY_BROKER_URL``: your Redis
     server, if it doesn't run on ``localhost:6379``.
   - ``MAILERS``: your SMTP server.
   - ``DEFAULT_FROM_EMAIL``: the sender of all emails, such as
     ``"rfiding@example.com"``. The file doesn't contain this setting, so add
     it. Without it, emails come from ``webmaster@localhost``, and many mail
     servers reject them.
   - ``SPACE_NAME``: the name of your space.
   - ``SPACE_CONTACT``: a phone number or an address that the public page
     ``/space/status`` shows.
   - ``HEALTH_CHECK_URL``: the address of the website.

#. If your machines use the ESPHome native API, set
   ``ENABLE_CLIENT_API = True``. The machines from :doc:`/client/machine-setup`
   use it.

Create the database
-------------------

#. Load the secrets into your shell:

   .. code-block:: bash

       set -a; . /etc/rfiding.env; set +a

#. Create the tables:

   .. code-block:: bash

       ./manage.py migrate

#. Create the first user. Users log in with their email address:

   .. code-block:: bash

       ./manage.py createsuperuser

#. Copy the static files to ``STATIC_ROOT``:

   .. code-block:: bash

       ./manage.py collectstatic

#. Check the configuration:

   .. code-block:: bash

       ./manage.py check --deploy --database default

   Besides Django's own security checks, the command warns about settings that
   make features fail without an error. Examples are a per-process cache, email or
   Slack notifications without credentials, and qualification expiry without
   its periodic tasks.

Run the services
----------------

A complete installation runs these services:

.. list-table::
   :header-rows: 1
   :widths: 25 45 30

   * - Service
     - Command
     - Needed
   * - Web server
     - ``daphne -b 127.0.0.1 -p 8000 rfiding.asgi:application``
     - Always
   * - Celery worker
     - ``celery -A rfiding worker``
     - Always
   * - Celery beat
     - ``celery -A rfiding beat -S django``
     - If you schedule periodic tasks
   * - Machine manager
     - ``./manage.py machine_manager``
     - If ``ENABLE_CLIENT_API`` is set

``deployments/`` has a systemd unit for each service. The units expect the
paths and the user name of this guide.

Run these commands from your administrator account. ``exit`` leaves the shell
of ``rfiding``.

#. Install the units:

   .. code-block:: bash

       sudo cp /opt/rfiding-server/deployments/rfiding-*.service /etc/systemd/system/
       sudo systemctl daemon-reload

#. Start the services, and enable them at boot. Leave out the services that
   you don't need:

   .. code-block:: bash

       sudo systemctl enable --now rfiding-web rfiding-worker rfiding-beat rfiding-machine-manager

#. Check that they run:

   .. code-block:: bash

       systemctl status 'rfiding-*'

   Each service shows ``active (running)``. If one doesn't, read its log with
   ``journalctl -u``, for example ``sudo journalctl -u rfiding-web``.

Reverse proxy
-------------

The reverse proxy terminates TLS, serves the static files, and passes
everything else to the web server. It must pass WebSocket upgrades for the
paths under ``/ws/``. This example is for nginx:

.. code-block:: nginx

    map $http_upgrade $connection_upgrade {
        default upgrade;
        ''      close;
    }

    server {
        listen 80;
        server_name rfiding.example.com;
        return 301 https://$host$request_uri;
    }

    server {
        listen 443 ssl;
        server_name rfiding.example.com;

        # Your certificate. These are the paths that Certbot uses.
        ssl_certificate /etc/letsencrypt/live/rfiding.example.com/fullchain.pem;
        ssl_certificate_key /etc/letsencrypt/live/rfiding.example.com/privkey.pem;

        location /public/ {
            # The directory in STATIC_ROOT
            alias /var/www/rfiding/static/;
        }

        location / {
            proxy_pass http://127.0.0.1:8000;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection $connection_upgrade;
            proxy_set_header Host $host;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
        }
    }

Test the configuration with ``sudo nginx -t``, and load it with
``sudo systemctl reload nginx``.

The proxy must set ``X-Forwarded-Proto``, and must not pass that header from
clients. Without the header, ``SECURE_SSL_REDIRECT`` redirects in a loop.

``SECURE_SSL_REDIRECT`` also redirects the machines. Give the machines the
``https://`` address of the server.

Run without TLS
^^^^^^^^^^^^^^^

.. warning::

   Without TLS, passwords and tokens cross the network unencrypted. Do this
   only for a trial on a network that you trust.

You still need the proxy, because the web server doesn't serve the static
files. Let the proxy listen on port 80 without the certificate and the
redirect, and set these values in ``rfiding/settings.py``:

.. code-block:: python

    CSRF_TRUSTED_ORIGINS = ["http://rfiding.example.com"]
    SECURE_SSL_REDIRECT = False
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SECURE_HSTS_SECONDS = 0

With only ``SECURE_PROXY_SSL_HEADER`` removed, the website still redirects to
HTTPS.

Check the services
------------------

As ``rfiding``, check that all services run the installed code. A new shell
needs the environment and the secrets again:

.. code-block:: bash

    sudo -iu rfiding
    cd /opt/rfiding-server/server
    source ../.venv/bin/activate
    set -a; . /etc/rfiding.env; set +a
    ./manage.py check --deploy --tag services --fail-level WARNING

The check fails for every service that is not running or still runs an older
version. :doc:`monitoring` describes how to run it regularly.

Schedule periodic tasks
-----------------------

Log in to ``/admin/`` and open **Periodic tasks**. Add a daily task for each
feature that you use:

- ``people.tasks.expire_qualifications``, if any machine sets a qualification
  expiry.
- ``people.tasks.notify_expiring_qualifications``, to warn people before their
  qualification expires.
- ``access_log.tasks.anonymize_old_access_log``, if
  ``ACCESS_LOG_ANONYMIZE_DAYS`` is set.
- ``access_log.tasks.delete_old_access_log``, if ``ACCESS_LOG_DELETE_DAYS`` is
  set.

First steps
-----------

Log in to the website and create the records that every machine needs:

#. Create the **Locations** of your space.
#. Create the **Holidays** on which the space is closed.
#. Create a **Token Types** entry for each kind of token that you hand
   out, such as cards and key fobs.
#. Create **Groups** for your users. :doc:`/user/permissions` suggests some.
#. Create the **People**, including yourself. You can give them tokens once
   the first reader works. :doc:`/user/people` shows how.
#. Connect your door switch or bot to the :doc:`/client/api/space`.

Then add your first machine with :doc:`/client/machine-setup`.
