What to buy or build
====================

Every machine, door, or locker needs its own device: a microcontroller board
with a token reader and something that switches the power or opens the lock.
You build or assemble these devices yourself. The ``rfiding-client`` firmware
runs on them.

Parts for each device
---------------------

The firmware supports these devices. All of them read tokens with a PN532
reader, connected over I2C.

.. list-table::
   :header-rows: 1
   :widths: 15 25 60

   * - Use
     - Device file
     - Parts
   * - Machine
     - ``seeed-relay.yaml``
     - Seeed Studio XIAO ESP32-C3, two latching relays, BL0942 power meter,
       SSD1306 OLED with 128x32 pixels, two WS2812B LEDs, button
   * - Door lock
     - ``esp8266_lock_ring.yaml``
     - D1 mini (ESP8266), ring of 12 addressable RGB LEDs, contact that
       reports whether the door is open, electric lock that opens on a pulse
   * - Locker
     - ``locker.yaml``
     - ESP32 development board, ST7920 LCD with 128x64 pixels, keypad with 4
       rows and 3 columns, lock controller board with a serial port, one
       electric lock per compartment. One device controls up to 24
       compartments.

Each device also needs a power supply, an enclosure, and Wi-Fi at its
location.

The ``rfiding-client`` repository contains the KiCad files of a circuit board
for the machine device. The board connects the reader, the OLED, the button,
and the two LEDs. The repository also has the 3D files of matching enclosure
plates.

Parts for the space
-------------------

- A server. :doc:`server` describes it.
- One token per person. :doc:`tokens` lists the supported types.
- A computer with a USB port and ESPHome, to flash the devices.
- Optional: a door switch or a bot that opens and closes the space through the
  :doc:`/client/api/space`.

Skills
------

- Soldering and simple electronics, to assemble a device.
- Basic use of the command line, to flash the firmware.
- Linux administration, to run the server.

.. warning::

   Mains voltage can kill. Have a qualified electrician install every device
   that switches a machine. Check that the relay is rated for the voltage and
   the current of the machine. RFIDing controls access. It doesn't replace an
   emergency stop, and a locked door must still open from the inside in an
   emergency.

Start with one machine
----------------------

Build one device and set up one machine before you order parts for the whole
space. :doc:`/client/machine-setup` describes how to flash the device and add
it to the server.
