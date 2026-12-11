"""Bundle the chapter app and pinned Python runtime for the static Pages site."""
import hashlib
import io
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
CDN = "https://cdn.jsdelivr.net/pyodide/v0.29.3/full/"
CORE = {
    "pyodide.js": "718d40f1c015dd25ec724cc8fc4e2325d6a45a92ae225121ff6953f224a16f72",
    "pyodide-lock.json": "3256ffc76388de0e37f4b34d42ab484268d1afc675179ff97b2a5bb14f84ccac",
    "pyodide.asm.js": "1263f02b5b26099b96112378156f242dd98b39a8201ba7765e5fe3d455c5ce91",
    "pyodide.asm.wasm": "e2f4ee75b325e35eb31bfb8c613d4dd5098f5502c156a97847686875b5025480",
    "python_stdlib.zip": "4298b6ee445cb724c3973437da47789752b9e6ff4e26619026b283ec801fc46b",
}
RUNTIME_LICENSES = {
    "Pyodide-LICENSE.txt": (
        "https://raw.githubusercontent.com/pyodide/pyodide/0.29.3/LICENSE",
        "1f256ecad192880510e84ad60474eab7589218784b9a50bc7ceee34c2b91f1d5",
    ),
    "CPython-LICENSE.txt": (
        "https://raw.githubusercontent.com/python/cpython/v3.13.2/LICENSE",
        "78b12c3a81360b357002334f0e70ea0e92eebf7a9b358805c03c48484945f3bb",
    ),
}
WHEELS = {
    "flask": ("3.1.3", "f4bcbefc124291925f1a26446da31a5178f9483862233b23c0c96a20701f670c"),
    "waitress": ("3.0.2", "c56d67fd6e87c2ee598b76abdd4e96cfad1f24cacdea5078d382b1f9d7b5ed2e"),
    "werkzeug": ("3.1.9", "6392e50c78460ba618e5b21f08a71f59c99ce99cdc6cf6e3dd7e6ccca8754fab"),
    "jinja2": ("3.1.6", "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67"),
    "itsdangerous": ("2.2.0", "c6242fc49e35958c8b15141343aa660db5fc54d4f13a1db01a3f5891b98700ef"),
    "blinker": ("1.9.0", "ba0efaa9080b619ff2f3459d1d500c57bddea4a6b424b60a91141db6fd2f08bc"),
    "click": ("8.5.1", "8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37"),
    "qrcode": ("8.2", "16e64e0716c14960108e85d853062c9e8bba5ca8252c0b4d0231b9df4060ff4f"),
}
APP_FILES = (
    "app.py", "seed_demo.py", "officers.py", "transitions.py", "chapter_minutes.py",
    "chapter_progress.py", "chapter_ballots.py", "chapter_dues.py", "chapter_board.py",
    "chapter_requests.py", "attendance_policy.py", "bylaw_agenda.py", "chapter_settings.py",
    "chapter_roster.py", "chapter_qr.py", "chapter_community.py",
)


def download(url, digest):
    with urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA256 for {url}")
    return data


def fetch_wheel(package):
    name, (version, digest) = package
    with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as response:
        files = json.load(response)["urls"]
    wheel = next(f for f in files if f["filename"].endswith("none-any.whl"))
    return download(wheel["url"], digest)


def build(destination):
    runtime = destination / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "pages" / "engine.js", destination / "engine.js")

    def save(item):
        name, digest = item
        file = runtime / name
        if not file.exists() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            file.write_bytes(download(CDN + name, digest))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, CORE.items()))
        for name, (url, digest) in RUNTIME_LICENSES.items():
            (runtime / name).write_bytes(download(url, digest))
        lock = json.loads((runtime / "pyodide-lock.json").read_bytes())["packages"]
        needed = {}

        def include(name):
            pkg = lock[name]
            if pkg["file_name"] not in needed:
                needed[pkg["file_name"]] = pkg["sha256"]
                for dep in pkg["depends"]:
                    include(dep)

        for name in ("sqlite3", "markupsafe", "tzdata", "ssl", "hashlib"):
            include(name)
        list(pool.map(save, needed.items()))

        with ZipFile(runtime / "application.zip", "w", compression=ZIP_DEFLATED) as archive:
            for name in APP_FILES:
                archive.write(ROOT / name, f"hub/{name}")
            for template in sorted((ROOT / "templates").glob("*.html")):
                archive.write(template, f"hub/templates/{template.name}")
            for content in pool.map(fetch_wheel, WHEELS.items()):
                with ZipFile(io.BytesIO(content)) as wheel:
                    for name in wheel.namelist():
                        if not name.endswith("/"):
                            archive.writestr(f"vendor/{name}", wheel.read(name))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
