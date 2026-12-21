.. index::
    single: REST API
    single: OAuth

REST API
========

The REST API covers the data and the actions of the management website:
people, tokens, machines, qualifications, the access log, and more. Use it to
connect a member database or to build reports. Machines don't use it.

Endpoints
---------

All paths start with ``/api/rest/v1/``. The server describes every endpoint
in an OpenAPI schema:

- ``/api/rest/v1/schema/``: the schema as YAML.
- ``/api/rest/v1/schema/swagger-ui/``: the schema in Swagger UI.
- ``/api/rest/v1/schema/redoc/``: the schema in ReDoc.

The main resources are ``machines``, ``machine-times``, ``people``,
``qualifications``, ``tokens``, ``token-types``, ``unknown-tokens``,
``blacklisted-tokens``, ``access-logs``, ``holidays``, ``locations``,
``space-states``, ``users``, ``groups``, ``comments``, and ``audit-log``.

Authentication
--------------

The REST API accepts only OAuth 2 access tokens. Send the token in the
``Authorization`` header:

.. code-block:: http

    GET /api/rest/v1/people/ HTTP/1.1
    Authorization: Bearer <access token>

#. In the Django admin, open **Applications** and add an application.
#. Choose the grant type:

   - **Authorization code**, for an app that acts for a user who logs in.
     The client must use PKCE with ``S256``.
   - **Client credentials**, for a script. It acts as the user that you set
     in the application.

#. Request a token from ``/api/rest/v1/oauth/token/``. The authorization
   code flow starts at ``/api/rest/v1/oauth/authorize/``.

An access token is valid for 8 hours. The server rejects the implicit and
password grants.

Scopes and permissions
----------------------

``read``
   Required for ``GET`` requests.

``write``
   Required for every other method.

The token also needs the user's permissions. A token of a user without
``people.view_person`` can't list people. :doc:`/user/permissions` lists the
permissions.

Lists
-----

Lists come in pages. ``page`` selects the page. ``page_size`` sets its length,
up to 300. The default length is the page length that the user set on the
website. Most lists also accept ``search``, ``ordering``, and the filters of
the matching website list.

Each client may send 1000 requests per hour. The setting
``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["user"]`` changes the limit.
