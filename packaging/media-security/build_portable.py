"""Rebuild the portable archive and its Setup from identity-checked inputs."""
import argparse
import json
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory
import zipfile

from release_inputs import (
    APPLICATION, HERE, LOCK, MANIFEST, PORTABLE, SETUP, check_bytes, check_file,
    digest, require, write_member,
)

FOOTER = struct.Struct("<16sQQ32s")
MAGIC = b"LYRIA064SETUP\0\0\0"


def replacement_files(wheel):
    check_file(wheel, LOCK["qt"]["wheel"]["sha256"])
    result = {}
    with zipfile.ZipFile(wheel) as source:
        for name, info in LOCK["qt"]["files"].items():
            member = info["member"]
            result["v0.6.4/_internal/" + member] = check_bytes(source.read(member), info["sha256"], name)
    for name, pin in LOCK["notice_files"].items():
        result["v0.6.4/licenses/media-security/" + name] = check_bytes((HERE / "notices" / name).read_bytes(), pin, name)
    return result


def portable(original, replacements, output):
    base = LOCK["baseline"]
    check_file(original, base["portable"])
    with zipfile.ZipFile(original) as source:
        raw = check_bytes(source.read(MANIFEST), base["manifest"], MANIFEST)
        manifest = json.loads(raw)
        rows = {row["path"]: row for row in manifest["files"]}
        require(len(rows) == len(manifest["files"]), "Duplicate manifest path")
        require(set(source.namelist()) == set(rows) | {MANIFEST} and len(source.namelist()) == len(rows) + 1, "Unexpected portable layout")
        require(rows[APPLICATION]["sha256"] == base["application"], "Application identity")
        for key, data in replacements.items():
            rows[key] = {"path": key, "bytes": len(data), "sha256": digest(data)}
        manifest["files"] = [rows[key] for key in sorted(rows)]
        manifest["media_security_revision"] = "2026-12-02-qt-ffmpeg-7.1.5"
        updated = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        check_bytes(updated, LOCK["target"]["manifest"], MANIFEST)
        with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as target:
            for entry in source.infolist():
                if entry.filename == MANIFEST or entry.filename in replacements:
                    continue
                with source.open(entry) as src, target.open(entry.filename, "w") as dest:
                    shutil.copyfileobj(src, dest, 1024 * 1024)
            stamp = LOCK["zip_writer"]["portable_changed_members"]
            for key, data in sorted(replacements.items()):
                write_member(target, key, data, stamp, 5)
            write_member(target, MANIFEST, updated, stamp, 5)
    return check_file(output, LOCK["target"]["artifacts"][PORTABLE]["sha256"])


def setup(original, payload, payload_hash, output):
    check_file(original, LOCK["baseline"]["setup"])
    with original.open("rb") as source:
        source.seek(-FOOTER.size, 2)
        magic, offset, size, old_hash = FOOTER.unpack(source.read())
        require(magic == MAGIC and old_hash.hex() == LOCK["baseline"]["portable"] and
                offset + size + FOOTER.size == original.stat().st_size, "Invalid baseline Setup footer")
        source.seek(0)
        stub = check_bytes(source.read(offset), LOCK["baseline"]["setup_stub"], "SetupStub")
    with output.open("xb") as dest, payload.open("rb") as src:
        dest.write(stub)
        shutil.copyfileobj(src, dest, 4 * 1024 * 1024)
        dest.write(FOOTER.pack(MAGIC, len(stub), payload.stat().st_size, bytes.fromhex(payload_hash)))
    check_file(output, LOCK["target"]["artifacts"][SETUP]["sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base-portable", "base-setup", "qt-wheel", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    outputs = (PORTABLE, SETUP)
    require(all(not (args.output / name).exists() for name in outputs), "Output already exists")
    with TemporaryDirectory(dir=args.output) as work:
        root = Path(work)
        sha = portable(args.base_portable, replacement_files(args.qt_wheel), root / PORTABLE)
        setup(args.base_setup, root / PORTABLE, sha, root / SETUP)
        for name in outputs:
            (root / name).rename(args.output / name)
            print(LOCK["target"]["artifacts"][name]["sha256"], name)


if __name__ == "__main__":
    main()
