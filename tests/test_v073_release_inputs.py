"""Contracts for the lightweight, split-runtime Windows release path."""
from pathlib import Path
import importlib.util
import shutil

import pytest


@pytest.fixture
def builder(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / 'packaging'
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location('v073_builder', scripts / 'build_v073_release.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize('name', [
    'desktop_qt/assets/play.svg', 'README_QT.md', 'tools/portable_runtime_manifest.json',
    'packaging/build_v073_release.py', 'packaging/LyriaQt.spec', 'tests/test_v073_manual_preview.py',
])
def test_staged_input_digest_covers_resources_and_build_contracts(tmp_path, builder, name):
    src, stage = tmp_path/'project', tmp_path/'staging'
    (src/'packaging/updater').mkdir(parents=True)
    for rel in ('packaging/updater/app.manifest', 'packaging/LyriaQt.spec', name):
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'before')
    shutil.copytree(src, stage)
    frozen = builder.source_hash(src)
    assert frozen == builder.source_hash(stage)
    (stage / name).write_bytes(b'after')
    assert frozen != builder.source_hash(stage)
    (src / name).write_bytes(b'after')
    assert frozen != builder.source_hash(src)


def test_package_rejects_drift_in_staging_or_frozen_artifacts(tmp_path, builder):
    src = tmp_path / 'src'
    work = tmp_path / 'work'
    src.mkdir()
    (src / 'app_qt.py').write_bytes(b'before')
    shutil.copytree(src, work / 'stage_src')
    for rel in ['stage_src/resources/ffmpeg.exe', 'pyi_dist/Lyria/Lyria.exe', 'cs_bin/SetupStub.exe']:
        f = work / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b'before')
    inputs = builder.snapshot_inputs(src, work)
    builder.check_snapshot(src, work, inputs)
    for rel in ['stage_src/app_qt.py', 'stage_src/resources/ffmpeg.exe', 'pyi_dist/Lyria/Lyria.exe',
                'cs_bin/SetupStub.exe', '../src/app_qt.py']:
        f = work / rel
        f.write_bytes(b'drift')
        with pytest.raises(RuntimeError):
            builder.check_snapshot(src, work, inputs)
        f.write_bytes(b'before')


@pytest.mark.parametrize('edited', ['portable', 'runtime'])
def test_postbuild_checks_the_bytes_in_both_package_forms(tmp_path, builder, edited):
    from hashlib import sha256
    import json
    from zipfile import ZipFile
    from v073_verification import verify_archives

    doc = dict(files=[], packages={})
    for group in ['app', 'runtime']:
        path = tmp_path / (group + '.zip')
        name = group + '/item'
        data = group.encode()
        doc['files'].append(dict(path=name, group=group, sha256=sha256(data).hexdigest(), bytes=len(data)))
        with ZipFile(path, 'x') as bundle:
            bundle.writestr(name, data if group != edited else b'changed')
        doc['packages'][group] = dict(asset=path.name, file_count=1, bytes=path.stat().st_size,
                                      sha256=sha256(path.read_bytes()).hexdigest())
    manifest = json.dumps(doc).encode()
    portable = tmp_path / 'portable.zip'
    with ZipFile(portable, 'x') as bundle:
        bundle.writestr('manifest.json', manifest)
        for row in doc['files']:
            data = b'changed' if row['group'] == 'app' and edited == 'portable' else row['group'].encode()
            bundle.writestr(row['path'], data)
    with pytest.raises(RuntimeError, match='(Portable bytes differ|Incorrect runtime entry)'):
        verify_archives(portable, manifest, tmp_path/'extracted')
