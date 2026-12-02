"""Build the revised Windows x64 portable and Setup from the previous Qt revision."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory
import zipfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "runtime-lock.json").read_text(encoding="utf-8"))
PORTABLE = "Lyria-v0.6.4-Portable-Windows-x64.zip"
SETUP = "Lyria-v0.6.4-Beta-Setup-x64.exe"
MANIFEST = "base-files.json"
FOOTER = struct.Struct("<16sQQ32s")
MAGIC = b"LYRIA064SETUP\0\0\0"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def check_file(file, pin):
    require(sha(file) == pin, f"Wrong SHA-256 for {file.name}")


def json_bytes(data):
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def inputs(pyav, cli):
    overlay = LOCK["pyav"]["overlay"]
    require(json.loads((pyav / "overlay.json").read_bytes()) == overlay, "PyAV overlay identity")
    changed = {}
    for name, pin in overlay["files"].items():
        changed["v0.6.4/_internal/" + name] = (pyav / name, pin)
    for item in LOCK["cli"]["files"].values():
        name = item["name"]
        changed["v0.6.4/_internal/resources/" + name] = (cli / name, item["sha256"])
    for member, pin in LOCK["distribution_files"].items():
        changed[member] = (HERE / "distribution" / member, pin)
    for path, pin in changed.values():
        check_file(path, pin)
    removed = set(LOCK["remove"]) | {"v0.6.4/_internal/" + n for n in overlay["remove"]}
    return changed, removed


def entry(name):
    info = zipfile.ZipInfo(name, tuple(LOCK["binary_zip_timestamp"]))
    info.create_system = 0
    info.compress_type = zipfile.ZIP_DEFLATED
    info.compress_level = 5
    return info


def portable(original, pyav, cli, result):
    check_file(original, LOCK["base_portable_sha256"])
    changed, removed = inputs(pyav, cli)
    with zipfile.ZipFile(original) as src:
        old = src.read(MANIFEST)
        require(hashlib.sha256(old).hexdigest() == LOCK["base_manifest_sha256"], "Base manifest identity")
        manifest = json.loads(old)
        rows = {r["path"]: r for r in manifest["files"]}
        require(set(src.namelist()) == set(rows) | {MANIFEST} and len(src.infolist()) == len(rows) + 1, "Base archive layout")
        require(removed <= rows.keys(), "Unknown retired component")
        for name in removed:
            del rows[name]
        for name, (path, fingerprint) in changed.items():
            rows[name] = {"path": name, "bytes": path.stat().st_size, "sha256": fingerprint}
        manifest["files"] = [rows[n] for n in sorted(rows)]
        manifest["media_security_revision"] = LOCK["revision"]
        new = json_bytes(manifest)
        with zipfile.ZipFile(result, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as dst:
            for name in sorted(rows):
                stream = changed[name][0].open("rb") if name in changed else src.open(name)
                with stream, dst.open(entry(name), "w") as out:
                    shutil.copyfileobj(stream, out, 1024 * 1024)
            dst.writestr(entry(MANIFEST), new, compress_type=zipfile.ZIP_DEFLATED, compresslevel=5)
    return hashlib.sha256(new).hexdigest(), len(rows) + 1


def setup(original, payload, dest, portable_hash):
    check_file(original, LOCK["base_setup_sha256"])
    with original.open("rb") as stream:
        stream.seek(-FOOTER.size, 2)
        magic, offset, size, pin = FOOTER.unpack(stream.read())
        require(magic == MAGIC and pin.hex() == LOCK["base_portable_sha256"] and
                offset + size + FOOTER.size == original.stat().st_size, "Setup footer identity")
        stream.seek(0)
        stub = stream.read(offset)
        require(hashlib.sha256(stub).hexdigest() == "b359fa78e7962608b2a4e75b0fb128590023a4a59a309a4ef0a8e0977d8ac1b4",
                "Setup stub identity")
    with dest.open("xb") as out, payload.open("rb") as contents:
        out.write(stub)
        shutil.copyfileobj(contents, out, 4 * 1024 * 1024)
        out.write(FOOTER.pack(MAGIC, len(stub), payload.stat().st_size, bytes.fromhex(portable_hash)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base-portable", "base-setup", "pyav-overlay", "cli-runtime", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    names = (PORTABLE, SETUP, "package-identities.json")
    require(all(not (args.output / n).exists() for n in names), "Output already exists")
    with TemporaryDirectory(dir=args.output) as temp:
        work = Path(temp)
        zipfile_path = work / PORTABLE
        mhash, count = portable(args.base_portable, args.pyav_overlay, args.cli_runtime, zipfile_path)
        fingerprint = sha(zipfile_path)
        setup(args.base_setup, zipfile_path, work / SETUP, fingerprint)
        result = {"manifest": mhash, "file_count": count, "artifacts": {
            n: {"bytes": (work / n).stat().st_size, "sha256": sha(work / n)} for n in (PORTABLE, SETUP)}}
        recorded = HERE / "package-identities.json"
        if recorded.exists():
            require(json.loads(recorded.read_bytes()) == result, "Release identity differs")
        (work / names[-1]).write_bytes(json_bytes(result))
        for name in names:
            (work / name).rename(args.output / name)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
