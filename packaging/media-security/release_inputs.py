"""Windows x64 media rebuild identities shared by the two package writers."""
import hashlib
import json
from pathlib import Path
import zipfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "release-lock.json").read_text(encoding="utf-8"))
PORTABLE = "Lyria-v0.6.4-Portable-Windows-x64.zip"
SETUP = "Lyria-v0.6.4-Beta-Setup-x64.exe"
DELTA = "Lyria-v0.6.4-Universal-Delta-AutoFind-Windows-x64.exe"
MANIFEST = "base-files.json"
APPLICATION = "v0.6.4/Lyria.exe"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_file(path, expected):
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    require(actual == expected, f"SHA-256 mismatch for {path.name}: {actual}")
    return actual


def check_bytes(data, expected, name):
    require(digest(data) == expected, f"SHA-256 mismatch for {name}")
    return data


def write_member(archive, name, data, timestamp, compression):
    info = zipfile.ZipInfo(name, tuple(timestamp))
    # The official Windows ZIP uses the FAT host identifier and no optional fields.
    info.create_system = 0
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=compression)
