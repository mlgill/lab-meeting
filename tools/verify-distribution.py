# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check that both distributions preserve the complete plugin and its native install routes."""

import argparse
import json
import re
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    # pyproject.toml takes the package version from the Codex manifest at build time.
    version = json.loads((root / "plugins/lab-meeting/.codex-plugin/plugin.json").read_text())["version"]
    if args.tag is not None and (
        not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", args.tag) or args.tag != f"v{version}"
    ):
        raise SystemExit("Release tag must match the stable package version")
    for host in ("claude", "antigravity"):
        manifest = root / f"plugins/lab-meeting/.{host}-plugin/plugin.json"
        if json.loads(manifest.read_text())["version"] != version:
            raise SystemExit(f"Plugin version mismatch: {host}")

    payload = {}
    for name in ("plugins", ".agents", ".claude-plugin", "docs", "tools"):
        for path in (root / name).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store":
                payload[path.relative_to(root).as_posix()] = path.read_bytes()
    for name in ("README.md", "CHANGELOG.md", "LICENSE", "ruff.toml"):
        payload[name] = (root / name).read_bytes()
    (wheel,) = args.directory.glob("*.whl")
    (source,) = args.directory.glob("*.tar.gz")
    modules = ("__init__.py", "eval.py", "comparison.py")
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        (metadata,) = (name for name in names if name.endswith(".dist-info/METADATA"))
        wheel_info = BytesParser().parsebytes(archive.read(metadata))
        expected = {f"lab_meeting/{name}" for name in payload} | {f"lab_meeting/{name}" for name in modules}
        actual = {name for name in names if ".dist-info/" not in name}
        if actual != expected:
            raise SystemExit(f"Wheel files differ: missing={expected - actual}, extra={actual - expected}")
        for name in modules:
            if archive.read(f"lab_meeting/{name}") != (root / "src/lab_meeting" / name).read_bytes():
                raise SystemExit(f"Wheel module differs: {name}")
        for name, content in payload.items():
            if archive.read(f"lab_meeting/{name}") != content:
                raise SystemExit(f"Wheel content differs: {name}")
        if any(name.endswith("/entry_points.txt") for name in names):
            raise SystemExit("Unexpected Python entry points")
    with tarfile.open(source) as archive:
        prefix = f"lab_meeting-{version}/"
        source_info = BytesParser().parsebytes(archive.extractfile(prefix + "PKG-INFO").read())
        source_payload = payload | {
            name: (root / name).read_bytes()
            for name in ("pyproject.toml", *(f"src/lab_meeting/{name}" for name in modules), ".gitignore")
        }
        expected = {prefix + name for name in source_payload} | {prefix + "PKG-INFO"}
        actual = {member.name for member in archive if member.isfile()}
        if actual != expected or any(not member.isfile() for member in archive):
            raise SystemExit(f"Source files differ: missing={expected - actual}, extra={actual - expected}")
        for name, content in source_payload.items():
            if archive.extractfile(prefix + name).read() != content:
                raise SystemExit(f"Source distribution content differs: {name}")
    lock = (root / "tools/eval/analyzers/requirements.txt").read_text()
    pins = re.findall(r"^([a-z0-9-]+==[0-9.]+) ", lock, re.MULTILINE)
    if not pins:
        raise SystemExit("Empty eval dependency lock")
    expected_deps = sorted(f"{pin}; extra == 'eval'" for pin in pins)
    constraints = (root / "tools/eval/analyzers/mutation-py311.txt").read_text().splitlines()
    audit = [line for line in constraints if line.startswith(("mutmut==", "pytest=="))]
    if len(audit) != 2:
        raise SystemExit("Missing pinned mutation tools")
    expected_deps = sorted(expected_deps + [f"{pin}; extra == 'mutation'" for pin in audit])
    for info in (wheel_info, source_info):
        if (
            info.get_all("Provides-Extra") != ["eval", "mutation"]
            or sorted(info.get_all("Requires-Dist", [])) != expected_deps
        ):
            raise SystemExit("Expected only the pinned evaluation and mutation dependencies")
        if info["Name"] != "lab-meeting" or info["Version"] != version:
            raise SystemExit("Unexpected distribution metadata or dependencies")
        if info["License-Expression"] != "LicenseRef-Apache-2.0-Commons-Clause-1.0":
            raise SystemExit("Unexpected distribution license")
        if set(info.get_all("License-File", [])) != {
            "LICENSE",
            "plugins/lab-meeting/LICENSE",
            "plugins/lab-meeting/THIRD_PARTY_NOTICES.md",
        }:
            raise SystemExit("Missing distribution license or credit metadata")
    print(f"Verified lab-meeting {version}: {len(payload)} preserved files in wheel and source distribution")


if __name__ == "__main__":
    main()
