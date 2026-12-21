Architecture
============

An RFIDing installation has two halves. The server stores people, tokens, and
machines, and it decides every access check. The machines are ESP32 or ESP8266
boards with an RFID reader. They run ESPHome firmware and ask the server
before they unlock. No machine stores a list of tokens, so a change on the
website applies to the next token that a reader reads.

Server components
-----------------

The server is a Django project. It runs as several processes that share one
database and one Redis server:

Web server
   ``daphne rfiding.asgi:application`` serves the website, the HTTP API for
   machines, and the REST API. It also serves the WebSockets under ``/ws/``,
   which update the machine pages and the space state live.

Database
   Any database that Django supports. Use PostgreSQL or MySQL in production.

Redis
   Holds three things in separate databases: the Celery broker
   (``CELERY_BROKER_URL``), the cache (``CACHES``), and the channels layer
   (``CHANNEL_LAYERS``). The channels layer carries messages between the web
   server and the machine manager.

Celery worker
   ``celery -A rfiding worker`` writes access log entries and runs the tasks
   that Celery beat starts. An access check queues its log entry and answers
   at once, so a slow database write never delays a door. If the worker stops,
   access still works, but no access log entries are written.

Celery beat
   ``celery -A rfiding beat -S django`` starts the periodic tasks that you
   schedule in the Django admin, such as
   ``people.tasks.expire_qualifications``.

Machine manager
   ``./manage.py machine_manager`` keeps a connection open to every machine
   that uses the ESPHome native API. It runs only if ``ENABLE_CLIENT_API`` is
   set. Run exactly one machine manager. A second one would connect to every
   machine as well.

Machine connections
-------------------

A machine talks to the server in two ways. The firmware supports both and
uses whichever one works.

HTTP API
^^^^^^^^

The machine sends HTTP requests to ``/api/v2/machine/``. It needs only the
server address. The server identifies the machine by its MAC address.

``register``
   Sent at boot. If no machine has this MAC address, the server stores a
   **registration request** and answers ``{"registered": false}``. The
   firmware asks again every 60 seconds.

``config``
   Loads the machine's settings, such as the run timer and the minimum power.
   The machine also reports its IP address and firmware version. The server
   logs a boot.

``check``
   Checks a token.

``disable``
   Reports that the machine locked again.

With the HTTP API, only the machine starts a conversation. The server can't
show the machine's live state, and it can't send commands or switch linked
machines. :doc:`/client/api/v2` describes the requests.

ESPHome native API
^^^^^^^^^^^^^^^^^^

The `ESPHome native API <https://esphome.io/components/api/>`_ is the
encrypted protocol that Home Assistant uses to talk to ESPHome devices. Here
the machine manager takes the place of Home Assistant. It connects to port
6053 of the machine and authenticates with the machine's **Encryption Key**.
The connection stays open, and the manager reconnects when it drops.

Over this connection:

* The website shows the machine's state, its power consumption, and its live
  log.
* Users send commands from the website, such as **Enable** or
  **Restart Machine**.
* The server pushes a new configuration as soon as you save the machine.
* The server switches secondary machines on and off with their primary
  machines.
* The machine sends access checks, and the server answers them.

A machine uses the native API only if its record has both an **Encryption
Key** and an **IP-Address**. The firmware reports its IP address in the
``config`` request, so the field fills in after the first boot.

:doc:`/client/api/native` describes the protocol.

Fallback
^^^^^^^^

While the machine manager is connected, the firmware sends access checks over
the native API. When no client is connected, or after more than
``api_max_check_failures`` (default ``2``) failed checks, it uses the HTTP API.
The machine therefore keeps working while the machine manager restarts.

The reader shows which path it uses:

* ``api``: connected through the native API.
* ``http``: reached the server through the HTTP API.
* ``connecting``: trying to reach the server for the first time since boot.
* ``no_connection``: the last request to the server failed.
* ``offline``: not connected to Wi-Fi.

Network requirements
--------------------

- Every machine must reach the web server over HTTP or HTTPS.
- The machine manager must reach port 6053 of every machine.
- Give the machines fixed addresses in your DHCP server. The machine manager
  connects to the stored **IP-Address**. A new address reaches the server only
  with the next ``config`` request.

New machines
------------

The server never adds a machine by itself. A new board first appears as a
registration request. A user creates the machine record from that request,
and the board picks it up within a minute. :doc:`/client/machine-setup`
shows how to flash a board and create its machine record.
