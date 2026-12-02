"""Collect the published and hash-locked media source inputs in a new cache."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from prepare_cli import acquire


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--include-build-environment", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    runtime = json.loads((HERE / "runtime-lock.json").read_bytes())
    pyav = runtime["pyav"]
    packages = json.loads((HERE / "msys-source-lock.json").read_bytes())["sources_for_runtime_binary_packages"]
    records = [pyav["recipe_archive"], *pyav["source_inputs"], *packages.values()]
    mingw = json.loads((HERE / "pyav-mingw-source-lock.json").read_bytes())
    records.extend(item["source"] for item in mingw["packages"].values())
    components = json.loads((HERE / "component-build-inputs.json").read_bytes())
    records.extend(components["focused_source_inputs"])
    if args.include_build_environment:
        records.extend(json.loads((HERE / "cli-build-sources.json").read_bytes())["sources"])
    seen = set()
    for record in records:
        if record["sha256"] in seen:
            continue
        acquire(record, args.output, True)
        seen.add(record["sha256"])
        sig = record.get("signature")
        if sig:
            acquire({**sig, "url": record["url"] + ".sig"}, args.output, True)
    print("Verified", len(seen), "distinct source archives")


if __name__ == "__main__":
    main()
