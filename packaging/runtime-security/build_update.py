"""Build the offline AutoFind update for the pinned media-runtime revision."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "media-security"))
from build_autofind import TRAILER, build_bundle
from managed_image import compile_image, restore_identity
from release_inputs import DELTA, PORTABLE, SETUP, check_file, require
from build_packages import json_bytes, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("products", "base-033", "base-034", "base-061", "public-034", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    identity_name = "update-identities.json"
    require(all(not (args.output / n).exists() for n in (DELTA, identity_name)), "Output already exists")
    previous = {"0.33": args.base_033, "0.3.4": args.base_034, "0.6.1": args.base_061}
    target = json.loads((HERE / "package-identities.json").read_bytes())
    for name in (PORTABLE, SETUP):
        check_file(args.products / name, target["artifacts"][name]["sha256"])
    settings = {"target": target, "zip_writer": {"autofind_timestamps": [[0, [2026, 12, 2, 0, 0, 0]]]}}
    with TemporaryDirectory(dir=args.output) as temporary:
        work = Path(temporary)
        bundle = work / "bundle.zip"
        build_bundle(args.products / PORTABLE, previous, args.public_034, bundle, settings=settings)
        fingerprint = sha(bundle)
        identity = work / "Identity.cs"
        identity.write_text(
            'internal static class Identity { public const string Bundle = "' + fingerprint +
            '"; public const int FileCount = ' + str(target["file_count"]) +
            '; public const string Manifest = "' + target["manifest"] + '"; }\n', encoding="utf-8")
        exe = work / DELTA
        finder = HERE.parent / "media-security" / "autofind"
        compile_image([identity, *sorted(finder.glob("*.cs"))], exe, bundle=bundle)
        guid = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/YukokuSuzuko/Lyria/updates/" + fingerprint)
        restore_identity(exe, "autofind", {"coff_timestamp": 1796169600, "module_guid_le": guid.bytes_le.hex()})
        with exe.open("ab") as output:
            output.write(TRAILER)
        prefix = sha(exe)
        with exe.open("ab") as output:
            output.write(bytes.fromhex(prefix))
        record = {"manifest": target["manifest"], "file_count": target["file_count"], "bundle": fingerprint,
                  "full_setup_sha256": target["artifacts"][SETUP]["sha256"], "artifacts": {
                      DELTA: {"bytes": exe.stat().st_size, "sha256": sha(exe)}}}
        expected = HERE / identity_name
        if expected.exists():
            require(json.loads(expected.read_bytes()) == record, "Release identity differs")
        (work / identity_name).write_bytes(json_bytes(record))
        for name in (DELTA, identity_name):
            (work / name).rename(args.output / name)
        print(json.dumps(record))


if __name__ == "__main__":
    # Embedded Python distributions may omit the script directory from sys.path.
    main()
