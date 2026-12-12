import sys
from pathlib import Path
import argparse
import json, os, hashlib, shutil, subprocess, zipfile, struct, gzip
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_v072_release import _sha256_file, _compile_cs, _ignore_source, _run, _verify_pinned_asset
from v073_verification import isolated_env, verify_release
from build_v072_release import (NVIDIA_RECIPE_REL, NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256,
    PATCHED_LIBLZMA_REL, PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256)

ZIP_STAMP = (2026, 12, 12, 0, 0, 0)
BASE_SHA = '4c1222667cd4404f954dc85916ab5a0fc219fa51741f34c3b15d68fc16cca703'


def tree_hash(root, *, project=False):
    require(root.is_dir(), f'Missing input directory: {root}')
    files = {}
    for current, dirs, names in os.walk(root):
        folder = Path(current)
        if project:
            ignored = set(_ignore_source(current, dirs + names))
            if folder == root:
                # Supplied explicitly by --resources and checked separately.
                ignored.add('resources')
            dirs[:] = [d for d in dirs if d not in ignored]
            names = [n for n in names if n not in ignored]
        for name in dirs + names:
            child = folder / name
            require(not child.is_symlink() and not child.is_junction(), f'Linked input: {child}')
        for name in names:
            path = folder / name
            files[path.relative_to(root).as_posix()] = _sha256_file(path)
    require(files, f'Empty input directory: {root}')
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def source_hash(root):
    return tree_hash(root, project=True)


def snapshot_inputs(source_root, work_dir):
    stage = work_dir / 'stage_src'
    source = source_hash(source_root)
    require(source_hash(stage) == source, 'Staging tree differs from the source')
    return dict(source=source, resources=tree_hash(stage / 'resources'),
                frozen=tree_hash(work_dir / 'pyi_dist/Lyria'), stubs=tree_hash(work_dir / 'cs_bin'))


def check_snapshot(source_root, work_dir, pinned):
    require(snapshot_inputs(source_root, work_dir) == pinned, 'Build inputs or binaries changed since freeze')


