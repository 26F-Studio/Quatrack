#!/usr/bin/env python3
"""Build the Quatrack Web version with a pinned love.js (LÖVE 11.5) compatibility runtime.

Run from the repository root:
python3 .github/build/web/build_web.py --out build --icon .github/build/linux/dev/icon.png
Serve the output directory as static files; open the page to check the game.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile

# Same runtime and browser bridge revisions as the Techmino and Techmino Galaxy Web builds.
LOVEJS_REVISION = "c4f04e185033a7c9fbefa9be3bec88c41a90421b"
LOVEJS_ARCHIVE_SHA256 = "b43129684aa1fb7b633064c37882d25a7809e5e3c4d0d938885bf395d24e7d13"
LOVEJS_COMPAT_WASM_SHA256 = "8e955d3ca1db20c2c3509313c0093cf81826fc391f509194f85562ac57c601fa"
LOVEJS_FILES = (
    "package.json", "package-lock.json", "index.js", "src/game.js",
    "src/compat/index.html", "src/compat/love.js", "src/compat/love.wasm",
    "src/compat/theme/bg.png", "src/compat/theme/love.css",
)
BRIDGE_REVISION = "ee8a91fa971d928dcb32f8d4d9b7e04f10e3976c"
BUILD_LIST = ("assets", "Zenitha", "conf.lua", "main.lua", "version.lua")


def fail(message):
    raise SystemExit("::error::" + message)


def download(url, limit):
    with urllib.request.urlopen(url, timeout=60) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        fail(f"Download exceeds its size bound: {url}")
    return content


def prepare_lovejs(staging):
    content = download(f"https://github.com/Davidobot/love.js/archive/{LOVEJS_REVISION}.tar.gz", 8 * 1024 * 1024)
    if hashlib.sha256(content).hexdigest() != LOVEJS_ARCHIVE_SHA256:
        fail("The pinned love.js archive fails SHA-256 verification")
    archive_path = staging / "lovejs.tar.gz"
    archive_path.write_bytes(content)
    runtime = staging / "lovejs"
    with tarfile.open(archive_path, "r:gz") as archive:
        # Extract only the packager, its dependency lock and the compatibility runtime.
        for relative in LOVEJS_FILES:
            member = archive.getmember(f"love.js-{LOVEJS_REVISION}/{relative}")
            if not member.isfile():
                fail(f"The pinned love.js source is not a regular file: {relative}")
            destination = runtime / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)
    if hashlib.sha256((runtime / "src/compat/love.wasm").read_bytes()).hexdigest() != LOVEJS_COMPAT_WASM_SHA256:
        fail("The pinned compatibility runtime is not the verified LÖVE 11.5 artifact")
    subprocess.run(["npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=runtime, check=True)
    return runtime / "index.js"


def patch_fullscreen(runtime):
    js = runtime.read_text(encoding="utf-8")
    # SDL handles queued key events outside Emscripten's DOM event callback, so
    # accept the browser's still-valid user activation for the fullscreen request.
    gate = "JSEvents.canPerformEventHandlerRequests();if(!canPerformRequests){if(strategy.deferUntilInEventHandler)"
    active_gate = gate.replace("();", "()||!!(navigator.userActivation&&navigator.userActivation.isActive);", 1)
    # Restore the windowed canvas if the browser rejects the request.
    dispatch = (
        "function _JSEvents_requestFullscreen(target,strategy){"
        "if(strategy.scaleMode!=0||strategy.canvasResolutionScaleMode!=0){_JSEvents_resizeCanvasForFullscreen(target,strategy)}"
        "if(target.requestFullscreen){target.requestFullscreen()}"
    )
    guarded_dispatch = (
        "var pendingFullscreenEntry=null;"
        "function _JSEvents_requestFullscreen(target,strategy){"
        "if(target.requestFullscreen){"
        "if(pendingFullscreenEntry){pendingFullscreenEntry.cancelled=false;return 0}"
        "if(document.fullscreenElement===target)return 0}"
        "var restore;if(strategy.scaleMode!=0||strategy.canvasResolutionScaleMode!=0)"
        "{restore=_JSEvents_resizeCanvasForFullscreen(target,strategy)}"
        "if(target.requestFullscreen){var entry={cancelled:false};pendingFullscreenEntry=entry;"
        "target.requestFullscreen().then(function(){pendingFullscreenEntry=null;"
        "if(entry.cancelled&&document.fullscreenElement===target)return document.exitFullscreen()}"
        ",function(){pendingFullscreenEntry=null;if(restore)restore()})}"
    )
    # Leaving before the request settles cancels it instead of recording the
    # fullscreen size as the windowed size.
    exit_gate = "JSEvents.removeDeferredCalls(_JSEvents_requestFullscreen);var d=specialHTMLTargets[1];"
    guarded_exit = exit_gate.replace(
        "var d=", "if(pendingFullscreenEntry){pendingFullscreenEntry.cancelled=true;return 0}var d=", 1
    )
    if any(js.count(fragment) != 1 for fragment in (gate, dispatch, exit_gate)):
        fail("The pinned love.js fullscreen hooks have changed")
    runtime.write_text(
        js.replace(gate, active_gate).replace(dispatch, guarded_dispatch).replace(exit_gate, guarded_exit),
        encoding="utf-8",
    )


def patch_page(index, icon):
    html = index.read_text(encoding="utf-8")
    head = '<script src="consolewrapper.js"></script>\n<script src="webdb.js"></script>\n'
    if icon:
        head += '<link rel="icon" type="image/png" href="favicon.png">\n'
    # Leaving fullscreen restores the size of the first <canvas> in the page, so
    # the game canvas must come before the 800x600 loading canvas.
    loading_canvas = '<canvas id="loadingCanvas" oncontextmenu="event.preventDefault()" width="800" height="600"></canvas>'
    game_canvas = '<canvas id="canvas" oncontextmenu="event.preventDefault()"></canvas>'
    template_canvases = loading_canvas + "\n        " + game_canvas
    if "</head>" not in html or html.count(template_canvases) != 1:
        fail("The pinned love.js page template has changed")
    html = html.replace("</head>", head + "</head>", 1)
    html = html.replace(template_canvases, game_canvas + "\n        " + loading_canvas)
    index.write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--memory", type=int, default=268435456, help="WebAssembly heap size in bytes")
    parser.add_argument("--icon", type=Path, help="PNG page icon")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    output = args.out.resolve()
    if not shutil.which("npm") or not shutil.which("node"):
        fail("Node.js and npm are required for the love.js packager")
    if output.exists():
        fail(f"Refusing to overwrite an existing output directory: {output}")
    for relative in BUILD_LIST:
        if not (root / relative).exists():
            fail(f"Missing game source: {relative}")
    with tempfile.TemporaryDirectory(prefix="quatrack-web-") as staging:
        staging = Path(staging)
        package = staging / "core.love"
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for relative in BUILD_LIST:
                source = root / relative
                if source.is_dir():
                    for path in sorted(source.rglob("*")):
                        if path.is_file() and ".git" not in path.relative_to(root).parts:
                            archive.write(path, path.relative_to(root).as_posix())
                else:
                    archive.write(source, relative)
        packager = prepare_lovejs(staging)
        subprocess.run(
            ["node", str(packager), str(package), str(output), "-t", "Quatrack", "-m", str(args.memory), "-c"],
            cwd=packager.parent, check=True,
        )
    for name in ("index.html", "love.wasm", "love.js", "game.js", "game.data"):
        if not (output / name).is_file():
            fail(f"The love.js packager did not produce {name}")
    for name in ("consolewrapper.js", "webdb.js", "globalizeFS.js"):
        content = download(f"https://raw.githubusercontent.com/MrcSnm/Love.js-Api-Player/{BRIDGE_REVISION}/{name}", 1024 * 1024)
        (output / ("globalizeFS.cjs" if name == "globalizeFS.js" else name)).write_bytes(content)
    subprocess.run(["node", "globalizeFS.cjs"], cwd=output, check=True)
    (output / "globalizeFS.cjs").unlink()
    patch_fullscreen(output / "love.js")
    if args.icon:
        shutil.copyfile(args.icon, output / "favicon.png")
    patch_page(output / "index.html", args.icon)
    print(f"-- Quatrack Web build: {output / 'index.html'} ({(output / 'game.data').stat().st_size} bytes of game data)")


if __name__ == "__main__":
    main()
