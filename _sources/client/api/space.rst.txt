.. index::
    single: Space state

Space state API
===============

A door switch, a bot, or a script opens and closes the space through this
API. Reading the state needs no secret. Changing it needs
``SPACE_STATE_SECRET``.

.. http:get:: /api/v2/space/status

   Returns the current state.

   **Example response**:

   .. sourcecode:: http

      HTTP/1.1 200 OK
      Content-Type: application/json

      {"open": true, "changed_at": "2026-12-20T18:02:11+01:00"}

   :>json boolean open: whether the space is open
   :>json string changed_at: when the state last changed
   :statuscode 200: no error

.. http:post:: /api/v2/space/status

   Changes the state.

   **Example request**:

   .. sourcecode:: http

      POST /api/v2/space/status HTTP/1.1
      X-Space-Secret: <SPACE_STATE_SECRET>
      Content-Type: application/json

      {"state": "open"}

   **Example response**:

   .. sourcecode:: http

      HTTP/1.1 200 OK
      Content-Type: application/json

      {"open": true}

   :reqheader X-Space-Secret: the value of ``SPACE_STATE_SECRET``. A
      ``secret`` field in the body also works.
   :<json string state: ``open``, ``true``, or ``1`` to open. ``closed``,
      ``false``, or ``0`` to close.
   :statuscode 200: the state is changed, or was already the same
   :statuscode 400: the state is missing or unknown
   :statuscode 403: the secret is wrong
   :statuscode 429: more than 10 wrong secrets per hour from this address

With ``curl``:

.. code-block:: bash

    curl -X POST https://rfiding.example.com/api/v2/space/status \
        -H "X-Space-Secret: $SPACE_STATE_SECRET" \
        -H "Content-Type: application/json" \
        -d '{"state": "closed"}'

A change notifies the reporters in ``SPACE_REPORTERS``, such as a Slack
channel. :doc:`/admin/configuration` describes them.

.. note::

   Old clients send ``secret`` and ``state`` as query parameters of a GET
   request. The server still accepts that, but the secret then ends up in the
   logs of every proxy. Use POST.
