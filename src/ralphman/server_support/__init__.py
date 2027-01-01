#!/usr/bin/env python3
"""Server-support family: the HTTP handler, static-file helpers, and
index rendering.

Three cohesive pieces of the workspace server's HTTP surface
(extracted from the flat modules that used to sit beside this package):

* :mod:`ralphman.server_support.server_handler` — the request handler
  (:class:`~ralphman.server_support.server_handler.RalphManHandler`)
  and the threaded server class; a pure router that delegates every
  route to a focused module;
* :mod:`ralphman.server_support.static_files` — the content-type
  mapping and sibling static-asset helpers;
* :mod:`ralphman.server_support.index_render` — assembles the
  single-page app's HTML from ``static/index.html`` and its partials.

``server.py`` and ``control_plane.py`` (the two entry points) stay at
the ``ralphman/`` top level; ``server.py`` keeps re-exporting the
handler/server classes for existing ``server.RalphManHandler`` /
``server.RalphManServer`` references.
"""
