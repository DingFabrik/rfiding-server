.. image:: https://raw.githubusercontent.com/DingFabrik/rfiding-server/refs/heads/dev/assets/logo-dark.svg
    :width: 300
    :align: center
    :alt: RFIDing

RFIDing
=======

.. image:: https://img.shields.io/badge/license-MIT-blue.svg
    :alt: MIT License
    :target: https://opensource.org/license/mit/

.. image:: https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FDingFabrik%2Frfiding-server%2Frefs%2Fheads%2Fdev%2Fpyproject.toml&query=%24.tool.poetry.version&label=release&color=blue
    :alt: Release

RFIDing controls who may use the machines and doors of a makerspace,
hackerspace, or open workshop. Members hold a token, such as an RFID card or a key
fob, to a reader at the machine. The reader asks the server, and the machine
unlocks only for people who were instructed on it.

RFIDing was built for `Dingfabrik <https://dingfabrik.de>`_ in Cologne,
Germany, where it runs every day. Other spaces can set it up for their own
machines.

Features
--------

- **Qualifications per machine.** A person gets access only to the machines
  that an instructor qualified them for. Each qualification grants access
  always, only while the space is open, or never.
- **Expiring qualifications.** A qualification can expire when the person
  doesn't use the machine for a set number of days. People get a warning by
  email or Slack first.
- **Time limits.** Machines can be restricted to opening hours and closed on
  holidays. The space state, open or closed, comes from a door switch or a
  bot.
- **Maintenance mode.** Only maintainers can use a machine while someone
  repairs it.
- **Doors, lockers, and linked machines.** Besides machines, RFIDing controls
  door locks and lockers with several compartments. Dust extraction switches
  on and off with the saws that are linked to it.
- **Live machine state.** Machines that use the ESPHome native API show their
  state, power use, and log on the website. Users unlock, lock, and restart
  them from there.
- **Access log.** The server records every unlock and every denied attempt,
  with the reason. Old entries can be anonymized or deleted on a schedule.
- **Audit log.** Every change on the website is recorded with the user who
  made it.
- **Self-service.** Members sign in with an emailed code to see their own
  qualifications and when they expire.
- **Permissions.** Groups decide which users may manage people, qualify
  members, or send commands to machines.
- **REST API.** Other systems, such as a member database, connect through an
  OAuth 2 API with an OpenAPI schema.
- **English and German.**

How it works
------------

The server is a Django application. It stores people, tokens, machines, and
qualifications, and it decides every access check. Next to the web server, it
runs a Celery worker for the access log, Celery beat for scheduled tasks, and
a machine manager that keeps the ESPHome connections open. Redis connects the
processes.

The machines are ESP32 or ESP8266 boards with an RFID reader, a relay or a
lock, and often a power meter and a display. They run the ESPHome-based
``rfiding-client`` firmware. A machine keeps no list of tokens, so a change on
the website applies at the next token that a reader reads.

A machine reaches the server in two ways. It sends HTTP requests to the
server, and the server keeps an encrypted ESPHome native API connection open
to it. When one way fails, the machine uses the other.

Documentation
-------------

The documentation is at https://dingfabrik.github.io/rfiding-server/.

- `What to buy or build <https://dingfabrik.github.io/rfiding-server/planning/hardware.html>`_
  lists the parts for each machine.
- `Supported tokens <https://dingfabrik.github.io/rfiding-server/planning/tokens.html>`_
  says which cards and key fobs work.
- `Server size and upkeep <https://dingfabrik.github.io/rfiding-server/planning/server.html>`_
  describes the server and the work it needs.
- `Concepts <https://dingfabrik.github.io/rfiding-server/user/concepts.html>`_
  explains people, tokens, machines, and qualifications.
- `Installation <https://dingfabrik.github.io/rfiding-server/admin/installation.html>`_
  sets up a production server.
- `Machine setup <https://dingfabrik.github.io/rfiding-server/client/machine-setup.html>`_
  flashes a board and adds it to the server.
- `API <https://dingfabrik.github.io/rfiding-server/client/api.html>`_
  describes the HTTP API, the ESPHome native API, and the REST API.

Development
-----------

You need Python 3.13 or newer, `Poetry <https://python-poetry.org/>`_,
Node.js, and Redis.

#. Install the dependencies, and build the frontend:

   .. code-block:: bash

       git clone https://github.com/DingFabrik/rfiding-server.git
       cd rfiding-server
       poetry install
       npm ci
       npm run build

#. Copy the development settings, and create the database:

   .. code-block:: bash

       cp server/rfiding/settings.dev.py server/rfiding/settings.py
       poetry run ./server/manage.py migrate
       poetry run ./server/manage.py createsuperuser

   The development settings run Celery tasks in the web process, print emails
   to the console, and use SQLite.

#. Start the server:

   .. code-block:: bash

       poetry run ./server/manage.py runserver

   Open http://localhost:8000 and log in with the email address from
   ``createsuperuser``.

To fill the database with sample data, run
``./server/manage.py generate_demo_statistics``. Run ``npm run watch`` in a
second terminal to rebuild the frontend when you change it.

Tests and docs
^^^^^^^^^^^^^^

.. code-block:: bash

    poetry run ./server/manage.py test server
    pipx run ruff check
    cd docs && poetry run make html

The tests use an in-memory channels layer and don't need Redis.

Versions
^^^^^^^^

Versions are ``year.month.patch``, for example ``2026.12.0``.
``pyproject.toml`` holds the version. The website, the documentation, and the
release badge above all read it from there. Each version has a file in
``changelog/``, which ``changelog/README.md`` describes.

License
-------

RFIDing is released under the `MIT License <https://github.com/DingFabrik/rfiding-server/blob/dev/LICENSE>`_.
