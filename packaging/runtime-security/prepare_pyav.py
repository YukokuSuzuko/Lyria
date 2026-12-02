"""Rebind the original PyAV extensions to an official, ABI-compatible FFmpeg wheel."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import zipfile

import pefile

OLD = "0c669b6b6668c8ae74451c15ec6d6d8a36e4c3803dc5d9910f607a174dd18f17"
DONOR = "aaf4d354d2beaa6651e4f92e54409a578bde64f79c0beef9a30b388d06f7c629"


def library_id(name):
    return re.sub(r"-[a-f0-9]{32}(?=\.dll$)", "", name.lower())


def entries(archive, suffix, prefix):
    return {i.filename: archive.read(i) for i in archive.infolist()
            if i.filename.startswith(prefix + "/") and i.filename.lower().endswith(suffix)}


def verify_file(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected wheel digest for {path.name}")


def imports_from(pe):
    for directory in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
        yield from getattr(pe, directory, ())


def rebind(data, bindings, exports):
    pe = pefile.PE(data=data, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                           pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
    modified = bytearray(data)
    for entry in imports_from(pe):
        original = entry.dll.decode("ascii").lower()
        if original not in bindings:
            continue
        new = bindings[original]
        if len(original) != len(new):
            raise ValueError(f"Changed import-name width for {original}")
        symbols = {s.name if s.name is not None else s.ordinal for s in entry.imports}
        if not symbols <= exports[new]:
            raise ValueError(f"Missing {len(symbols - exports[new])} imports in {new}")
        rva = entry.struct.Name if hasattr(entry.struct, "Name") else entry.struct.szName
        pos = pe.get_offset_from_rva(rva)
        if data[pos:pos + len(original) + 1].lower() != original.encode("ascii") + bytes(1):
            raise ValueError("Import descriptor disagrees with its image")
        modified[pos:pos + len(original)] = new.encode("ascii")
    pe.close()
    return bytes(modified)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("original-wheel", "donor-wheel", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    verify_file(args.original_wheel, OLD)
    verify_file(args.donor_wheel, DONOR)
    args.output.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(args.original_wheel) as older, zipfile.ZipFile(args.donor_wheel) as donor:
        previous_dlls = entries(older, ".dll", "av.libs")
        pyds = entries(older, ".pyd", "av")
        dlls = entries(donor, ".dll", "av.libs")
        logical = {library_id(Path(k).name): Path(k).name for k in dlls}
        if len(logical) != len(dlls):
            raise ValueError("Ambiguous FFmpeg library identities")
        bindings = {Path(k).name.lower(): logical[library_id(Path(k).name)] for k in previous_dlls
                    if library_id(Path(k).name) in logical}
        exports = {}
        for member, data in dlls.items():
            name = Path(member).name
            image = pefile.PE(data=data, fast_load=True)
            image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
            exports[name] = {s.name if s.name is not None else s.ordinal for s in image.DIRECTORY_ENTRY_EXPORT.symbols}
            image.close()
        merged = dict(dlls)
        for member, data in pyds.items():
            # All bundled imports must have a matching donor, even when old names differ.
            pe = pefile.PE(data=data, fast_load=True)
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                                   pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
            old_names = {Path(k).name.lower() for k in previous_dlls}
            unsupported = [e.dll.decode() for e in imports_from(pe)
                           if e.dll.decode().lower() in old_names - bindings.keys()]
            pe.close()
            if unsupported:
                raise ValueError(f"Missing donor for {member}: {unsupported}")
            merged[member] = rebind(data, bindings, exports)
        for member, data in merged.items():
            out = args.output / member
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        removals = sorted(previous_dlls.keys() - dlls.keys())
        result = {"remove": removals, "files": {k: sha256(v).hexdigest() for k,v in sorted(merged.items())}}
        (args.output / "overlay.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
