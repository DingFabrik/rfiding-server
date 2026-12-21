Concepts
========

RFIDing decides whether a person may use a machine. It answers from four
records: the person, the token they hold, the machine, and the qualification
that links the person to the machine. The other records change that answer or
record it.

People and users
----------------

A **person** is anybody who uses the space: a member, a guest, or an
instructor. A person has a name, an optional member ID, and an email address.
People never log in to the management website. They can view their own
qualifications on the :doc:`self-service` page.

A **user** is an account that logs in to the management website with an email
address and a password. Users manage people, tokens, and machines. The
permissions of a user decide which pages they see. :doc:`permissions` lists
them. A user and a person are separate records, even when they describe the
same human.

Tokens
------

A **token** is an RFID card or key fob. Its **Serial** is the UID of the chip,
in lowercase hex. :doc:`/planning/tokens` lists the types that work. Each token belongs to one person.

A **token type** groups tokens and formats the label printed on them.

An **unknown token** is a serial that a reader sent and that matches no token.
The server keeps it, so you can turn it into a token for a new member.

A **blacklisted token** is a serial that the server never keeps as an unknown
token, such as a bank card that people often hold to the reader by mistake.

Machines
--------

A **machine** is anything that a reader controls. Its type decides how it
behaves:

Primary
   A machine that people unlock with a token, such as a table saw.

Secondary
   A machine without its own access check, such as dust extraction. It
   switches on and off with the primary machines that are linked to it.

Lock
   A single lock, such as a door.

Locker
   A cabinet with several compartments. The locker holds the reader and
   forwards each access check to one compartment.

Compartment
   One door of a locker.

A **location** groups machines by room or area. Locations can be nested.

A **machine link** connects a secondary machine to a primary machine, so the
server switches both together.

A **registration request** is a new board that contacted the server and has
no machine record yet.

A **control key** lets an outside system, such as a chat bot, send commands to
one machine through the API.

Qualifications
--------------

A **qualification** allows one person to use one machine. It has a
permission level that says when the person has access. It can also make the
person an **instructor**, who instructs others, or a **maintainer**, who may use
the machine during maintenance.

A qualification can **expire** when the person doesn't use the machine for a
time that the machine sets.

Time limits
-----------

The **space state** says whether the space is open. Many qualifications only
grant access while it is open.

A **holiday** is a date on which some machines can't be used.

The **schedule** of a machine lists the times at which it can be used.

Records of use
--------------

The **access log** records every unlock, every lock, every boot, and every
denied access check, with the reason for the denial.

The **audit log** records every change that a user makes on the website.

Where to go next
----------------

- :doc:`access-rules` explains how the server combines these records into one
  answer.
- :doc:`people` and :doc:`machines` describe the daily tasks.
