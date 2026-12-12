"""Release gates for Lyria's split Windows layout.

The freezer's unpatched media files and single-directory DirectML paths are
not the shipping tree. Inspect the assembled product, including the separate
accelerator, against the pinned base and the media build locks.
"""
from pathlib import Path
import gzip
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile

from build_v072_release import _sha256_file


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def isolated_env(home, *, packaged=False):
    home.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('LYRIA_', 'PYTHON', 'QT_', 'QML_', 'QSG_', 'PYTEST_'))}
    for name in ('TEMP', 'TMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
                 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME', 'LYRIA_STATE_DIR', 'LYRIA_PROFILES_DIR',
                 'MPLCONFIGDIR', 'HF_HOME', 'TORCH_HOME', 'NUMBA_CACHE_DIR', 'CUDA_CACHE_PATH'):
        path = home / {'TMP': 'TEMP', 'TMPDIR': 'TEMP', 'HOME': 'USERPROFILE'}.get(name, name)
        path.mkdir(exist_ok=True)
        env[name] = str(path)
    env.update(HOMEDRIVE=home.drive, HOMEPATH=env['HOME'][len(home.drive):], PYTHONUTF8='1',
               PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
               QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QML_DISABLE_DISK_CACHE='1',
               QT_ENABLE_HIGHDPI_SCALING='0', LYRIA_ALLOW_MULTI_INSTANCE='1',
               CUDA_CACHE_DISABLE='1', HF_HUB_OFFLINE='1')
    if packaged:
        env['PATH'] = os.pathsep.join(str(Path(env['WINDIR']) / n) for n in ('System32', ''))
    return env


def compare_bytes(stream, reference):
    with reference.open('rb') as expected:
        for block in iter(lambda: expected.read(4 * 1024 * 1024), b''):
            require(stream.read(len(block)) == block, f'Embedded bytes differ from {reference.name}')


def verify_wrappers(setup, portable, patch, manifest_bytes, app_zip, stubs):
    """Parse and verify both footers. Never run the installer."""
    footer = struct.Struct('<16sQQ32s')
    with setup.open('rb') as stream:
        stream.seek(-footer.size, os.SEEK_END)
        signature, start, length, digest = footer.unpack(stream.read())
        require(signature == b'LYRIA070SETUP\0\0\0' and length == portable.stat().st_size
                and digest.hex() == _sha256_file(portable), 'Setup payload mismatch')
        stream.seek(0)
        compare_bytes(stream, stubs / 'SetupStub.exe')
        require(stream.tell() == start and start + length + footer.size == setup.stat().st_size,
                'Incorrect Setup offsets')
        compare_bytes(stream, portable)
    footer = struct.Struct('<16sQQ32sQQ32s')
    with patch.open('rb') as stream:
        stream.seek(-footer.size, os.SEEK_END)
        signature, start, length, digest, pos, size, app_hash = footer.unpack(stream.read())
        require(signature == b'LYRIA070PATCH\0\0\0' and size == app_zip.stat().st_size
                and app_hash.hex() == _sha256_file(app_zip), 'Updater payload mismatch')
        stream.seek(0)
        compare_bytes(stream, stubs / 'PatchStub.exe')
        require(stream.tell() == start and start + length == pos
                and pos + size + footer.size == patch.stat().st_size, 'Incorrect updater offsets')
        compressed = stream.read(length)
        require(hashlib.sha256(compressed).digest() == digest and gzip.decompress(compressed) == manifest_bytes,
                'Incorrect updater manifest')
        compare_bytes(stream, app_zip)


def verify_archives(portable, manifest_bytes, root):
    """Each destination was also required to exist in the pinned base manifest."""
    doc = json.loads(manifest_bytes)
    files = {row['path']:row for row in doc['files']}
    require(len(files) == len(doc['files']) == len({n.casefold() for n in files}), 'Duplicate target')
    require(set(doc['packages']) == {r['group'] for r in files.values()} == {'app', 'runtime'},
            'Invalid package inventory')
    for group, package in doc['packages'].items():
        part = portable.parent / (group + '.zip')
        require(package['asset'] == part.name and part.stat().st_size == package['bytes']
                and _sha256_file(part) == package['sha256'], f'Bad package: {group}')
        with zipfile.ZipFile(part) as bundle:
            expected = {n for n, r in files.items() if r['group'] == group}
            require(len(bundle.infolist()) == len(expected) == package['file_count']
                    and set(bundle.namelist()) == expected, f'Unexpected {group} entries')
            for info in bundle.infolist():
                row = files[info.filename]
                with bundle.open(info) as src:
                    require(info.file_size == row['bytes']
                            and hashlib.file_digest(src, 'sha256').hexdigest() == row['sha256'],
                            f'Incorrect {group} entry: {info.filename}')
    root.mkdir()
    with zipfile.ZipFile(portable) as bundle:
        require(len(bundle.infolist()) == 1 + len(files)
                and set(bundle.namelist()) == set(files) | {'manifest.json'}
                and bundle.read('manifest.json') == manifest_bytes, 'Portable inventory mismatch')
        for info in bundle.infolist():
            target = root / info.filename
            require(target.resolve().is_relative_to(root) and not info.is_dir(), f'Bad path: {info.filename}')
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as src, target.open('xb') as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            if info.filename != 'manifest.json':
                row = files[info.filename]
                require(target.stat().st_size == row['bytes'] and _sha256_file(target) == row['sha256'],
                        f'Portable bytes differ: {info.filename}')
    return files


