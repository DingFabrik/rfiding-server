Backup and restore
==================

What to back up
---------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Data
     - Why
   * - The database
     - All people, tokens, machines, qualifications, the access log, and the
       periodic tasks.
   * - ``server/rfiding/settings.py``
     - Your configuration.
   * - ``/etc/rfiding.env``
     - ``DJANGO_SECRET_KEY`` and ``SPACE_STATE_SECRET``. A new secret key logs
       out all users. A new space secret must go to every client that changes
       the space state.
   * - The firmware secrets
     - ``machines/secrets.yaml`` in the ``rfiding-client`` repository. Without
       the encryption keys and OTA passwords, every board must be flashed
       again over USB.

You don't need to back up Redis or the static files. Redis holds only the
cache and the queues. ``collectstatic`` creates the static files again.

.. warning::

   The database contains personal data: names, email addresses, and the
   access log. Encrypt the backups, and keep them only as long as your
   privacy rules allow.

Back up the database
--------------------

Use the tool of your database. It is faster than Django's export, and it
keeps everything.

PostgreSQL:

.. code-block:: bash

    pg_dump --format=custom --file=rfiding-$(date +%F).dump rfiding

MySQL:

.. code-block:: bash

    mysqldump --single-transaction rfiding > rfiding-$(date +%F).sql

SQLite:

.. code-block:: bash

    sqlite3 server/db.sqlite3 ".backup rfiding-$(date +%F).sqlite3"

Run the backup from a daily cron job or systemd timer, and copy the file to
another machine.

Restore
-------

#. Stop the web server, the Celery worker, Celery beat, and the machine
   manager.
#. Restore the database with the tool of your database. For PostgreSQL:

   .. code-block:: bash

       pg_restore --clean --dbname=rfiding rfiding-2026-12-01.dump

#. Restore ``settings.py`` and ``/etc/rfiding.env``.
#. If the backup is from an older release, check out that release, or run
   ``./manage.py migrate`` with the current one.
#. Start the services.

Move to another database
------------------------

To move from SQLite to PostgreSQL, use Django's export:

#. Export the data from the old database:

   .. code-block:: bash

       ./manage.py dumpdata --natural-foreign --natural-primary \
           --exclude contenttypes --exclude auth.permission \
           --exclude django_celery_results --output rfiding.json

#. Point ``DATABASES`` at the new database.
#. Create the tables, and load the data:

   .. code-block:: bash

       ./manage.py migrate
       ./manage.py loaddata rfiding.json

Move to another server
----------------------

#. Install RFIDing on the new server with :doc:`installation`.
#. Restore the database, ``settings.py``, and ``/etc/rfiding.env``.
#. If the address of the server changes, update ``ALLOWED_HOSTS``,
   ``CSRF_TRUSTED_ORIGINS``, and ``HEALTH_CHECK_URL``.
#. If the address changes, flash every board with the new
   ``rfiding_server_url``. Do it before you turn off the old server.
