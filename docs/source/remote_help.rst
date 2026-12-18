Remote help
===========

The *Support* page can let someone connect to a box to fix a problem, using `NetBird <https://netbird.io>`_.
It is disabled unless the environment variable ``OPENHEMS_VPN=1`` is set.

The user clicks on *Autoriser l'aide à distance*. Access is closed when they click on
*Arrêter l'aide à distance*, or after 2 hours.

Once, in NetBird
----------------

* Create a group for the boxes, for example ``openhems-boxes``.
* **Delete the default "All to All" policy**: with it, the boxes of all your users can reach each other, and your machines.
* Add a policy from your machine to ``openhems-boxes``, TCP port 8000 only.

For each box
------------

* Create a **one-off** setup key, which adds the peer to ``openhems-boxes``.
* Give it to the user: it's the *code d'assistance*, asked the first time only.

With Docker
-----------

NetBird runs in its own container, next to OpenHEMS::

    docker compose -f docker/remote-help/docker-compose.yml up -d --build

Without Docker
--------------

Install NetBird on the box, make sure the user running OpenHEMS can run ``netbird up`` and ``netbird down``,
and start OpenHEMS with ``OPENHEMS_VPN=1``.

Limits
------

* The 2 hours limit is applied by OpenHEMS. If OpenHEMS is stopped during a session, access is closed when it starts again.
* Without Docker, NetBird runs on the host: it's the NetBird policy which limits access to the port 8000.
