"""Download the pinned browser runtime and Excel libraries; no user files are involved.

Run once after checkout, and during the Docker build. All browser dependencies
are then served by this app, with no CDN or package registry calls at runtime.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import urllib.request

VERSION = "314.0.7"
BASE = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "app" / "static" / "vendor" / "pyodide" / VERSION
PURE_PACKAGES = {
    "openpyxl": "3.1.5",
    "et-xmlfile": "2.0.0",
    "xlrd": "2.0.2",
    "olefile": "0.47",
    "msoffcrypto-tool": "5.4.2",
}


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "privacy-filter-runtime-builder"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def save(name: str, url: str, digest: str | None = None) -> None:
    target = DEST / name
    if target.is_file() and (digest is None or hashlib.sha256(target.read_bytes()).hexdigest() == digest):
        return
    data = fetch(url)
    if digest and hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError(f"Checksum mismatch: {name}")
    target.write_bytes(data)
    print(f"Downloaded {name} ({len(data):,} bytes)", flush=True)


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    save("pyodide-lock.json", BASE + "pyodide-lock.json")
    lock = json.loads((DEST / "pyodide-lock.json").read_text())
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip"):
        save(name, BASE + name)

    needed: set[str] = set()

    def include(name: str) -> None:
        if name in needed:
            return
        needed.add(name)
        for dep in lock["packages"][name].get("depends", []):
            include(dep)

    include("cryptography")
    for name in sorted(needed):
        package = lock["packages"][name]
        save(package["file_name"], BASE + package["file_name"], package["sha256"])

    wheels = []
    for name, version in PURE_PACKAGES.items():
        metadata = json.loads(fetch(f"https://pypi.org/pypi/{name}/{version}/json"))
        wheel = next(item for item in metadata["urls"]
                     if item["filename"].endswith("none-any.whl"))
        save(wheel["filename"], wheel["url"], wheel["digests"]["sha256"])
        wheels.append(wheel["filename"])
    (DEST / "excel-wheels.json").write_text(json.dumps(wheels, indent=2) + "\n")
    print(f"Browser runtime ready: {DEST.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    main()
