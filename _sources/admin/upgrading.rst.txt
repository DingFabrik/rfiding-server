Upgrading
=========

Read the release notes in :doc:`/changes/index` before you upgrade. They list
changed settings and steps that a release needs.

Upgrade steps
-------------

#. Back up the database. :doc:`backup` shows how.
#. Open a shell as ``rfiding``, and get the new code:

   .. code-block:: bash

       sudo -iu rfiding
       cd /opt/rfiding-server
       git fetch --tags
       git checkout <release tag>

   If you run the development branch ``dev`` instead of a release, run
   ``git pull``.

#. Install the dependencies and build the frontend:

   .. code-block:: bash

       poetry install --only main
       npm ci
       npm run build

#. Compare your ``server/rfiding/settings.py`` with the new
   ``settings.prod.py``. Copy new settings into your file.
#. Activate the environment, and load the secrets. The production settings
   refuse to start without them:

   .. code-block:: bash

       source .venv/bin/activate
       cd server
       set -a; . /etc/rfiding.env; set +a

#. Update the database and the static files:

   .. code-block:: bash

       ./manage.py migrate
       ./manage.py collectstatic --noinput

#. From your administrator account, restart all services:

   .. code-block:: bash

       sudo systemctl restart rfiding-web rfiding-worker rfiding-beat rfiding-machine-manager

#. In the shell of ``rfiding``, check that every service runs the new version:

   .. code-block:: bash

       ./manage.py check --deploy --database default
       ./manage.py check --deploy --tag services --fail-level WARNING

What happens to the machines
----------------------------

Machines keep working while the web server restarts, except for the few
seconds without a server. A reader that can't reach the server shows
``no_connection`` and tries again at the next token.

When the machine manager restarts, it reconnects to every machine within a
minute. :doc:`/user/machines` describes what a restart means for linked
secondary machines.

Firmware upgrades
-----------------

Server and firmware are released separately. Read the release notes for
changes in the API that need new firmware. Flash new firmware over the air
with ``esphome run``. See the over-the-air updates in
:doc:`/client/machine-setup`.
