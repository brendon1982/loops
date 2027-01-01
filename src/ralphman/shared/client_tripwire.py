"""Fail-fast tripwire for the production chat clients in test suites.

Invariant: nothing in a service-layer test may reach a real model call.
The three production clients (:mod:`shared.api_client`,
:mod:`shared.anthropic_client`, :mod:`shared.responses_client`) are the
only surfaces that open an HTTP connection to an inference engine, and
every production caller reaches them through :mod:`shared.api_router`,
which resolves them as module attributes at call time — so replacing
each client's ``chat`` attribute covers every caller, including seams a
test forgot to fake.

Install per test module via ``setUpModule``/``tearDownModule``, the
same shape as :mod:`shared.network_guard` (the parallel runner isolates
modules into separate processes, so the guard must be per module)::

    from ralphman.shared.client_tripwire import setUpModule, tearDownModule  # noqa: F401

``setUpModule`` replaces the ``chat`` attribute of each client with a
fake that raises ``AssertionError`` naming the client that was reached
and the model it was asked about; ``tearDownModule`` restores the
originals. Double install/uninstall is guarded: a repeat ``setUpModule``
is a no-op and the restore only runs for the install it reverses.

Exempt (must NOT install — they exercise the real clients on purpose):

* ``shared/tests/clients/*`` — client-transport tests mocking
  ``urlopen`` one layer down.
* ``ralphman/tests/test_read_image_integration.py`` — real router plus
  real clients, fake transport.
* ``ralphman/tests/chat_engine/test_provider_wiring.py`` — patches the
  clients' ``chat`` itself to assert call-site wiring.
"""

import importlib

_CLIENT_MODULES = (
    "ralphman.shared.api_client",
    "ralphman.shared.anthropic_client",
    "ralphman.shared.responses_client",
)

#: Original ``chat`` attribute per module name; empty when uninstalled.
#: Non-empty doubles as the installed flag (double-install guard).
_ORIGINALS = {}


def _chat_name(module_name):
    """Human-readable name for the assertion message."""
    return module_name.rsplit(".", 1)[-1]


def _make_tripwire(module_name):
    """Build the raising fake for one client module.

    The signature mirrors the real ``chat`` entry points (everything
    positional up to ``messages``, everything after keyword-only) so a
    tripwire hit surfaces the call arguments instead of a confusing
    ``TypeError``; the ``model`` argument is echoed into the message as
    surface context.
    """
    def tripwire_chat(base_url, api_key, model, messages,
                      *args, **kwargs):
        raise AssertionError(
            "%s.chat was reached from a service-layer test; nothing in "
            "such a test may reach a real model call (model=%r, "
            "messages=%d). Fake the seam the caller uses (chat_fn / "
            "_test_chat_fn / the injected chat) or exempt the module "
            "from this tripwire with a documented reason."
            % (_chat_name(module_name), model,
               len(messages) if messages else 0))

    return tripwire_chat


def setUpModule():
    """Install the tripwire on all three clients; a repeat is a no-op."""
    if _ORIGINALS:
        return
    for module_name in _CLIENT_MODULES:
        module = importlib.import_module(module_name)
        _ORIGINALS[module_name] = module.chat
        module.chat = _make_tripwire(module_name)


def tearDownModule():
    """Restore the originals; a repeat (or install-less) call is a no-op."""
    for module_name, original in _ORIGINALS.items():
        importlib.import_module(module_name).chat = original
    _ORIGINALS.clear()


__all__ = ["setUpModule", "tearDownModule"]
