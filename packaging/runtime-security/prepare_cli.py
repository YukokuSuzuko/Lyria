"""Extract the pinned FFmpeg executable and its private DLLs from official MSYS2 packages."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import shutil

HERE = Path(__file__).resolve().parent


def verify(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError("SHA-256 mismatch for " + path.name)


def acquire(record, cache, fetch):
    name = record["file"]
    if name != Path(name).name:
        raise ValueError("Invalid locked filename")
    path = cache / name
    if not path.exists():
        if not fetch:
            raise FileNotFoundError(name)
        with TemporaryDirectory(dir=cache) as directory:
            part = Path(directory) / name
            with urlopen(record["url"], timeout=120) as source, part.open("xb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
            verify(part, record["sha256"])
            part.rename(path)
    verify(path, record["sha256"])
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fetch", action="store_true", help="Download missing packages from their recorded URLs")
    args = parser.parse_args()
    cli = json.loads((HERE / "runtime-lock.json").read_bytes())["cli"]
    args.cache.mkdir(exist_ok=True, parents=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    if args.output.exists():
        raise FileExistsError(args.output)
    wanted = defaultdict(dict)
    for item in cli["files"].values():
        if item["name"] != Path(item["name"]).name:
            raise ValueError("Unexpected output filename")
        wanted[item["package"]][item["member"]] = item
    with TemporaryDirectory(dir=args.output.parent) as temporary:
        stage = Path(temporary) / "runtime"
        stage.mkdir()
        for package, items in wanted.items():
            archive = acquire(cli["packages"][package], args.cache, args.fetch)
            with tarfile.open(archive, "r|*") as contents:
                for member in contents:
                    if member.name in items and member.isfile():
                        item = items[member.name]
                        target = stage / item["name"]
                        with contents.extractfile(member) as source, target.open("xb") as output:
                            shutil.copyfileobj(source, output)
                        verify(target, item["sha256"])
        if {p.name for p in stage.iterdir()} != {i["name"] for i in cli["files"].values()}:
            raise ValueError("Missing locked runtime member")
        stage.rename(args.output)


if __name__ == "__main__":
    main()
