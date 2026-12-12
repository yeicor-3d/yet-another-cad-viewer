import logging
import os
import sys

# Set up logging for this script
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
logging.getLogger("build123d").setLevel(logging.WARNING)  # Too noisy at INFO level

# Pyodide runs on Emscripten, which does not provide every POSIX-only function of
# the `os` module. Some pure-Python dependencies import them unconditionally at
# import time (e.g. platformdirs>=4.14 does `from os import geteuid`, pulled in by
# build123d -> threejs_materials -> platformdirs), which otherwise breaks every
# playground run with an ImportError. There is no real uid/gid in the browser, so
# alias the missing functions to Pyodide's closest equivalents (or 0 as a last
# resort) to keep those imports working.
if sys.platform == "emscripten":
    for _name, _fallback in (("geteuid", "getuid"), ("getegid", "getgid")):
        if not hasattr(os, _name):
            setattr(os, _name, getattr(os, _fallback, lambda: 0))

import micropip

# Fetch and run the upstream OCP.wasm bootstrap for build123d and its dependencies.
# This ensures we automatically stay up-to-date with the upstream bootstrap logic.
from pyodide.http import pyfetch

response = await pyfetch(
    "https://raw.githubusercontent.com/yeicor/OCP.wasm/master/build123d/bootstrap.py"
)
bootstrap_code = await response.string()
exec(bootstrap_code)

# Get the build123d version from the global scope (set by the caller)
# Default to "stable" if not provided
build123d_version = globals().get("_pg_build123d_version", "stable")

# Get the debug flag from the global scope (set by the caller)
# Default to False if not provided
debug = globals().get("_pg_debug", False)

# Get the constraints from the global scope (set by the caller)
# Default to None if not provided
constraints = globals().get("_pg_constraints", None)

# Get the local yacv_server wheel URL from the global scope (set by the caller)
# Default to None if not provided (will install from PyPI instead)
yacv_wheel_url = globals().get("_pg_yacv_wheel_url", None)


async def mocked_hook():
    # Install the yacv_server package, which is the main server for the OCP.wasm playground.
    if yacv_wheel_url:
        # Install from a local wheel URL (used during development/testing)
        logger.info("Installing yacv_server from local wheel: %s", yacv_wheel_url)
        await micropip.install(
            yacv_wheel_url,
            pre=True,
            reinstall=True,
            constraints=constraints.split("\n") if constraints else None,
        )
    else:
        await micropip.install(
            "yacv_server",
            pre=True,
            reinstall=True,
            constraints=constraints.split("\n") if constraints else None,
        )

    import importlib.util

    if (
        importlib.util.find_spec("nanocct") is not None
        and importlib.util.find_spec("OCP") is None
    ):
        # build123d dev uses nanocct, whose OCCT 8 FindFont returns a
        # (font, aspect) tuple that font-fetcher's OCP hook predates. Register
        # the DejaVu faces shipped with matplotlib and the usual aliases
        # instead, the same way OCP.wasm's test bootstrap does.
        await micropip.install(
            "matplotlib",
            pre=True,
            reinstall=True,
            constraints=constraints.split("\n") if constraints else None,
        )

        from pathlib import Path

        # import_module rather than an import statement: Pyodide preloads the
        # packages it finds in this script, and matplotlib is only needed for
        # build123d dev.
        matplotlib = importlib.import_module("matplotlib")
        from nanocct.Font import (
            Font_FA_Bold,
            Font_FA_BoldItalic,
            Font_FA_Italic,
            Font_FA_Regular,
            Font_FontMgr,
            Font_SystemFont,
        )
        from nanocct.TCollection import TCollection_AsciiString

        font_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        dejavu = Font_SystemFont(TCollection_AsciiString("DejaVu Sans"))

        for aspect, filename in (
            (Font_FA_Regular, "DejaVuSans.ttf"),
            (Font_FA_Bold, "DejaVuSans-Bold.ttf"),
            (Font_FA_Italic, "DejaVuSans-Oblique.ttf"),
            (Font_FA_BoldItalic, "DejaVuSans-BoldOblique.ttf"),
        ):
            dejavu.SetFontPath(
                aspect,
                TCollection_AsciiString(str(font_dir / filename)),
            )

        manager = Font_FontMgr.GetInstance_s()
        manager.RegisterFont(dejavu, True)

        for alias in (
            "Arial",
            "build123d",
            "Source Sans 3",
            "Source Sans 3 Black",
            "FreeSerif",
        ):
            manager.AddFontAlias(
                TCollection_AsciiString(alias),
                TCollection_AsciiString("DejaVu Sans"),
            )
    else:
        # Preinstall the font-fetcher package and install its hook to automatically download any requested font.
        await micropip.install(
            "font-fetcher",
            pre=True,
            reinstall=True,
            constraints=constraints.split("\n") if constraints else None,
        )

        from font_fetcher.ocp import install_ocp_font_hook

        install_ocp_font_hook()


await bootstrap(
    build123d_version,
    debug=debug,
    constraints=constraints.split("\n") if constraints else None,
    mocked_hook=mocked_hook,
)

# Preimport the yacv_server package to ensure it is available in the global scope, and mock the ocp_vscode package.
from yacv_server import *

micropip.add_mock_package(
    "ocp-vscode",
    "3.4.0",
    modules={"ocp_vscode": "from yacv_server import *; show_object = show"},
)
show_object = show

# build123d's dev examples now use the standalone `ocp_viewer` package instead
# of `ocp_vscode` (see build123d/build123d commit "Make OCP Viewer the viewer the
# docs and examples use"). The playground already has its own viewer, so mock
# that package too and route its helpers to yacv_server.
micropip.add_mock_package(
    "ocp-viewer",
    "0.0.0",
    modules={"ocp_viewer": "from yacv_server import show, show_all\nshow_object = show"},
)
