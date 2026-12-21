Server size and upkeep
======================

Server size
-----------

RFIDing runs on one small Linux server, either a virtual machine or a computer
in your space. Start with this size:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Resource
     - Starting point
   * - CPU
     - 2 cores
   * - Memory
     - 2 GB, including the database and Redis
   * - Disk
     - 20 GB
   * - System
     - Linux with Python 3.13 or newer, such as Debian 13

These values are an estimate, not the result of a load test. The web server,
the Celery worker, and the machine manager each use between 110 and 130 MB of
memory right after they start. The Celery worker also starts one process per
CPU core. On a server with many cores, limit them with ``--concurrency 2`` in
``rfiding-worker.service``.

The access log grows with every use of a machine. Limit it with
``ACCESS_LOG_DELETE_DAYS``, which :doc:`/admin/configuration` describes.

Where to run it
---------------

The machines must reach the server over HTTP or HTTPS. With the ESPHome native
API, the server must also reach port 6053 of every machine. A server in the
network of your space meets both conditions. A server outside it needs a VPN
to the machines.

No machine stores a list of tokens. While the server or the network is down,
nobody can unlock a machine or a door. A server in your space keeps working
when the internet connection fails.

Upkeep
------

Somebody in your space must do these tasks:

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - When
     - Task
   * - Once, then automatic
     - Set up the daily database backup, the service check, and the renewal of
       the TLS certificate. See :doc:`/admin/backup` and
       :doc:`/admin/monitoring`.
   * - When a check fails
     - Read the logs, and restart or repair the service. See
       :doc:`/admin/troubleshooting`.
   * - Every month
     - Install the security updates of the operating system.
   * - With each release
     - Read the release notes, and upgrade the server. Some releases also need
       new firmware on the machines. See :doc:`/admin/upgrading`.
   * - Twice a year
     - Restore a backup on another machine, to check that it works.
   * - All the time
     - Add people and tokens, record who was instructed on which machine, and
       block lost tokens. This needs no access to the server, only a user
       account on the website.

At least two people should have access to the server, so a problem doesn't have
to wait for one person.
