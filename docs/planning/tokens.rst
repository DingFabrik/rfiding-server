Supported tokens
================

A token is the RFID card or key fob that a person holds to a reader. RFIDing
identifies a token by its UID, the number that the manufacturer stored in the
chip. The firmware reads tokens with a PN532 reader, which works at 13.56 MHz
with chips of the standard ISO 14443 Type A.

Types
-----

.. list-table::
   :header-rows: 1
   :widths: 45 15 40

   * - Token
     - Works
     - **Tag Type** in RFIDing
   * - MIFARE Classic
     - Yes
     - ``mifare_classic``
   * - MIFARE Ultralight, NTAG213, NTAG215, NTAG216
     - Yes
     - ``type_2``
   * - Other ISO 14443 Type A chips with a fixed UID, such as MIFARE DESFire
     - Yes
     - ``unknown``
   * - Chips that send a random UID, such as many phones and some bank cards
     - No
     - The server sees another token at every read.
   * - 125 kHz chips, such as EM4100 and HID Prox
     - No
     - The reader doesn't detect them.
   * - ISO 14443 Type B, FeliCa, and ISO 15693 chips
     - No
     - The firmware doesn't look for them.

UIDs of 4, 7, and 10 bytes work.

If your members already have cards, for example from a gym or a library, test
one of each kind. Hold it to a reader twice. If the same serial appears in the
unknown tokens both times, the card works.

Copied tokens
-------------

The UID is not a secret. Anyone who holds a token to a suitable reader can
copy its UID to another chip. RFIDing doesn't use the encryption features of
chips such as MIFARE DESFire, so an expensive chip is as easy to copy here as
a cheap one.

The server stores the chip type of each token and denies a copy on a chip of
another type. It can't detect a copy on the same type. Decide whether this
protection is enough for each door and machine.
:doc:`/user/access-rules` describes the check.

If a token is lost, archive it on the website. It stops working at once.
