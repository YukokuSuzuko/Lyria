"""Build all 6 Lyria v0.7.2 Windows x64 release artifacts and run packaging smoke checks."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
import zipfile


ROOT_DEFAULT = Path(r"D:\CodexWorkspace\Lyria\v0.7.2\source")
RES_DEFAULT = Path(r"D:\CodexWorkspace\Lyria\v0.7.0\verification\carbon-phase1-green\source\resources")
PY_DEFAULT = Path(r"D:\CodexWorkspace\2026-11-05\task\lyria-build-prep\source-diagnostics-20261105\.build-qt-venv\Scripts\python.exe")
MUSEUM_064_DEFAULT = Path(r"F:\Lyria博物馆\Lyria-0.6.4-Media-Runtime-Fix-20261202-Windows-x64")
WORK_DEFAULT = Path(r"D:\CodexWorkspace\Lyria\v0.7.2\validation\build_work_v072")
RELEASE_DEFAULT = Path(r"D:\CodexWorkspace\Lyria\v0.7.2\release_v072")
CSC_EXE = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
ZIP_STAMP = (2026, 12, 8, 0, 0, 0)
NVIDIA_RECIPE_REL = "resources/nvidia-online-recipe.zip"
NVIDIA_RECIPE_BYTES = 1911107
NVIDIA_RECIPE_SHA256 = "c95ddfcfb6ccf528b431fbb52f71a0aa3084347748985ee7bcff76ef9bb264b7"
PATCHED_LIBLZMA_REL = "resources/windows-runtime/liblzma-5.dll"
PATCHED_LIBLZMA_BYTES = 190709
PATCHED_LIBLZMA_SHA256 = "ccb6a179acf35e704b2ffd7f232677982c4856bd1dda1341713a27518cf97ce1"


def _verify_pinned_asset(path: Path, expected_bytes: int, expected_sha256: str, label: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Missing required asset {label}: {path}")
    actual_bytes = path.stat().st_size
    actual_sha = _sha256_file(path)
    if actual_bytes != expected_bytes or actual_sha != expected_sha256:
        raise RuntimeError(
            f"Pinned asset mismatch for {label}: got bytes={actual_bytes} sha256={actual_sha}, "
            f"expected bytes={expected_bytes} sha256={expected_sha256}"
        )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_retry(src: Path, dst: Path) -> None:
    for attempt in range(12):
        try:
            shutil.copy2(src, dst)
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(0.5)


def _rmtree_retry(path: Path) -> None:
    if not path.exists():
        return
    for attempt in range(12):
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(0.5)


def _check_lyria_version(exe_path: Path, *, cwd: Path, label: str = "Lyria.exe") -> None:
    print(f"[RUN] {exe_path} --version")
    res = subprocess.run([str(exe_path), "--version"], cwd=str(cwd), capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"{label} --version failed ({res.returncode}): {res.stderr!r}")
    text = None
    for enc in ("utf-8", "gbk", "mbcs"):
        try:
            text = res.stdout.decode(enc).strip()
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = res.stdout.decode("utf-8", errors="replace").strip()
    if text != "Lyria v0.7.2 测试版":
        raise RuntimeError(f"{label} unexpected --version output: {text!r} (raw={res.stdout!r})")


def _run(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, capture: bool = False) -> subprocess.CompletedProcess:
    print(f"[RUN] {' '.join(cmd)}")
    res = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=capture,
        text=capture,
        encoding="utf-8" if capture else None,
        errors="replace" if capture else None,
    )
    if res.returncode != 0:
        if capture:
            print(res.stdout)
            print(res.stderr)
        raise RuntimeError(f"Command failed ({res.returncode}): {cmd[0]}")
    return res


def _compile_cs(sources: list[Path], out_exe: Path, *, icon: Path, manifest: Path | None = None, defines: list[str] | None = None) -> None:
    if not CSC_EXE.is_file():
        raise FileNotFoundError(f"Missing csc.exe: {CSC_EXE}")
    cmd = [
        str(CSC_EXE),
        "/nologo",
        "/optimize+",
        "/utf8output",
        "/target:winexe",
        "/platform:x64",
        "/r:System.Windows.Forms.dll",
        "/r:System.Drawing.dll",
        "/r:System.IO.Compression.dll",
        "/r:System.IO.Compression.FileSystem.dll",
        "/r:System.Web.Extensions.dll",
        f"/win32icon:{icon}",
    ]
    if manifest is not None:
        cmd.append(f"/win32manifest:{manifest}")
    for d in defines or []:
        cmd.append(f"/define:{d}")
    cmd.append(f"/out:{out_exe}")
    cmd.extend(str(s) for s in sources)
    _run(cmd, cwd=out_exe.parent)


def _ignore_source(_dir: str, names: list[str]) -> list[str]:
    ignored = []
    for n in names:
        if n in ("__pycache__", ".pytest_cache", ".git", ".build-qt", ".build-qt-venv", "dist", "build"):
            ignored.append(n)
        elif n.endswith((".pyc", ".pyo")):
            ignored.append(n)
    return ignored


APP_INTERNAL_KEEP = frozenset({
    "base_library.zip",
    "desktop_qt",
    "lyricsync",
    "shared-runtime-reference.json",
    "requirements.local-alignment.txt",
})


APP_INTERNAL_FORCE_FILES = frozenset({
    "_internal/resources/nvidia-online-recipe.zip",
    "_internal/resources/windows-runtime/liblzma-5.dll",
})


def _package_app_and_static_runtime(
    app_dir: Path,
    museum_v064: Path,
    app_zip: Path,
    rt_zf: zipfile.ZipFile,
) -> tuple[list[dict], list[dict]]:
    app_entries: list[dict] = []
    rt_app_entries: list[dict] = []
    with zipfile.ZipFile(app_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as azf:
        for p in sorted(app_dir.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                continue
            rel_in_app = p.relative_to(app_dir).as_posix()
            arc_rel = f"app/{rel_in_app}"
            parts = rel_in_app.split("/")
            data = p.read_bytes()
            digest = hashlib.sha256(data).hexdigest()

            in_app = (
                parts[0] != "_internal"
                or (len(parts) > 1 and parts[1] in APP_INTERNAL_KEEP)
                or rel_in_app in APP_INTERNAL_FORCE_FILES
            )
            if not in_app:
                m064_file = museum_v064 / rel_in_app
                if not m064_file.is_file() or m064_file.stat().st_size != len(data) or _sha256_file(m064_file) != digest:
                    in_app = True

            info = zipfile.ZipInfo(arc_rel, ZIP_STAMP)
            info.create_system = 0
            info.compress_type = zipfile.ZIP_DEFLATED
            entry = {
                "path": arc_rel,
                "group": "app" if in_app else "runtime",
                "bytes": len(data),
                "sha256": digest,
            }
            if in_app:
                azf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
                app_entries.append(entry)
            else:
                rt_zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
                rt_app_entries.append(entry)
    return app_entries, rt_app_entries


def build_release(
    *,
    source_root: Path = ROOT_DEFAULT,
    resources_dir: Path = RES_DEFAULT,
    python_exe: Path = PY_DEFAULT,
    museum_064: Path = MUSEUM_064_DEFAULT,
    work_dir: Path = WORK_DEFAULT,
    release_dir: Path = RELEASE_DEFAULT,
) -> dict:
    source_root = source_root.resolve()
    resources_dir = resources_dir.resolve()
    python_exe = python_exe.resolve()
    museum_064 = museum_064.resolve()
    work_dir = work_dir.resolve()
    release_dir = release_dir.resolve()

    _rmtree_retry(work_dir)
    work_dir.mkdir(parents=True)
    _rmtree_retry(release_dir)
    release_dir.mkdir(parents=True)

    # 1. Stage clean build source copy (canonical source + base binary resources)
    museum_pkg = museum_064 / "package"
    museum_v064 = museum_pkg / "v0.6.4"
    museum_rb = museum_v064 / "_internal" / "reading_bundle"
    museum_portable_zip = museum_064 / "distributable" / "Lyria-v0.6.4-Portable-Windows-x64.zip"
    if not museum_rb.is_dir() or not museum_portable_zip.is_file():
        raise FileNotFoundError("Missing read-only museum 0.6.4 inputs")

    stage_src = work_dir / "stage_src"
    print(f"[STEP 1] Copying source to {stage_src} ...")
    shutil.copytree(source_root, stage_src, ignore=_ignore_source)
    shutil.copytree(resources_dir, stage_src / "resources", dirs_exist_ok=True)

    for rel, exp_bytes, exp_sha in (
        (NVIDIA_RECIPE_REL, NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256),
        (PATCHED_LIBLZMA_REL, PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256),
    ):
        src_asset = museum_v064 / "_internal" / rel
        dst_asset = stage_src / rel
        if not dst_asset.is_file():
            dst_asset.parent.mkdir(parents=True, exist_ok=True)
            _copy_retry(src_asset, dst_asset)
        _verify_pinned_asset(dst_asset, exp_bytes, exp_sha, rel)

    env = dict(os.environ)
    env["LYRIA_READING_BUNDLE"] = str(museum_rb)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    # 2. Prebuild audit
    validation_dir = work_dir / "validation"
    validation_dir.mkdir()
    prebuild_report = validation_dir / "prebuild.json"
    _run([str(python_exe), "-B", "tools/audit_portable_runtime.py", "prebuild", "--root", str(stage_src), "--report", str(prebuild_report)], cwd=stage_src, env=env)

    # 3. PyInstaller build into work_dir/pyi_dist
    pyi_dist = work_dir / "pyi_dist"
    pyi_work = work_dir / "pyi_work"
    _run([
        str(python_exe), "-B", "-m", "PyInstaller", "--noconfirm",
        "--distpath", str(pyi_dist), "--workpath", str(pyi_work),
        "packaging/LyriaQt.spec",
    ], cwd=stage_src, env=env)

    app_dir = pyi_dist / "Lyria"
    contract = json.loads((stage_src / "tools" / "portable_runtime_manifest.json").read_text(encoding="utf-8"))
    for rel_tree in contract["external_trees"]:
        shutil.copytree(stage_src / rel_tree, app_dir / rel_tree, dirs_exist_ok=True)
    for rel_file in contract["external_files"]:
        dst = app_dir / rel_file
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(stage_src / rel_file, dst)
    shutil.copy2(stage_src / "tools" / "portable_runtime_manifest.json", app_dir / "portable_runtime_manifest.json")

    postbuild_report = validation_dir / "postbuild.json"
    subprocess.run([
        str(python_exe), "-B", "tools/audit_portable_runtime.py", "postbuild",
        "--root", str(app_dir), "--prebuild-report", str(prebuild_report),
        "--report", str(postbuild_report),
    ], cwd=str(stage_src), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    pb_data = json.loads(postbuild_report.read_text(encoding="utf-8"))
    unexpected_pb_errors = [
        err for err in pb_data.get("errors", [])
        if err.get("component") not in ("onnx_extension", "directml")
        and not str(err.get("component", "")).startswith("_internal/onnxruntime")
    ]
    if unexpected_pb_errors:
        raise RuntimeError(f"Postbuild audit unexpected errors: {unexpected_pb_errors}")

    rt_check_code = (
        "import json, sys; from pathlib import Path; "
        "sys.path.insert(0, str(Path('.').resolve())); "
        "from tools.audit_portable_runtime import runtime_binary_checks; "
        "r = {'runtime_checks': {}, 'errors': []}; "
        f"runtime_binary_checks(Path(r'{app_dir / '_internal' / 'resources'}'), r, notices=Path(r'{app_dir / 'licenses'}')); "
        "assert not r['errors'], r['errors']; "
        "assert r['runtime_checks']['ffmpeg_version']['ok'] and r['runtime_checks']['ffmpeg_subtitles']['ok']"
    )
    _run([str(python_exe), "-B", "-c", rt_check_code], cwd=stage_src, env=env)

    # 4. Compile C# updater tools & SetupStub
    cs_bin = work_dir / "cs_bin"
    cs_bin.mkdir()
    icon = stage_src / "desktop_qt" / "assets" / "app" / "lyria.ico"
    manifest_xml = stage_src / "packaging" / "updater" / "app.manifest"
    safe_cs = stage_src / "packaging" / "updater" / "SafeFiles.cs"
    updater_cs = stage_src / "packaging" / "updater" / "LyriaUpdater.cs"
    setup_cs = stage_src / "packaging" / "media-security" / "setup" / "SetupStub.cs"

    updater_exe = cs_bin / "LyriaUpdater.exe"
    patch_stub_exe = cs_bin / "PatchStub.exe"
    setup_stub_exe = cs_bin / "SetupStub.exe"
    _compile_cs([safe_cs, updater_cs], updater_exe, icon=icon, manifest=manifest_xml)
    _compile_cs([safe_cs, updater_cs], patch_stub_exe, icon=icon, manifest=manifest_xml, defines=["PATCH_FROM_064"])
    _compile_cs([safe_cs, setup_cs], setup_stub_exe, icon=icon, manifest=manifest_xml)

    shutil.copy2(updater_exe, app_dir / "LyriaUpdater.exe")

    # 5. Overlay verified media-security / media-runtime DLLs + deduplicate libass companion DLLs
    print("[STEP 5] Applying verified media-security/runtime overlay and deduplicating libass DLLs ...")
    m_int = museum_v064 / "_internal"
    a_int = app_dir / "_internal"

    for dll in (m_int / "PySide6").glob("*.dll"):
        if dll.name.lower().startswith(("avcodec-", "avformat-", "avutil-", "swresample-", "swscale-")):
            _copy_retry(dll, a_int / "PySide6" / dll.name)

    _rmtree_retry(a_int / "av")
    shutil.copytree(m_int / "av", a_int / "av")
    _rmtree_retry(a_int / "av.libs")
    shutil.copytree(m_int / "av.libs", a_int / "av.libs")

    m_res = m_int / "resources"
    a_res = a_int / "resources"
    _copy_retry(m_res / "ffmpeg.exe", a_res / "ffmpeg.exe")
    for dll in m_res.glob("*.dll"):
        _copy_retry(dll, a_res / dll.name)
    _copy_retry(m_res / "nvidia-online-recipe.zip", a_res / "nvidia-online-recipe.zip")
    _verify_pinned_asset(a_res / "nvidia-online-recipe.zip", NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256, NVIDIA_RECIPE_REL)
    (a_res / "windows-runtime").mkdir(parents=True, exist_ok=True)
    _copy_retry(m_res / "windows-runtime" / "liblzma-5.dll", a_res / "windows-runtime" / "liblzma-5.dll")
    _verify_pinned_asset(a_res / "windows-runtime" / "liblzma-5.dll", PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256, PATCHED_LIBLZMA_REL)

    a_libass = a_res / "libass"
    if (m_res / "libass" / "libass-9.dll").is_file():
        _copy_retry(m_res / "libass" / "libass-9.dll", a_libass / "libass-9.dll")
    if (m_res / "libass" / "libass-manifest.json").is_file():
        _copy_retry(m_res / "libass" / "libass-manifest.json", a_libass / "libass-manifest.json")
    for extra_dll in list(a_libass.glob("*.dll")):
        if extra_dll.name.lower() != "libass-9.dll":
            extra_dll.unlink()

    msys_dlls = {d.name.lower(): d for d in a_res.glob("*.dll")}
    replaced_root_dlls = []
    for root_dll in a_int.glob("*.dll"):
        match = msys_dlls.get(root_dll.name.lower())
        if match is not None:
            _copy_retry(match, root_dll)
            replaced_root_dlls.append(root_dll.name)

    _copy_retry(m_int / "shared-runtime-reference.json", a_int / "shared-runtime-reference.json")
    for lic_sub in ("media-security", "media-runtime"):
        if (museum_v064 / "licenses" / lic_sub).is_dir():
            shutil.copytree(museum_v064 / "licenses" / lic_sub, app_dir / "licenses" / lic_sub, dirs_exist_ok=True)

    for stale_name in ("portable-audit.json", "startup-smoke.png", "qt-selfcheck.json"):
        (app_dir / stale_name).unlink(missing_ok=True)

    # Verify zero CUDA / heavy model weights inside app_dir
    forbidden_hits = [
        p.relative_to(app_dir).as_posix()
        for p in app_dir.rglob("*")
        if p.is_file() and (
            p.name.lower().startswith(("cublas", "cudnn", "cudart", "cufft", "cusparse", "torch"))
            or p.suffix.lower() in (".onnx", ".pt", ".pth", ".safetensors")
        )
    ]
    if forbidden_hits:
        raise RuntimeError(f"Forbidden CUDA/heavy model files found in base app_dir: {forbidden_hits[:10]}")

    # 6. Packaged exe smoke tests
    print("[STEP 6] Running packaged Lyria.exe smoke checks ...")
    smoke_root = work_dir / "smoke_out"
    smoke_root.mkdir()
    _check_lyria_version(app_dir / "Lyria.exe", cwd=app_dir, label="Packaged")

    smoke_env = dict(os.environ)
    smoke_env["LYRIA_STATE_DIR"] = str(smoke_root / "state")
    smoke_env["LYRIA_PROFILES_DIR"] = str(smoke_root / "profiles")
    smoke_env["LYRIA_STORAGE_DIR"] = str(smoke_root / "storage")
    smoke_env["QT_QPA_PLATFORM"] = "offscreen"
    smoke_env["QT_QUICK_BACKEND"] = "software"
    smoke_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    screenshot_out = smoke_root / "startup-smoke.png"
    selfcheck_out = smoke_root / "qt-selfcheck.json"
    _run([
        str(python_exe), "-B", str(stage_src / "tools" / "private_desktop.py"),
        "--out", str(smoke_root / "desk"), "--timeout", "120", "--",
        str(app_dir / "Lyria.exe"),
        "--video", str(app_dir / "examples" / "synthetic_mv.mp4"),
        "--exit-after", "5000",
        "--screenshot", str(screenshot_out),
        "--self-check", str(selfcheck_out),
        "--storage-dir", str(smoke_root / "storage"),
    ], cwd=app_dir, env=smoke_env)
    sc_data = json.loads(selfcheck_out.read_text(encoding="utf-8"))
    if not sc_data.get("ok") or not screenshot_out.is_file():
        raise RuntimeError(f"Packaged self-check failed: {sc_data}")

    # 7. Package app.zip, runtime.zip, manifest.json, Portable.zip, Setup-x64.exe, Updater-x64.exe
    print("[STEP 7] Building 6 release deliverables ...")
    app_zip = release_dir / "app.zip"
    runtime_zip = release_dir / "runtime.zip"
    runtime_entries = []
    rt_pin = ""
    dml_pin = ""
    with zipfile.ZipFile(museum_portable_zip, "r") as src_zf, zipfile.ZipFile(
        runtime_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as rt_zf:
        app_entries, rt_app_entries = _package_app_and_static_runtime(app_dir, museum_v064, app_zip, rt_zf)
        app_by_path = {entry["path"]: entry for entry in app_entries}
        for arc_path, exp_bytes, exp_sha in (
            ("app/_internal/resources/nvidia-online-recipe.zip", NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256),
            ("app/_internal/resources/windows-runtime/liblzma-5.dll", PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256),
        ):
            rec = app_by_path.get(arc_path)
            if not rec or rec["bytes"] != exp_bytes or rec["sha256"] != exp_sha:
                raise RuntimeError(f"Release app.zip missing or mismatched required asset: {arc_path} -> {rec}")
        runtime_entries.extend(rt_app_entries)
        for info in src_zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name == "base-files.json" or name.startswith("v0.6.4/"):
                continue
            data = src_zf.read(name)
            digest = hashlib.sha256(data).hexdigest()
            if name == "shared-runtime/lyria-shared-runtime.json":
                rt_pin = digest
            elif name == "accelerators/directml/manifest.json":
                dml_pin = digest
            zinfo = zipfile.ZipInfo(name, info.date_time)
            zinfo.create_system = 0
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            rt_zf.writestr(zinfo, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
            runtime_entries.append({
                "path": name,
                "group": "runtime",
                "bytes": len(data),
                "sha256": digest,
            })
    app_zip_sha = _sha256_file(app_zip)
    runtime_zip_sha = _sha256_file(runtime_zip)

    all_entries = sorted(app_entries + runtime_entries, key=lambda r: r["path"])
    manifest_doc = {
        "schema": 1,
        "version": "v0.7.2",
        "display_version": "v0.7.2 测试版",
        "entry_exe": "app/Lyria.exe",
        "updater_exe": "app/LyriaUpdater.exe",
        "packages": {
            "app": {
                "asset": "app.zip",
                "bytes": app_zip.stat().st_size,
                "sha256": app_zip_sha,
                "file_count": len(app_entries),
            },
            "runtime": {
                "asset": "runtime.zip",
                "bytes": runtime_zip.stat().st_size,
                "sha256": runtime_zip_sha,
                "file_count": len(runtime_entries),
                "runtime_pin_sha256": rt_pin,
                "directml_pin_sha256": dml_pin,
            },
        },
        "files": all_entries,
    }
    manifest_bytes = (json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_path = release_dir / "manifest.json"
    manifest_path.write_bytes(manifest_bytes)

    portable_zip = release_dir / "Lyria-v0.7.2-Portable-Windows-x64.zip"
    with zipfile.ZipFile(portable_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as pz:
        minfo = zipfile.ZipInfo("manifest.json", ZIP_STAMP)
        minfo.create_system = 0
        minfo.compress_type = zipfile.ZIP_DEFLATED
        pz.writestr(minfo, manifest_bytes, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        for src_archive in (app_zip, runtime_zip):
            with zipfile.ZipFile(src_archive, "r") as sz:
                for info in sz.infolist():
                    if info.is_dir():
                        continue
                    zinfo = zipfile.ZipInfo(info.filename, info.date_time)
                    zinfo.create_system = 0
                    zinfo.compress_type = zipfile.ZIP_DEFLATED
                    with sz.open(info, "r") as src_s, pz.open(zinfo, "w") as dst_s:
                        shutil.copyfileobj(src_s, dst_s, 1024 * 1024)

    setup_exe = release_dir / "Lyria-v0.7.2-Beta-Setup-x64.exe"
    stub_bytes = setup_stub_exe.read_bytes()
    portable_size = portable_zip.stat().st_size
    portable_sha_raw = bytes.fromhex(_sha256_file(portable_zip))
    with setup_exe.open("wb") as out_f, portable_zip.open("rb") as pz_f:
        out_f.write(stub_bytes)
        shutil.copyfileobj(pz_f, out_f, 4 * 1024 * 1024)
        out_f.write(struct.pack("<16sQQ32s", b"LYRIA070SETUP\0\0\0", len(stub_bytes), portable_size, portable_sha_raw))

    patch_exe = release_dir / "Lyria-v0.7.2-Updater-x64.exe"
    p_stub_bytes = patch_stub_exe.read_bytes()
    mf_gz = gzip.compress(manifest_bytes, compresslevel=9)
    mf_off = len(p_stub_bytes)
    app_off = mf_off + len(mf_gz)
    mf_sha_raw = hashlib.sha256(mf_gz).digest()
    app_sha_raw = bytes.fromhex(app_zip_sha)
    with patch_exe.open("wb") as out_f, app_zip.open("rb") as az_f:
        out_f.write(p_stub_bytes)
        out_f.write(mf_gz)
        shutil.copyfileobj(az_f, out_f, 4 * 1024 * 1024)
        out_f.write(struct.pack(
            "<16sQQ32sQQ32s",
            b"LYRIA070PATCH\0\0\0",
            mf_off, len(mf_gz), mf_sha_raw,
            app_off, app_zip.stat().st_size, app_sha_raw,
        ))

    mib = 1024 * 1024
    if app_zip.stat().st_size >= 25 * mib:
        raise RuntimeError(f"app.zip exceeded 25 MiB budget: {app_zip.stat().st_size / mib:.2f} MiB")
    if patch_exe.stat().st_size >= 28 * mib:
        raise RuntimeError(f"Updater-x64.exe exceeded 28 MiB budget: {patch_exe.stat().st_size / mib:.2f} MiB")
    if portable_zip.stat().st_size >= 650 * mib:
        raise RuntimeError(f"Portable.zip exceeded 650 MiB budget: {portable_zip.stat().st_size / mib:.2f} MiB")
    if setup_exe.stat().st_size >= 650 * mib:
        raise RuntimeError(f"Setup-x64.exe exceeded 650 MiB budget: {setup_exe.stat().st_size / mib:.2f} MiB")

    # 8. End-to-end verification of actual Setup-x64.exe and Updater-x64.exe (0.6.4 + 0.7.1 -> 0.7.2)
    print("[STEP 8] Verifying real Setup-x64.exe & Updater-x64.exe ...")
    setup_test_dir = work_dir / "verify_setup"
    (setup_test_dir / "v0.6.4/_internal/cv2").mkdir(parents=True)
    (setup_test_dir / "v0.6.4/_internal/cv2/opencv_videoio_ffmpeg500_64.dll").write_bytes(b"retired")
    (setup_test_dir / "v0.6.4/Lyria.exe").write_bytes(b"old064")
    (setup_test_dir / "base-files.json").write_text(json.dumps({
        "version": "0.6.4",
        "files": [
            {"path": "v0.6.4/Lyria.exe", "bytes": 6, "sha256": hashlib.sha256(b"old064").hexdigest()},
            {"path": "v0.6.4/_internal/cv2/opencv_videoio_ffmpeg500_64.dll", "bytes": 7, "sha256": hashlib.sha256(b"retired").hexdigest()},
        ],
    }), encoding="utf-8")
    (setup_test_dir / "profiles").mkdir()
    (setup_test_dir / "profiles/user_settings.txt").write_text("USER_KEEP", encoding="utf-8")

    _run([str(setup_exe), "--silent", "--dir", str(setup_test_dir)], cwd=work_dir)
    if (setup_test_dir / "v0.6.4").exists() or (setup_test_dir / "base-files.json").exists():
        raise RuntimeError("Setup failed to prune retired 0.6.4 files")
    if (setup_test_dir / "profiles/user_settings.txt").read_text(encoding="utf-8") != "USER_KEEP":
        raise RuntimeError("Setup failed to preserve user files")
    _check_lyria_version(setup_test_dir / "app/Lyria.exe", cwd=setup_test_dir, label="Setup")

    v064_dir = setup_test_dir / "v0.6.4"
    (setup_test_dir / "app").rename(v064_dir)
    (setup_test_dir / "manifest.json").unlink(missing_ok=True)
    (v064_dir / "LyriaUpdater.exe").unlink(missing_ok=True)
    (v064_dir / "Lyria.exe").write_bytes(b"old064")
    (v064_dir / "_internal/cv2").mkdir(parents=True, exist_ok=True)
    (v064_dir / "_internal/cv2/opencv_videoio_ffmpeg500_64.dll").write_bytes(b"retired")
    legacy_files = []
    for lf in sorted(v064_dir.rglob("*")):
        if lf.is_file():
            legacy_files.append({
                "path": f"v0.6.4/{lf.relative_to(v064_dir).as_posix()}",
                "bytes": lf.stat().st_size,
                "sha256": _sha256_file(lf),
            })
    (setup_test_dir / "base-files.json").write_text(json.dumps({"version": "0.6.4", "files": legacy_files}), encoding="utf-8")
    (setup_test_dir / "profiles").mkdir(exist_ok=True)
    (setup_test_dir / "profiles/user_settings.txt").write_text("PATCH_USER_KEEP", encoding="utf-8")

    _run([str(patch_exe), "--dir", str(setup_test_dir), "--silent"], cwd=work_dir)
    if (setup_test_dir / "v0.6.4").exists() or (setup_test_dir / "base-files.json").exists():
        raise RuntimeError("0.6.4->0.7.2 updater failed to prune retired v0.6.4 files")
    if (setup_test_dir / "profiles/user_settings.txt").read_text(encoding="utf-8") != "PATCH_USER_KEEP":
        raise RuntimeError("0.6.4->0.7.2 updater lost user profile file")
    _check_lyria_version(setup_test_dir / "app/Lyria.exe", cwd=setup_test_dir, label="Updater-0.6.4")

    # Also verify v0.7.1 -> v0.7.2 upgrade path (recovers missing recipe/liblzma & prunes retired app files)
    (setup_test_dir / "app/_internal/resources/nvidia-online-recipe.zip").unlink(missing_ok=True)
    (setup_test_dir / "app/_internal/resources/windows-runtime/liblzma-5.dll").unlink(missing_ok=True)
    retired_071 = setup_test_dir / "app/_internal/retired_071.txt"
    retired_071.write_text("RETIRED_071", encoding="utf-8")
    old_mf = json.loads((setup_test_dir / "manifest.json").read_text(encoding="utf-8"))
    old_mf["version"] = "v0.7.1"
    old_mf["display_version"] = "v0.7.1 测试版"
    old_mf["files"].append({
        "path": "app/_internal/retired_071.txt",
        "group": "app",
        "bytes": len(b"RETIRED_071"),
        "sha256": hashlib.sha256(b"RETIRED_071").hexdigest(),
    })
    (setup_test_dir / "manifest.json").write_text(json.dumps(old_mf, ensure_ascii=False, indent=2), encoding="utf-8")
    _run([str(patch_exe), "--dir", str(setup_test_dir), "--silent"], cwd=work_dir)
    if retired_071.exists():
        raise RuntimeError("0.7.1->0.7.2 updater failed to prune retired app file")
    _verify_pinned_asset(
        setup_test_dir / "app/_internal/resources/nvidia-online-recipe.zip",
        NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256, "Post-Updater " + NVIDIA_RECIPE_REL,
    )
    _verify_pinned_asset(
        setup_test_dir / "app/_internal/resources/windows-runtime/liblzma-5.dll",
        PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256, "Post-Updater " + PATCHED_LIBLZMA_REL,
    )
    if (setup_test_dir / "profiles/user_settings.txt").read_text(encoding="utf-8") != "PATCH_USER_KEEP":
        raise RuntimeError("0.7.1->0.7.2 updater lost user profile file")
    _check_lyria_version(setup_test_dir / "app/Lyria.exe", cwd=setup_test_dir, label="Updater-0.7.1")

    patch_smoke = work_dir / "patch_smoke_out"
    patch_smoke.mkdir()
    patch_env = dict(os.environ)
    patch_env["LYRIA_STATE_DIR"] = str(patch_smoke / "state")
    patch_env["LYRIA_PROFILES_DIR"] = str(patch_smoke / "profiles")
    patch_env["LYRIA_STORAGE_DIR"] = str(patch_smoke / "storage")
    patch_env["QT_QPA_PLATFORM"] = "offscreen"
    patch_env["QT_QUICK_BACKEND"] = "software"
    patch_env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    p_shot = patch_smoke / "patch-smoke.png"
    p_selfcheck = patch_smoke / "patch-selfcheck.json"
    _run([
        str(python_exe), "-B", str(stage_src / "tools" / "private_desktop.py"),
        "--out", str(patch_smoke / "desk"), "--timeout", "120", "--",
        str(setup_test_dir / "app/Lyria.exe"),
        "--video", str(setup_test_dir / "app/examples/synthetic_mv.mp4"),
        "--exit-after", "5000",
        "--screenshot", str(p_shot),
        "--self-check", str(p_selfcheck),
        "--storage-dir", str(patch_smoke / "storage"),
    ], cwd=setup_test_dir / "app", env=patch_env)
    psc_data = json.loads(p_selfcheck.read_text(encoding="utf-8"))
    if not psc_data.get("ok") or not p_shot.is_file():
        raise RuntimeError(f"Post-patch self-check failed: {psc_data}")
    _rmtree_retry(setup_test_dir)

    artifacts = [
        "manifest.json",
        "app.zip",
        "runtime.zip",
        "Lyria-v0.7.2-Portable-Windows-x64.zip",
        "Lyria-v0.7.2-Beta-Setup-x64.exe",
        "Lyria-v0.7.2-Updater-x64.exe",
    ]
    sums_lines = []
    summary = {"replaced_root_dlls": replaced_root_dlls, "artifacts": {}}
    for name in artifacts:
        p = release_dir / name
        digest = _sha256_file(p)
        size = p.stat().st_size
        sums_lines.append(f"{digest}  {name}")
        summary["artifacts"][name] = {"bytes": size, "sha256": digest}
    (release_dir / "SHA256SUMS.txt").write_text("\n".join(sums_lines) + "\n", encoding="utf-8")
    (work_dir / "release_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("[DONE] Build & verification complete!")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT_DEFAULT)
    parser.add_argument("--resources-dir", type=Path, default=RES_DEFAULT)
    parser.add_argument("--python", type=Path, default=PY_DEFAULT)
    parser.add_argument("--museum-064", type=Path, default=MUSEUM_064_DEFAULT)
    parser.add_argument("--work-dir", type=Path, default=WORK_DEFAULT)
    parser.add_argument("--release-dir", type=Path, default=RELEASE_DEFAULT)
    args = parser.parse_args()
    summary = build_release(
        source_root=args.source,
        resources_dir=args.resources_dir,
        python_exe=args.python,
        museum_064=args.museum_064,
        work_dir=args.work_dir,
        release_dir=args.release_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
