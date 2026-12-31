"""Bare-name import aliasing for the ``ralphman`` package tree.

Both import roots are on ``sys.path`` (``src/`` and ``src/ralphman/``),
so a flat import (``import shared.clock``) and its package-qualified
form (``import ralphman.shared.clock``) would otherwise fork two module
objects per module — a test patching a name on one identity misses the
producer reaching the other. The storage packages (``events``,
``events_log``, ``migrations``, ``board``) alias themselves in their own
``__init__``; this finder generalises the pattern to every top-level
name of the ``ralphman`` package: an import whose root is a flat name
that also exists as ``ralphman.<root>`` resolves to the ``ralphman``
module object instead of loading a second copy.

Two-direction bookkeeping happens at *module completion* (in
``_register_flat_alias``), never mid-load: a bare import of a not-yet-
loaded module is serviced by delegating the load to the qualified name
(the machinery runs the real ``__init__`` chain under ``ralphman.*``),
then registering the flat name as an alias of the finished object. The
delegation also covers descendants of an already-loading flat root (a
``from board_api import ...`` inside a delegated ``import board``):
``importlib.import_module`` finds the mid-load qualified parent and
loads just the child. A qualified import completes with the flat names
already registered — they point at the same objects.

Installed from ``ralphman/__init__.py`` so it is in place before any
``ralphman`` submodule loads.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys

_PKG_DIR: str | None = None
_finder: _FlatNameAliasFinder | None = None


def install(pkg_dir: str) -> None:
    """Install the alias finder once per process (idempotent).

    ``pkg_dir`` is the directory of the ``ralphman`` package (the
    caller passes ``os.path.dirname(__file__)``); its top-level names
    (``shared``, ``paths``, ``board``, ...) are the flat names the
    finder aliases.
    """
    global _PKG_DIR, _finder
    if _finder is not None:
        return
    _PKG_DIR = os.path.normcase(os.path.abspath(pkg_dir))
    _finder = _FlatNameAliasFinder()
    # Insert before the path-based finders so a flat directory entry on
    # ``src/ralphman/`` never wins resolution over the alias.
    sys.meta_path.insert(0, _finder)


class _FlatNameAliasFinder(importlib.abc.MetaPathFinder):
    """Map flat ``ralphman`` top-level names to their qualified objects."""

    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".", 1)[0]
        if root == "ralphman":
            # The root IS the ralphman package: resolve through the
            # standard machinery (it lives under ``src/``, not flat).
            return None
        qualified = "ralphman." + fullname
        if root in sys.modules and "." not in root:
            # A flat root is mid-load: either this finder delegated the
            # flat load itself, or a parent alias-delegated load is
            # running it. The qualified chain is loading alongside, so
            # a flat *root* import here resolves to that same module —
            # but a flat *descendant* must NOT: the standard machinery
            # would load the second copy from the flat sys.path entry
            # (the qualified parent exists, but its child does not).
            if "." not in fullname:
                return None
            # Qualified import while a flat root is mid-load: the flat
            # root's load chain imports qualified children
            # (``from ralphman import paths``); the qualified parent
            # is mid-load in ``sys.modules``, so delegate — the
            # machinery loads just this module without re-running the
            # parent's init.
            spec = self._delegate(qualified, fullname)
            if spec is None:
                return None
            return self._finish_alias(fullname, spec)
        if root not in sys.modules and not _is_flat_ralphman_name(root):
            return None
        # ``root`` is aliasable (or already loading): service this
        # import under the qualified name.
        if qualified in sys.modules:
            # Already loaded under the qualified name: bind the flat
            # name to that same object.
            return _alias_spec(fullname, sys.modules[qualified])
        if "ralphman." + root in sys.modules:
            # The qualified root is mid-load. That happens when a
            # *parent* flat import (e.g. ``import board``) was delegated
            # here and a module inside the load chain imports this root
            # flat (e.g. ``from board_api import ...`` -> ``board.api``):
            # the ``ralphman`` init already ran under this qualified
            # load, so this finder must keep servicing every descendant
            # flat name too — delegating the qualified load now
            # (``importlib.import_module`` finds the mid-load parent in
            # sys.modules and does not re-run its init) and aliasing the
            # finished child. Returning None here would let the standard
            # machinery load a second copy from a flat sys.path entry.
            spec = self._delegate(qualified, fullname)
            if spec is None:
                return None
            return self._finish_alias(fullname, spec)
        # Not loaded anywhere: load it under the qualified name now
        # (the machinery runs the real ``__init__`` chain, which
        # re-enters this finder for any flat imports inside — those
        # land in the branches above), then alias.
        module = self._delegate(qualified, fullname, load=True)
        if module is None:
            return None
        _alias_loaded_submodules(fullname, module)
        return self._finish_alias(fullname, module)

    @staticmethod
    def _finish_alias(fullname, module):
        """Register the flat alias and hand back the alias spec.

        The flat entry must be *absent* from ``sys.modules`` when the
        alias spec is returned: the bootstrap's ``_find_spec`` prefers
        an already-loaded module's own ``__spec__`` over the finder's,
        and that ``__spec__`` carries the *qualified* name with the real
        file loader — ``_load_unlocked`` would then re-exec the file and
        fork a second module object (a flat ``mock.patch`` would patch
        the copy nobody reaches). The delegated load (or a module
        alias block's ``setdefault``) may have registered the flat name;
        remove it so the machinery loads from the alias spec itself.
        ``_load_unlocked`` re-registers the flat name from the alias
        spec, and the post-load parent-attribute set re-points the
        parent at the same object.
        """
        _register_flat_alias(fullname, module)
        if sys.modules.get(fullname) is module:
            del sys.modules[fullname]
        return _alias_spec(fullname, module)

    @staticmethod
    def _delegate(qualified, fullname, load=False):
        """Run the qualified import; alias the finished module.

        Returns the module object itself (spec construction is the
        caller's job) or ``None`` when the qualified import fails.

        ``importlib.import_module`` runs ``_gcd_import`` on the full
        dotted name: it imports the whole chain (a mid-load qualified
        parent is found in ``sys.modules`` and its init is not
        re-run), and — unlike ``__import__(name, fromlist=[leaf])`` —
        it never re-enters ``_handle_fromlist``, which would re-import
        the *flat* leaf name when the requested module is mid-load and
        the recursion would cycle back through this finder. That
        re-entry is why a delegating thread flag once guarded
        ``find_spec``; with ``import_module`` there is no cycle, so
        flat imports made *inside* a delegated load resolve through
        the normal alias/delegate branches instead of forking a flat
        copy from the flat sys.path entry. ``load`` marks the case
        where the module was not loaded anywhere yet: the flat alias
        and every loaded submodule get registered after the finish.
        """
        try:
            module = importlib.import_module(qualified)
            # ``import_module`` returns the requested module, but a
            # mid-load qualified parent can hand back a stale object
            # from a circular import; the sys.modules entry is the
            # authoritative one.
            module = sys.modules.get(qualified, module)
        except ImportError:
            # The qualified name genuinely does not resolve (e.g. a
            # stdlib descendant reached while a flat root loads);
            # standard machinery takes over.
            return None
        if module is None:
            return None
        # Alias registration is the caller's job (``_finish_alias``):
        # the flat entry must be removable before the alias spec goes
        # back to the import machinery, or it re-execs under the flat
        # name and forks a second module object.
        if load:
            _alias_loaded_submodules(fullname, module)
        return module



def _alias_loaded_submodules(fullname: str, module) -> None:
    """Register flat aliases for the submodules the delegated load ran.

    The qualified load (``__import__(qualified, ...)``) registers its
    submodules only under qualified names
    (``ralphman.scheduler_service.services``); a caller reaching for
    the flat submodule name (``sys.modules["scheduler_service.services"]``
    or ``import scheduler_service.services``) would otherwise fork a
    second copy of the submodule file. Alias every already-loaded
    descendant so both names name the same objects.
    """
    prefix = "ralphman." + fullname + "."
    for name in list(sys.modules):
        if name.startswith(prefix):
            # ``ralphman.X.Y`` -> ``X.Y`` (strip only the package root).
            _register_flat_alias(name[len("ralphman."):], sys.modules[name])


def _is_flat_ralphman_name(root: str) -> bool:
    """Whether ``root`` names a top-level module or package of ``ralphman``."""
    if _PKG_DIR is None:
        return False
    if os.path.isfile(os.path.join(_PKG_DIR, root + ".py")):
        return True
    if os.path.isfile(os.path.join(_PKG_DIR, root, "__init__.py")):
        return True
    # Namespace-package directories (no ``__init__.py``) count too.
    return os.path.isdir(os.path.join(_PKG_DIR, root))


class _AliasLoader(importlib.abc.Loader):
    """Yield an already-loaded module object instead of exec-ing."""

    def __init__(self, module):
        self._module = module

    def create_module(self, spec):
        return self._module

    def exec_module(self, module):
        # Already executed under the qualified name; nothing to do.
        pass


def _alias_spec(fullname: str, module):
    spec = importlib.util.spec_from_loader(fullname, loader=_AliasLoader(module))
    spec.origin = getattr(module, "__file__", None)
    return spec


def _register_flat_alias(fullname: str, module) -> None:
    """Point ``sys.modules[fullname]`` (and the parent attribute) at ``module``.

    ``setdefault``-style: an existing flat entry is only replaced when
    it is a different object (the qualified copy won the race), so a
    bare module loaded before the finder was installed is never silently
    kept over the qualified one.

    The parent attribute is only synced when it is still absent. A
    parent that already bound the name did so *deliberately*: the
    package's ``__init__`` may re-export a different object under the
    submodule's name (``ralphman.events`` re-exports the bus instance
    as ``bus`` while ``bus`` is also a submodule). The import machinery
    itself never overwrites an existing parent attribute, so the
    alias machinery must not either — the re-export stays
    authoritative and ``from <pkg> import <name>`` keeps working.
    """
    existing = sys.modules.get(fullname)
    if existing is not None and existing is not module:
        sys.modules[fullname] = module
    elif existing is None:
        sys.modules[fullname] = module
    # Keep the parent package attribute consistent for names the
    # parent has not bound yet (``import ralphman.shared`` binds
    # ``ralphman.shared`` from the attribute). Never overwrite an
    # existing binding — it may be a deliberate re-export.
    parent_name, _, child = fullname.rpartition(".")
    parent = sys.modules.get(parent_name)
    if parent is not None and getattr(parent, child, None) is None:
        try:
            setattr(parent, child, module)
        except AttributeError:
            pass
