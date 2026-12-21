Machine setup
=============

This guide flashes a board with the ESPHome-based ``rfiding-client`` firmware
and adds it to the server. It assumes a server installed with
:doc:`/admin/installation`, with ``ENABLE_CLIENT_API = True`` and the machine
manager running.

Requirements
------------

- A device that one of the device files in ``rfiding-client/devices``
  supports. :doc:`/planning/hardware` lists the parts:

  ``seeed-relay.yaml``
     A machine that two latching relays switch, with a power meter. Use it for
     primary and secondary machines.

  ``esp8266_lock_ring.yaml``
     A door lock with an LED ring.

  ``locker.yaml``
     A locker with several compartments.

- `ESPHome <https://esphome.io/guides/installing_esphome/>`_ 2025.10 or newer
  on your computer.
- A clone of the ``rfiding-client`` repository.
- A USB cable for the first flash.

Server settings
---------------

Set these once per instance in ``rfiding/settings.py``:

- Set ``ESPHOME_VERIFY_SERVER = False``. The firmware doesn't implement the
  ``rfiding_authenticate`` action, so the website would show every machine as
  *Unverified*. :doc:`api/native` describes the verification and a package
  that adds it.
- Set ``ENFORCE_API_KEYS = True`` if every machine has an API key. The HTTP API
  then rejects machines without one.

Restart the web server and the machine manager after you change the settings.

Configuration
-------------

#. Generate an encryption key for the native API, and an API key for the HTTP
   API:

   .. code-block:: bash

       openssl rand -base64 32  # encryption key
       openssl rand -hex 32     # API key

   Use different keys for each machine.

#. Add both keys and an OTA password to ``machines/secrets.yaml``. Git ignores
   that file:

   .. code-block:: yaml

       encryption_bandsaw: "<the encryption key>"
       api_key_bandsaw: "<the API key>"
       ota_bandsaw: "<a random password>"
       wifi_ssid: "<your Wi-Fi network>"
       wifi_password: "<your Wi-Fi password>"

#. Create ``machines/bandsaw.yaml``:

   .. code-block:: yaml

       substitutions:
         client_name: rfiding-bandsaw
         name_add_mac_suffix: "false"
         encryption_key: !secret encryption_bandsaw
         rfiding_api_key: !secret api_key_bandsaw
         ota_password: !secret ota_bandsaw
         rfiding_server_url: "https://rfiding.example.com"
         wifi_ssid: !secret wifi_ssid
         wifi_password: !secret wifi_password

       packages:
         device: !include ../devices/seeed-relay.yaml

   ``client_name`` becomes the host name that the server shows. Set
   ``rfiding_server_url`` to the address of the website, without a trailing
   slash.

   For a locker, also set ``compartment_count``, and include one
   ``locker_compartment.yaml`` package per compartment.
   ``examples/locker.yaml`` shows how.

#. Check the configuration:

   .. code-block:: bash

       esphome config machines/bandsaw.yaml

Flashing
--------

#. Connect the board over USB.
#. Compile and flash the firmware:

   .. code-block:: bash

       esphome run machines/bandsaw.yaml

   ESPHome asks which port to use. Choose the USB port.

The board joins the Wi-Fi network and sends a registration request to the
server. Its display shows that it has no connection yet. The board repeats the
request every 60 seconds.

Machine record
--------------

#. On the website, open **Machines** and add a machine.

   The page lists **Pending Registration Requests**, with the MAC address and
   the host name of each board.

#. Click **Create** next to your board.

   The form fills in **MAC Address**, **IP-Address**, and **Hostname**.

#. In **General**, set **Name**, **Type**, **Location**, and **State**. Keep
   the state at **Active**.
#. In **Access**, set **Needs Qualification** and the qualification expiry.
#. In **Schedule**, add time windows if the machine may be used only at
   certain times.
#. In **Session**, set **Run Timer** and **Minimum Power** (in watts).
#. In **Device**, set **Chip**. Paste the keys from ``machines/secrets.yaml``
   into **Encryption Key** and **API Key**.
#. Click **Save**.

Within 60 seconds, the board asks again and learns that it is registered. It
loads its configuration, and the machine manager connects to it. The machine
page then shows the machine's live state. :doc:`/user/machine-settings`
explains each setting.

First test
----------

The test needs a person record for yourself, a token, and an open space.

#. If you have no person record yet, open **People** and add yourself.
#. Hold your token to the reader. The reader shows "No Access!", because the
   server doesn't know the token yet.
#. Open **Tokens**. Click **Assign** next to the serial, and choose yourself.
   :doc:`/user/people` describes the form.
#. On the machine page, click **Qualify People**, and qualify yourself.
#. Open the space. A qualification at the default level **If Open** grants
   access only while the space is open. Run this command with the
   ``SPACE_STATE_SECRET`` from ``/etc/rfiding.env``:

   .. code-block:: bash

       curl -X POST https://rfiding.example.com/api/v2/space/status \
           -H "X-Space-Secret: <SPACE_STATE_SECRET>" \
           -H "Content-Type: application/json" \
           -d '{"state": "open"}'

   The server answers ``{"open": true}``.

#. Hold your token to the reader again.

The machine unlocks, and the access log shows an **Enabled** entry. If the
reader shows "No Access!", the access log names the reason.

Over-the-air updates
--------------------

Later updates don't need the cable. Run ``esphome run machines/bandsaw.yaml``
again, and choose the network address of the board. ESPHome flashes over Wi-Fi
with the OTA password.

Flashing restarts the board, which locks the machine. Flash when nobody uses
it.

API key for an existing machine
-------------------------------

Flash the board before you enter the key on the server. The server ignores
the header until the machine has an **API Key**, so the machine keeps working
in between.

#. Add ``rfiding_api_key`` to the configuration of the machine, and flash the
   board.
#. Open the machine on the website, and click **Edit**.
#. In **Device**, enter the same key in **API Key**.
#. Click **Save**.

Next steps
----------

- To switch dust extraction with this machine, see the machine links in
  :doc:`/user/machines`.
- If something doesn't work, see :doc:`/admin/troubleshooting`.
