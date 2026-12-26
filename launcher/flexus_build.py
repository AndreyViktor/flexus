"""PEP 517 backend that packages the flexus command with the whole commit of the checkout.

The Runner reads instructions, catalog and versions through Git, so the package carries the commit and not only its
code. Only the standard library is used: nothing is downloaded to build.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DATA = "flexus_data"


def _git(*args: str, data: bytes | None = None) -> bytes:
    result = subprocess.run(["git", *args], cwd=ROOT, input=data, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def _show(commit: str, path: str) -> str:
    return _git("show", f"{commit}:{path}").decode("utf-8")


def get_requires_for_build_wheel(config_settings=None) -> list:
    return []


def build_wheel(wheel_directory: str, config_settings=None, metadata_directory=None) -> str:
    # Untracked files stay out of the package, and installers leave their own marks in a clone.
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        raise RuntimeError(f"{ROOT} contém alterações locais. O pacote leva só um commit.")
    commit = _git("rev-parse", "HEAD").decode().strip()
    version = _show(commit, "VERSION").strip()
    objects = _git("rev-list", "--objects", "--no-walk", commit)
    pack = _git("pack-objects", "--stdout", "-q",
                data=b"".join(line.split()[0] + b"\n" for line in objects.splitlines()))
    requirements = [line.strip() for line in _show(commit, "requirements-config.txt").splitlines()
                    if line.strip() and not line.startswith("#")]
    info = f"flexus-{version}.dist-info"
    metadata = ["Metadata-Version: 2.1", "Name: flexus", f"Version: {version}", "Requires-Python: >=3.9",
                *(f"Requires-Dist: {line}" for line in requirements)]
    files = {
        "flexus_launcher.py": _git("show", f"{commit}:launcher/flexus_launcher.py"),
        f"{DATA}/pack": pack,
        f"{DATA}/release.json": json.dumps({"commit": commit, "version": version}).encode(),
        f"{info}/METADATA": ("\n".join(metadata) + "\n").encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: flexus\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/entry_points.txt": b"[console_scripts]\nflexus = flexus_launcher:main\n",
    }
    record = io.StringIO()
    for name, content in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
        record.write(f"{name},sha256={digest},{len(content)}\n")
    files[f"{info}/RECORD"] = (record.getvalue() + f"{info}/RECORD,,\n").encode()
    filename = f"flexus-{version}-py3-none-any.whl"
    with zipfile.ZipFile(Path(wheel_directory) / filename, "w", zipfile.ZIP_DEFLATED) as wheel:
        for name, content in files.items():
            wheel.writestr(name, content)
    return filename


if __name__ == "__main__":
    print(build_wheel(sys.argv[1]))
