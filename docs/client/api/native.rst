.. index::
    single: ESPHome
    single: Native API

ESPHome native API
==================

Machines that have an **Encryption Key** and an **IP-Address** use the
`ESPHome native API <https://esphome.io/components/api/>`_. The server keeps a
connection open to every such machine that is not **Inactive**. It reconnects
whenever the connection drops. The connection carries both directions:

* The website shows the machine's live state and log, and sends commands.
* The machine checks access, loads its configuration, and reports events.

The :doc:`v2` stays available as a fallback, for example while the server is
not connected yet.

Requirements
------------

The connections live in a separate process:

.. code-block:: shell

   ./manage.py machine_manager

The website and the manager talk through the channels layer. Point
``CHANNEL_LAYERS`` at Redis (``channels_redis``) in every process.
``InMemoryChannelLayer`` works only inside a single process. Set
``ENABLE_CLIENT_API = True`` to let the website use the manager.

When you save a machine, the website tells the manager at once. The manager
connects, disconnects, or reconnects when the address, the keys, or the state
change. When only the configuration changes, it pushes the new configuration
to the machine. The manager also reads all machines again every minute, which
catches any other change.

Server verification
-------------------

Anyone with the encryption key can connect to a machine, Home Assistant for
example. To know that a connection comes from the server, the machine checks
that the server knows its **API Key**:

#. A client connects with the ``client_info`` ``rfiding-server``. The machine
   publishes a random challenge in the text sensor ``rfiding challenge``, and
   turns ``rfiding server verified`` off.
#. The server calls the action ``rfiding_authenticate`` with
   ``signature = hex(HMAC-SHA256(api_key, "rfiding-server:" + challenge))``.
#. The machine computes the same value. If the values match, it turns
   ``rfiding server verified`` on. The server sees the change and shows the
   machine as verified on the website.

When the server disconnects, the machine starts over with a new challenge.
A machine without an API key can't verify the server. It still connects, but
the website shows it as *Unverified*.

If your firmware doesn't implement the verification, set
``ESPHOME_VERIFY_SERVER = False``. The server then doesn't answer challenges
and doesn't show machines as *Unverified*. The encryption key still
authenticates and encrypts the connection.

Test vector: the key ``secret`` and the challenge ``0123456789abcdef`` give
``edb17743faceece62694a2c3b77480e908df9041bb0c05594084dcaa6b0e73da``.

Machine actions
---------------

The server calls these ``api: actions:`` on the machine:

``rfiding_authenticate(signature: string)``
   See `Server verification`_. The action must answer with ``api.respond``
   (``supports_response: status``).

``set_config(config: string)``
   The configuration as JSON. It is the same object that
   ``/api/v2/machine/config`` returns. The server pushes it after every
   connect, and whenever it changes.

``enable``, ``disable``, ``restart``, ``reload_config``
   Commands from the website or from ``/api/v2/machine/control``. If the
   machine has ``set_config``, **Reload Config** pushes the configuration
   instead of calling ``reload_config``. A lock offers only **Unlock**, which
   calls ``enable``.

``open_compartment(compartment: int)``
   Lockers only. Unlocks one compartment. Only compartments with a numeric
   **Compartment ID** can be opened.

The server reads these entities: ``device_state``,
``current_power_consumption``, ``error_message``, ``rfiding_challenge``, and
``rfiding_server_verified``. A locker also reports one binary sensor named
``Compartment NN Locked`` per compartment, such as ``compartment_01_locked``
for compartment ``1``. The compartment table of the locker shows each one as
open or closed.

The machine's page also shows every ``sensor`` and ``text_sensor`` with
``entity_category: diagnostic``, a ``name``, and a value under **Diagnostics**,
together with ``current_power_consumption``.
To keep a diagnostic one off the page, remove its category or set ``internal: true``.

Machine requests
----------------

The machine sends requests with ``homeassistant.action``. The server answers
calls that have ``capture_response: true`` with a JSON object. All values in
``data`` are strings.

``rfiding.check_access``
   ``data``: ``token``, and optionally ``compartment``, ``tag_type``, and
   ``nonce``.

   ``token`` is the full token UID. While ``TOKEN_ID_LEGACY_LENGTH`` is set, the
   first 8 characters that old firmware sends still match. The server stores
   ``tag_type``, such as ``mifare_classic``, at the first check that sends it.
   It denies a token that reports another type later. The HTTP API takes the
   same value as ``tagType``.

   Response: ``{"access": true, "workingtime": 3600, "end_time": "23:59:59"}``
   or ``{"access": false, "error": "No Access!"}``. A denied access is a
   successful call. ``on_error`` runs only if the request itself failed.

   If the request has a ``nonce``, both responses return it. The machine
   compares the values, to ignore a late or replayed response.

``rfiding.config``
   ``data``: optionally ``firmware_version`` and ``ip_address``, which the
   server stores on the machine. Response: the configuration. The server logs
   a boot.

``rfiding.disabled``
   ``data``: optionally ``compartment`` and ``token``. Logs that the machine
   locked again. Without a token, the server credits the person who unlocked
   the machine or the compartment last.

.. warning::

   ESPHome sends ``homeassistant.action`` calls to **every** connected client
   that subscribed to them, and the first answer wins. Send requests only
   while ``rfiding server verified`` is on. Don't let Home Assistant connect to
   rfiding machines with "Allow the device to perform Home Assistant actions"
   turned on.

Firmware
--------

``docs/client/esphome/rfiding-native-api.yaml`` is a package for ESPHome
2025.10 or newer that implements this page. It replaces
``components/core/api.yaml`` and needs the substitution ``rfiding_api_key``.
Send the access check through the package while the server is verified, and
fall back to HTTP otherwise:

.. code-block:: yaml

   - if:
       condition:
         binary_sensor.is_on: rfiding_server_verified
       then:
         - script.execute:
             id: rfiding_api_check_access
             token_id: !lambda return token_id;
             compartment: ""
       else:
         # existing http_request.get to /api/v2/machine/check
