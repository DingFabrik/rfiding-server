People and tokens
=================

Add a person
------------

#. Open **People** and add a person.
#. Enter **Name**, **E-Mail address**, and **Member ID**.
#. Choose **Language**. Emails and Slack messages to the person use it.
#. Click **Save**.

To send notifications through Slack, also enter **Slack e-mail**: the email
address of the person's Slack account.

Give a person a token
---------------------

The quickest way uses a reader:

#. Let the person hold the new token to any reader.

   The reader shows "No Access!", and the serial appears in **Tokens** under
   the unknown tokens.

#. Click **Assign** next to the serial.
#. Choose the person, a **Type**, and a **Purpose**, such as "Member card".
#. Click **Save**.

The token works at the next read.

You can also open **Tokens**, add a token, and type the serial. Enter it as
lowercase hex without separators.

Labels
^^^^^^

A token type formats the label printed on a token. A type with the
**Label Prefix** ``M`` and the **Label ID Padding** ``4`` shows the label ID
``12`` as ``M0012``. The token form suggests the next free label ID of the
chosen type.

Replace a lost token
--------------------

#. Open the old token and archive it.

   The old token stops working at once. The access log keeps its history.

#. Give the person a new token.

Archiving frees the serial, so you can later give the same card or key fob to
someone else as a new token.

Once a token has been used, you can't change its person. Otherwise its new
person could see the accesses of the previous one.

Deactivate instead of archive
-----------------------------

Clear **Is Active** on a token to block it for a while, for example while the
person owes a fee. Set it again to allow the token.

Clear **Is Active** on a person to block all their tokens at once. Their
qualifications stay, so they get the same access back when you set it again.

Blacklist a serial
------------------

Some serials show up in the unknown tokens again and again, for example from
a bank card in a wallet. Click **Blacklist** next to the serial. The server then
never lists that serial as unknown.

A blacklist entry doesn't block access. The serial gets no access because
it belongs to no token.

Remove a person
---------------

Deleting a person also deletes their tokens and qualifications. The access
log keeps its entries, without the token. To keep the history, clear
**Is Active** instead.

Comments
--------

People, tokens, and machines have **Comments**. Use them for notes that other
users should see, such as "Key returned 2026-03-01". A user needs the
permission **Can comment on people** to comment on a person.
