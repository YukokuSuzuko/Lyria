"""Build the three optional, offline-importable OCR ZIPs and their detached manifest.

Usage: python -B tools/pack_ocr_bundles.py --output-dir <new-release-directory>
Reads only the existing local inputs. Does not download, upload, or build the app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


SOURCE = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):  # Direct script invocation from any working directory.
    sys.path.insert(0, str(SOURCE))
from lyricsync.local_models import CATALOG


BUNDLES = (
    ("ppocr-v4", "models", "lyria-ppocr-v4.zip"),
    ("ppocr-v6", "models", "lyria-ppocr-v6.zip"),
    ("tesseract-ocr-win64", "tesseract", "lyria-tesseract-win64.zip"),
)


def _payload_path(root, name):
    """A catalog entry must name a regular file inside this component."""
    relative = PurePosixPath(name)
    if (not relative.parts or relative.is_absolute() or relative.as_posix() != name
            or ":" in name or "\\" in name or ".." in relative.parts or PureWindowsPath(name).drive):
        raise ValueError(f"Unsafe OCR catalog member: {name!r}")
    source = (root / relative).resolve(strict=True)
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError(f"OCR file outside component or not a regular file: {name}")
    return source


def _pack_one(root, model_id, destination):
    files = sorted(CATALOG[model_id].files, key=lambda f: f.name)
    names = {f.name for f in files}
    if not names or len({n.casefold() for n in names}) != len(files):
        raise ValueError(f"Empty or duplicate entries in OCR catalog: {model_id}")
    if model_id == "tesseract-ocr-win64":
        # Keep libraries, language data, configs and licenses. Do not silently zip
        # a stray executable or omit a newly-added dependency without a trusted pin.
        available = {p.relative_to(root).as_posix() for p in root.rglob("*")
                     if p.is_file() and p.suffix.casefold() not in {".html", ".jar"}}
        if names != available:
            raise ValueError("Tesseract tree differs from catalog: "
                             f"missing={sorted(names - available)}, unexpected={sorted(available - names)}")

    inventory = []
    with ZipFile(destination, "x", compression=ZIP_DEFLATED) as archive:
        for item in files:
            path = _payload_path(root, item.name)
            if path.stat().st_size != item.size:
                raise ValueError(f"OCR file size mismatch: {item.name}")
            # Fixed timestamps, order and permissions: mtimes/local paths never leak
            # into the archive or its hash. The ZIP contains payload files only.
            info = ZipInfo(item.name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.file_size = item.size
            digest = hashlib.sha256()
            size = 0
            with path.open("rb") as src, archive.open(info, "w") as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    size += len(chunk)
                    if size > item.size:
                        raise ValueError(f"OCR file size changed: {item.name}")
                    digest.update(chunk)
                    dst.write(chunk)
            actual = digest.hexdigest()
            if actual != item.sha256 or size != item.size:
                raise ValueError(f"OCR file failed SHA-256/size check: {item.name}")
            inventory.append({"path": item.name, "size": size, "sha256": actual})
    with destination.open("rb") as fp:
        digest = hashlib.file_digest(fp, "sha256").hexdigest()
    return {"id": model_id, "filename": destination.name, "size": destination.stat().st_size,
            "sha256": digest, "files": inventory}


def pack_ocr_bundles(resources_dir: Path | str, output_dir: Path | str) -> dict:
    """Verify local inputs against the trusted catalog; stage all ZIPs before publishing."""
    resources = Path(resources_dir).resolve(strict=True)
    output = Path(output_dir).resolve()
    if not resources.is_dir() or output.is_relative_to(resources) or output.is_relative_to(SOURCE):
        raise ValueError("Choose a resource directory and a separate output directory outside the source tree.")
    output.mkdir(parents=True, exist_ok=True)
    filenames = [name for _, _, name in BUNDLES] + ["manifest.json"]
    for name in filenames:
        if (output / name).exists() or (output / name).is_symlink():
            raise FileExistsError(f"Refusing to replace {output / name}; choose a fresh output directory.")
    with TemporaryDirectory(prefix=".lyria-ocr-", dir=output) as tmp:
        stage = Path(tmp)
        bundles = []
        for model_id, dirname, filename in BUNDLES:
            root = (resources / dirname).resolve(strict=True)
            if not root.is_relative_to(resources) or not root.is_dir():
                raise ValueError(f"Invalid OCR component directory: {dirname}")
            bundles.append(_pack_one(root, model_id, stage / filename))
        manifest = {"schema_version": 1, "bundles": bundles}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                             encoding="utf-8", newline="\n")
        for name in filenames:  # manifest.json last, after validation of all three components
            (stage / name).rename(output / name)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources-dir", type=Path, default=SOURCE / "resources")
    parser.add_argument("--output-dir", "--out-dir", required=True, type=Path,
                        help="New output location; existing bundle files will not be replaced.")
    args = parser.parse_args(argv)
    try:
        result = pack_ocr_bundles(args.resources_dir, args.output_dir)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"OCR bundle preparation failed: {exc}\n")
    for bundle in result["bundles"]:
        print(f'{bundle["filename"]}: {bundle["size"]} bytes, sha256={bundle["sha256"]}')
    print(f'Manifest: {args.output_dir / "manifest.json"}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
