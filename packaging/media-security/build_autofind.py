"""Build the offline, manifest-verified universal update from the four original Setups."""
import argparse
from pathlib import Path, PurePosixPath
import json
import re
from tempfile import TemporaryDirectory
import zipfile

from managed_image import compile_image, restore_identity
from release_inputs import (
    APPLICATION, DELTA, HERE, LOCK, MANIFEST, PORTABLE, SETUP,
    check_bytes, check_file, digest, require, write_member,
)

TRAILER = b"LYRIA-DELTA-1.0!"


def normalized(key, version):
    prefix = "v" + version + "/"
    return "v0.6.4/" + key[len(prefix):] if key.startswith(prefix) else key


def manifest(archive, version, fingerprint):
    raw = check_bytes(archive.read(MANIFEST), fingerprint, MANIFEST)
    result = {}
    names = set()
    for row in json.loads(raw)["files"]:
        key = normalized(row["path"], version)
        path = PurePosixPath(key)
        require(path.as_posix() == key and not path.is_absolute() and all(
            p not in (".", "..", "") and not re.search(r'[:\\\t\r\n*?"<>|]', p)
            and not p.endswith((".", " ")) for p in path.parts), "Invalid manifest path")
        require(key.casefold() not in names, "Duplicate path")
        names.add(key.casefold())
        require(row["bytes"] >= 0 and re.fullmatch("[0-9a-f]{64}", row["sha256"]), "Invalid manifest record")
        result[key] = (row["bytes"], row["sha256"])
    return result, raw


def record(kind, key, value):
    return "\t".join((kind, key, str(value[0]), value[1]))


def build_bundle(payload, baselines, public, output, settings=None):
    settings = LOCK if settings is None else settings
    lock = settings["target"]
    with zipfile.ZipFile(payload) as archive:
        target, raw = manifest(archive, "0.6.4", lock["manifest"])
        require(target[APPLICATION][1] == LOCK["baseline"]["application"], "Target application")
        target[MANIFEST] = (len(raw), lock["manifest"])
        require(len(target) == lock["file_count"], "Target file count")
        rows = ["LYRIA/1", *(record("T", k, target[k]) for k in sorted(target))]
        needed = set()
        for version, identity in LOCK["autofind"]["baselines"].items():
            setup = baselines[version]
            check_file(setup, identity["setup"])
            with zipfile.ZipFile(setup) as previous:
                old, _ = manifest(previous, version, identity["manifest"])
                check_bytes(previous.read(f"v{version}/Lyria.exe"), identity["application"], "Old application")
            rows.append("\t".join(("B", version, identity["manifest"], identity["application"])))
            rows.extend("D\t" + k for k in sorted(target.keys() - old.keys()))
            rows.extend(record("O", k, old[k]) for k in sorted(old) if target.get(k) != old[k])
            needed.update({h for _, h in target.values()} - {h for _, h in old.values()})
        check_file(public, LOCK["autofind"]["public_034_setup"])
        with zipfile.ZipFile(public) as pub, zipfile.ZipFile(baselines["0.3.4"]) as original:
            public_files = {i.filename for i in pub.infolist() if not i.is_dir()}
            old_files = {i.filename for i in original.infolist() if not i.is_dir()}
            extras = sorted(public_files - old_files)
            require(len(extras) == 23 and old_files <= public_files, "Public 0.3.4 layout")
            check_bytes(pub.read(MANIFEST), LOCK["autofind"]["baselines"]["0.3.4"]["manifest"], MANIFEST)
            for key in extras:
                data = pub.read(key)
                rows.append(record("P", normalized(key, "0.3.4"), (len(data), digest(data))))
        rows.extend("Z\t" + h for h in sorted(needed))
        by_hash = {h: key for key, (_, h) in target.items()}
        stamps = settings["zip_writer"]["autofind_timestamps"]
        def stamp(index):
            return next(value for start, value in reversed(stamps) if index >= start)
        with zipfile.ZipFile(output, "x") as packed:
            write_member(packed, "index.tsv", ("\n".join(rows) + "\n").encode("utf-8"), stamp(0), 9)
            for index, h in enumerate(sorted(needed), 1):
                data = check_bytes(archive.read(by_hash[h]), h, by_hash[h])
                write_member(packed, "data/" + h, data, stamp(index), 9)
    if "bundle" in lock:
        check_file(output, lock["bundle"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("target-portable", "target-setup", "base-033", "base-034", "base-061", "public-034", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    lock = LOCK["target"]
    check_file(args.target_portable, lock["artifacts"][PORTABLE]["sha256"])
    check_file(args.target_setup, lock["artifacts"][SETUP]["sha256"])
    dest = args.output.resolve()
    dest.mkdir(exist_ok=True, parents=True)
    require(not (dest / DELTA).exists(), "Update executable exists")
    baselines = {"0.33": args.base_033, "0.3.4": args.base_034, "0.6.1": args.base_061}
    with TemporaryDirectory(dir=dest) as temporary:
        work = Path(temporary)
        bundle = work / "bundle.zip"
        build_bundle(args.target_portable, baselines, args.public_034, bundle)
        identity = work / "Identity.cs"
        identity.write_text('internal static class Identity { public const string Bundle = "' +
                            lock["bundle"] + '"; public const int FileCount = ' + str(lock["file_count"]) +
                            '; public const string Manifest = "' + lock["manifest"] + '"; }\n', encoding="utf-8")
        exe = work / DELTA
        compile_image([identity, *sorted((HERE / "autofind").glob("*.cs"))], exe, bundle=bundle)
        restore_identity(exe, "autofind")
        with exe.open("ab") as stream:
            stream.write(TRAILER)
        prefix = digest(exe.read_bytes())
        with exe.open("ab") as stream:
            stream.write(bytes.fromhex(prefix))
        print(check_file(exe, lock["artifacts"][DELTA]["sha256"]), DELTA)
        exe.rename(dest / DELTA)


if __name__ == "__main__":
    main()