def freeze(source_root, resources_dir, reading_bundle, work_dir):
    require(not work_dir.is_relative_to(source_root), 'Use a separate work directory')
    original = source_hash(source_root)
    resources = tree_hash(resources_dir)
    reading = tree_hash(reading_bundle)
    work_dir.mkdir(parents=True)
    stage_src = work_dir / 'stage_src'

    def ignored(path, names):
        return _ignore_source(path, names) + (['resources'] if Path(path) == source_root else [])

    shutil.copytree(source_root, stage_src, ignore=ignored)
    shutil.copytree(resources_dir, stage_src / 'resources')
    require(source_hash(stage_src) == original == source_hash(source_root), 'Source changed during staging')
    require(tree_hash(stage_src / 'resources') == resources, 'Staged resources differ from the donor')
    python_exe=Path(sys.executable)
    for rel, size, sha in ((NVIDIA_RECIPE_REL, NVIDIA_RECIPE_BYTES, NVIDIA_RECIPE_SHA256),
                           (PATCHED_LIBLZMA_REL, PATCHED_LIBLZMA_BYTES, PATCHED_LIBLZMA_SHA256)):
        _verify_pinned_asset(stage_src/rel, size, sha, rel)
    env = dict(os.environ, LYRIA_READING_BUNDLE=str(reading_bundle), PYTHONDONTWRITEBYTECODE='1')
    env['PYINSTALLER_CONFIG_DIR'] = str(work_dir/'pyi_cfg')
    _run([str(python_exe), '-B', 'tools/audit_portable_runtime.py', 'prebuild',
          '--root', str(stage_src), '--report', str(work_dir/'prebuild.json')], cwd=stage_src, env=env)
    test_env = isolated_env(work_dir / 'test-env')
    test_env['LYRIA_READING_BUNDLE'] = str(reading_bundle)
    contracts = sorted((stage_src / 'tests').glob('test_v073_*.py'))
    contracts += [stage_src / 'tests/test_qt_v073_refresh.py']
    require({'test_v073_layers.py', 'test_v073_manual_preview.py', 'test_v073_release_inputs.py'}
            <= {p.name for p in contracts}, 'Missing v0.7.3 regression suite')
    _run([str(python_exe), '-B', '-m', 'pytest', '-p', 'no:cacheprovider', '-q', '--tb=short',
          '--basetemp', str(work_dir/'contracts'), '--junitxml', str(work_dir/'contracts.xml'),
          *map(str, contracts)], cwd=stage_src, env=test_env)
    _run([str(python_exe), '-B', '-m', 'PyInstaller', '--noconfirm',
          '--distpath', str(work_dir/'pyi_dist'), '--workpath', str(work_dir/'pyi_work'),
          'packaging/LyriaQt.spec'], cwd=stage_src, env=env)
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
    snapshot = snapshot_inputs(source_root, work_dir)
    require(snapshot['source'] == original and snapshot['resources'] == resources == tree_hash(resources_dir)
            and tree_hash(reading_bundle) == reading, 'Inputs changed during freeze')
    evidence = dict(inputs=snapshot, reading=reading, reading_root=str(reading_bundle),
                    resources_root=str(resources_dir), prebuild=_sha256_file(work_dir / 'prebuild.json'))
    (work_dir / 'inputs.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def pack(source_root, base, work_dir, release_dir):
    """Retain the exact audited native/runtime set. Never package unpatched freezer DLLs."""
    require(_sha256_file(base / 'manifest.json') == BASE_SHA, 'Unexpected base manifest')
    manifest_doc = json.loads((base / 'manifest.json').read_text(encoding='utf-8-sig'))
    require(manifest_doc['version'] == 'v0.7.2', 'Expected v0.7.2')
    for name, spec in manifest_doc['packages'].items():
        src = base / spec['asset']
        require(src.stat().st_size == spec['bytes'] and _sha256_file(src) == spec['sha256'],
                f'Base package mismatch: {name}')
    evidence = json.loads((work_dir / 'inputs.json').read_text(encoding='utf-8'))
    check_snapshot(source_root, work_dir, evidence['inputs'])
    require(evidence['reading'] == tree_hash(Path(evidence['reading_root']))
            and evidence['inputs']['resources'] == tree_hash(Path(evidence['resources_root']))
            and evidence['prebuild'] == _sha256_file(work_dir / 'prebuild.json'), 'Donor or audit changed')
    frozen = work_dir / 'pyi_dist/Lyria'
    cs = work_dir / 'cs_bin'
    setup_stub_exe = cs / 'SetupStub.exe'
    patch_stub_exe = cs / 'PatchStub.exe'
    entries = {f['path']:f for f in manifest_doc['files'] if f['group'] == 'app'}
    stage = work_dir / 'stage_src'
    media_notice = stage / 'packaging/runtime-security/distribution/v0.6.4/licenses/FFmpeg-README.txt'
    updated = {'app/README_QT.md':stage / 'README_QT.md', 'app/licenses/FFmpeg-README.txt':media_notice,
               'app/Lyria.exe':frozen / 'Lyria.exe', 'app/LyriaUpdater.exe':cs / 'LyriaUpdater.exe',
               'app/_internal/base_library.zip':frozen / '_internal' / 'base_library.zip'}
    for tree in ('desktop_qt', 'lyricsync'):
        prefix = 'app/_internal/' + tree + '/'
        current = {'app/' + p.relative_to(frozen).as_posix():p
                   for p in (frozen / '_internal' / tree).rglob('*') if p.is_file()}
        require(current.keys() == {name for name in entries if name.startswith(prefix)},
                f'Unexpected change to application file list in {tree}')
        for name, path in current.items():
            local = source_root / name.removeprefix('app/_internal/')
            if local.is_file():
                require(_sha256_file(path) == _sha256_file(local), 'Stale frozen data: ' + name)
        updated.update(current)
    require(updated.keys() <= entries.keys(), 'Untracked application file')
    require(all(p.is_file() for p in updated.values()), 'Missing application file')
    release_dir.mkdir(parents=True)
    app_zip, runtime_zip = release_dir/'app.zip', release_dir/'runtime.zip'
    shutil.copyfile(base/'runtime.zip', runtime_zip)
    require(_sha256_file(runtime_zip) == manifest_doc['packages']['runtime']['sha256'], 'Runtime copy failed')
    with zipfile.ZipFile(base/'app.zip') as base_zip, zipfile.ZipFile(app_zip, 'x') as archive:
        require(len(base_zip.namelist()) == len(entries) and set(base_zip.namelist()) == entries.keys(),
                'Base archive inventory mismatch')
        for name, record in entries.items():
            data = updated[name].read_bytes() if name in updated else base_zip.read(name)
            sha = hashlib.sha256(data).hexdigest()
            if record['sha256'] != sha:
                require(name in updated, 'Unexpected asset changed: ' + name)
                print('Updated:', name, flush=True)
            record.update(bytes=len(data), sha256=sha)
            info = zipfile.ZipInfo(name, ZIP_STAMP)
            info.create_system = 0
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    app_zip_sha = _sha256_file(app_zip)
    manifest_doc['packages']['app'].update(bytes=app_zip.stat().st_size, sha256=app_zip_sha, file_count=len(entries))
    manifest_doc.update(version='v0.7.3', display_version='v0.7.3 测试版')
    manifest_bytes = (json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_path = release_dir / "manifest.json"
    manifest_path.write_bytes(manifest_bytes)

    portable_zip = release_dir / "Lyria-v0.7.3-Portable-Windows-x64.zip"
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

    setup_exe = release_dir / "Lyria-v0.7.3-Beta-Setup-x64.exe"
    stub_bytes = setup_stub_exe.read_bytes()
    portable_size = portable_zip.stat().st_size
    portable_sha_raw = bytes.fromhex(_sha256_file(portable_zip))
    with setup_exe.open("wb") as out_f, portable_zip.open("rb") as pz_f:
        out_f.write(stub_bytes)
        shutil.copyfileobj(pz_f, out_f, 4 * 1024 * 1024)
        out_f.write(struct.pack("<16sQQ32s", b"LYRIA070SETUP\0\0\0", len(stub_bytes), portable_size, portable_sha_raw))

    patch_exe = release_dir / "Lyria-v0.7.3-Updater-x64.exe"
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
    require(manifest_path.read_bytes() == manifest_bytes, 'Package manifest differs from the generated target')
    payloads = [setup_exe, portable_zip, patch_exe, manifest_path, app_zip, runtime_zip]
    before = [_sha256_file(p) for p in payloads]
    verify_release(setup_exe, portable_zip, patch_exe, manifest_path, app_zip, work_dir)
    check_snapshot(source_root, work_dir, evidence['inputs'])
    require(before == [_sha256_file(p) for p in payloads], 'Package changed during verification')
    sums = ''.join(f'{_sha256_file(p)}  {p.name}\n' for p in payloads)
    (release_dir/'SHA256SUMS.txt').write_bytes(sums.encode('utf-8'))
    print(sums, flush=True)

if __name__ == '__main__':
    source_root = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('freeze', 'pack'))
    for opt in ('work', 'resources', 'reading', 'base', 'output'):
        ap.add_argument('--'+opt, type=Path, required=opt == 'work')
    args = ap.parse_args()
    if args.mode == 'freeze':
        freeze(source_root, args.resources.resolve(), args.reading.resolve(), args.work.resolve())
    else:
        pack(source_root, args.base.resolve(), args.work.resolve(), args.output.resolve())
