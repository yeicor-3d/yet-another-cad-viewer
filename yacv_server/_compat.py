"""Import the OCCT Python binding under the ``OCP`` name.

YACV supports build123d releases, which use cadquery-ocp (``OCP``), and the
build123d dev branch, which uses nanocct. Both bindings expose the same OCCT
classes under the same submodule names, so this module aliases the binding
that build123d actually loaded to ``OCP``: the rest of yacv_server keeps
importing ``OCP.*`` unchanged.

The binding is detected from a shape built by build123d itself instead of from
``importlib.util.find_spec``: when both bindings happen to be installed, the
shapes must be compared with the classes of the binding build123d produces.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import io
import sys
from typing import Any

import build123d  # noqa: F401  (loads the OCCT binding build123d is built against)

_MODULE_ATTRS = frozenset(
    {
        "__name__",
        "__loader__",
        "__package__",
        "__spec__",
        "__file__",
        "__cached__",
        "__builtins__",
    }
)


class _NanocctAliasLoader(importlib.abc.Loader):
    """Populate an ``OCP.x`` module with the contents of ``nanocct.x``."""

    def __init__(self, source_name: str) -> None:
        self._source_name = source_name

    def create_module(self, spec):
        return None

    def exec_module(self, module) -> None:
        source = importlib.import_module(self._source_name)
        module.__dict__.update(
            (name, value)
            for name, value in source.__dict__.items()
            if name not in _MODULE_ATTRS
        )
        if hasattr(source, "__path__"):
            module.__path__ = source.__path__  # type: ignore[attr-defined]


class _CollectionsLoader(importlib.abc.Loader):
    """Provide the ``OCP.collections`` aliases over nanocct templates."""

    def create_module(self, spec):
        return None

    def exec_module(self, module) -> None:
        from nanocct.NCollection import NCollection_IndexedMap
        from nanocct.TopoDS import TopoDS_Shape
        from nanocct.TopTools import TopTools_ShapeMapHasher

        # OCCT 8 replaced the TopTools_* typedefs with concrete NCollection
        # instantiations; OCP >= 8 exposes them under OCP.collections.
        module.IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher = (
            NCollection_IndexedMap[TopoDS_Shape, TopTools_ShapeMapHasher]
        )


class _NanocctAliasFinder(importlib.abc.MetaPathFinder):
    """Serve ``OCP.<submodule>`` from ``nanocct.<submodule>``."""

    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith("OCP."):
            return None
        if fullname == "OCP.collections":
            return importlib.util.spec_from_loader(fullname, _CollectionsLoader())
        source_name = "nanocct." + fullname[len("OCP.") :]
        try:
            if importlib.util.find_spec(source_name) is None:
                return None
        except (ImportError, AttributeError, ValueError):
            return None
        return importlib.util.spec_from_loader(
            fullname, _NanocctAliasLoader(source_name)
        )


def _active_binding() -> str:
    """Return the top-level module name of the binding build123d loaded."""
    from build123d import Vertex

    return type(Vertex(0, 0, 0).wrapped).__module__.partition(".")[0]


if _active_binding() == "nanocct":
    import nanocct

    # Drop any OCP modules imported before build123d selected nanocct: keeping
    # them would mix shapes from the two bindings in isinstance checks.
    for _name in [
        name
        for name in sys.modules
        if name == "OCP" or name.startswith("OCP.")
    ]:
        del sys.modules[_name]

    sys.modules["OCP"] = nanocct
    sys.meta_path.insert(0, _NanocctAliasFinder())


def dump_json(obj: Any) -> bytes:
    """Return the JSON serialization of an OCCT object as bytes.

    OCCT 8, and therefore nanocct, return the JSON text from ``DumpJson``;
    older bindings write it to the stream passed as the first argument.
    """
    try:
        data = obj.DumpJson()
    except TypeError:
        stream = io.BytesIO()
        obj.DumpJson(stream)
        data = stream.getvalue()
    if isinstance(data, bytes):
        return data
    if isinstance(data, str):
        return data.encode()
    # OCP may wrap the result in a TCollection_AsciiString.
    return data.ToCString().encode()