def postbuild(root, stage, files, work):
    sys.path.insert(0, str(stage))
    from tools import audit_portable_runtime as audit
    pre = json.loads((work / 'prebuild.json').read_bytes())
    spec = audit.manifest()
    app, dml = root / 'app', root / 'accelerators/directml'
    require(pre['phase'] == 'prebuild' and pre['technical_ok'] and not pre['errors']
            and pre['contract_sha256'] == _sha256_file(app / 'portable_runtime_manifest.json')
            == _sha256_file(stage / 'tools/portable_runtime_manifest.json'), 'Build contract mismatch')

    for component, patterns in spec['native_artifacts'].items():
        matches = []
        for pattern in patterns:
            if pattern.startswith('_internal/onnxruntime/'):
                matches.extend(dml.glob(pattern.removeprefix('_internal/')))
            else:
                matches.extend(app.glob(pattern))
        require(any(p.is_file() for p in matches), f'Missing native component: {component}')
    required = spec['required_package_data'] + ['_internal/' + p for p in spec['required_resources']]
    required += ['_internal/PySide6/qml/' + m + '/qmldir' for m in spec['qml_modules']]
    for name in required:
        require((app / name).stat().st_size > 0, f'Missing package data: {name}')
    for name in files:
        path = root / name
        if path.is_relative_to(app):
            rel = path.relative_to(app)
            reason = audit.excluded_qt_reason(rel, spec)
            require(not reason and not audit.is_optional_ocr_payload(rel), reason or f'Unexpected OCR asset: {rel}')
        if path.is_relative_to(app) or path.is_relative_to(dml):
            if path.suffix.lower() in ('.dll', '.exe', '.pyd'):
                error = audit.pe_x64_error(path)
                require(not error, f'{name}: {error}')

    locks = stage / 'packaging'
    media = json.loads((locks / 'runtime-security/runtime-lock.json').read_bytes())
    qt = json.loads((locks / 'media-security/release-lock.json').read_bytes())['qt']
    media_pins = {'resources/' + k:v['sha256'] for k, v in media['cli']['files'].items()}
    media_pins.update(media['pyav']['overlay']['files'])
    media_pins.update({'PySide6/' + k:v['sha256'] for k, v in qt['files'].items()})
    media_pins.update(qt['plugin']['matched'])
    for name, digest in media_pins.items():
        require(_sha256_file(app / '_internal' / name) == digest, f'Media lock mismatch: {name}')
    for name, digest in media['distribution_files'].items():
        if name.startswith('v0.6.4/licenses/'):
            notice = app / name.removeprefix('v0.6.4/')
            require(_sha256_file(notice) == digest, f'Incorrect component notice: {name}')

    evidence = dict(runtime_checks={}, errors=[], checked_files=len(files), media_pins=len(media_pins))
    # The MSYS2 notice and binary hashes above supersede the original static-build
    # "Version:" field expected by the environment-only prebuild check.
    audit.runtime_binary_checks(app / '_internal/resources', evidence)
    require(not evidence['errors'], f'Bundled exporter checks failed: {evidence["errors"]}')
    (work / 'postbuild.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print('Split postbuild verified:', len(files), 'targets,', len(media_pins), 'media locks', flush=True)


def smoke(root, work):
    app = root / 'app'
    home = work / 'smoke'
    env = isolated_env(home, packaged=True)
    report = home / 'report.json'
    subprocess.run([str(app / 'Lyria.exe'), '--video', str(app / 'examples/synthetic_mv.mp4'),
                    '--storage-dir', str(home / 'state'), '--self-check', str(report), '--exit-after', '4300'],
                   cwd=home, env=env, check=True, stdin=subprocess.DEVNULL,
                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=100)
    data = json.loads(report.read_bytes())
    require(data['app_version'] == 'v0.7.3 测试版' and data['ok'] and data['qml_loaded']
            and data['media_requested'] and data['sink_frame_valid'] and not data['tk_imported']
            and data['visible_frame_samples_match'] and data['media']['displayedFrame'] > 0,
            'Packaged QML or synthetic clip smoke check failed')
    print('Packaged clip verified:', data['app_version'], data['render_path'], data['sample_pixel_errors'], flush=True)


def verify_release(setup, portable, patch, manifest, app_zip, work):
    stubs = work / 'cs_bin'
    stage = work / 'stage_src'
    root = work / 'postbuild'
    manifest_bytes = manifest.read_bytes()
    verify_wrappers(setup, portable, patch, manifest_bytes, app_zip, stubs)
    files = verify_archives(portable, manifest_bytes, root)
    postbuild(root, stage, files, work)
    smoke(root, work)
