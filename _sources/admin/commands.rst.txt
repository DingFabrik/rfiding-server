Management commands
===================

Run the commands as the user ``rfiding``, from the ``server`` directory, inside
the Poetry environment, with the secrets loaded:

.. code-block:: bash

    sudo -iu rfiding
    cd /opt/rfiding-server/server
    source ../.venv/bin/activate
    set -a; . /etc/rfiding.env; set +a
    ./manage.py <command>

``./manage.py help`` lists all commands, including Django's own.

Services
--------

``machine_manager``
   Keeps a native API connection open to every machine with an encryption
   key, and relays commands and states between the machines and the website.
   Run it as a service. Run only one.

Access log
----------

``anonymize_old_access_log``
   Removes the token and the user from entries older than ``ACCESS_LOG_ANONYMIZE_DAYS``.

``delete_old_access_log``
   Deletes entries older than ``ACCESS_LOG_DELETE_DAYS``.

The periodic tasks ``access_log.tasks.anonymize_old_access_log`` and
``access_log.tasks.delete_old_access_log`` do the same as these
commands. Schedule the tasks instead of a cron job.

Qualifications
--------------

``expire_qualifications``
   Marks qualifications as expired that have passed their **Expires At**.

``notify_expiring_qualifications``
   Sends a warning to each person whose qualification expires within the
   next 7 days.

Both commands run the same code as the periodic tasks
``people.tasks.expire_qualifications`` and
``people.tasks.notify_expiring_qualifications``.

Test data
---------

Never run these commands on a production database.

``generate_test_data``
   Creates sample people, tokens, and machines.

``generate_demo_statistics``
   Adds demo machines, people, qualifications, and two years of access log
   for the statistics page. It leaves existing data alone.

   .. code-block:: text

       --people N   Number of people. Default: 80.
       --days N     Days of access log. Default: 730.
       --seed N     Random seed. Default: 42.
       --clear      Delete the demo data first.

Django commands
---------------

These Django commands are part of every installation and upgrade:

``migrate``
   Creates and updates the database tables.

``createsuperuser``
   Creates a user with every permission.

``changepassword <email>``
   Sets a new password for a user.

``collectstatic``
   Copies the static files to ``STATIC_ROOT``.

``check --deploy --database default``
   Checks the configuration. :doc:`monitoring` describes the checks.
