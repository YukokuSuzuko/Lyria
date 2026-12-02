"""Verify the MSYS2 DLLs copied into the official PyAV donor build on Windows."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import tarfile
import zipfile
import pefile

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stripped_image(data, published):
    """Apply the observed effects of GNU strip -s to the already stripped MSYS2 package."""
    original = pefile.PE(data=data, fast_load=True)
    wheel = pefile.PE(data=published, fast_load=True)
    size = max(section.PointerToRawData + section.SizeOfRawData for section in original.sections)
    result = bytearray(data[:size])
    file_header = original.FILE_HEADER.get_file_offset()
    checksum_offset = original.OPTIONAL_HEADER.get_file_offset() + 64
    struct.pack_into("<III", result, file_header + 4, wheel.FILE_HEADER.TimeDateStamp, 0, 0)
    struct.pack_into("<H", result, file_header + 18, wheel.FILE_HEADER.Characteristics)
    struct.pack_into("<I", result, checksum_offset, 0)
    image = pefile.PE(data=bytes(result), fast_load=True)
    struct.pack_into("<I", result, checksum_offset, image.generate_checksum())
    image.close()
    original.close()
    wheel.close()
    return bytes(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--donor", type=Path, required=True)
    parser.add_argument("--package-cache", type=Path, required=True)
    args = parser.parse_args()
    runtime = json.loads((HERE / "runtime-lock.json").read_bytes())
    lock = json.loads((HERE / "pyav-mingw-source-lock.json").read_bytes())
    if file_digest(args.donor) != runtime["pyav"]["official_donor"]["sha256"]:
        raise ValueError("Wrong donor wheel")
    with zipfile.ZipFile(args.donor) as wheel:
        for name, record in lock["dlls"].items():
            package = args.package_cache / record["package"]
            if file_digest(package) != record["package_sha256"]:
                raise ValueError("Wrong package for " + name)
            with tarfile.open(package) as archive:
                data = archive.extractfile("mingw64/bin/" + name).read()
            expected = record["matching_delvewheel_digest"]
            member = "av.libs/" + name[:-4] + "-" + expected + ".dll"
            donor = wheel.read(member)
            stripped = stripped_image(data, donor)
            dependencies = b"".join(lock["dlls"][k]["matching_delvewheel_digest"].encode() + bytes(1)
                                    for k in record["mangle_dependencies"])
            if (digest(data) != record["original_sha256"] or digest(donor) != record["wheel_sha256"] or
                    digest(stripped) != record["stripped_sha256"] or digest(dependencies + stripped)[:32] != expected):
                raise ValueError("Source identity mismatch for " + name)
            print(name, package.name, digest(stripped))


if __name__ == "__main__":
    main()
