from pathlib import Path
import os
import sys


def _can_write_directory(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f'.lyria-write-probe-{os.getpid()}'
        with probe.open('xb') as handle:
            handle.write(b'1')
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _within_museum_tree(target: Path, install: Path) -> bool:
    from .portable_profile import is_museum_archive
    if not is_museum_archive(install):
        return False
    try:
        res_target = target.resolve()
        res_install = install.resolve()
    except OSError:
        res_target = target.absolute()
        res_install = install.absolute()
    museum_root = res_install.parent
    for root in (res_install, museum_root):
        if res_target == root or root in res_target.parents:
            return True
    return False


def initialize():
    sys.dont_write_bytecode = True
    install = Path(sys.executable).resolve().parent.parent
    user_local = os.environ.get('LOCALAPPDATA', '').strip() or str(Path.home() / 'AppData' / 'Local')
    from .portable_profile import is_museum_archive, external_museum_data_dir, application_name
    in_museum = is_museum_archive(install)
    override = os.environ.get('LYRIA_STATE_DIR', '').strip()
    if override and not _within_museum_tree(Path(override), install):
        state = Path(override)
    elif in_museum:
        ext_root = external_museum_data_dir(install)
        state = ext_root / 'state'
        os.environ['LYRIA_STATE_DIR'] = str(state)
        if not os.environ.get('LYRIA_PROFILES_DIR', '').strip():
            os.environ['LYRIA_PROFILES_DIR'] = str(ext_root / 'profiles')
        if not os.environ.get('LYRIA_STORAGE_DIR', '').strip():
            os.environ['LYRIA_STORAGE_DIR'] = str(ext_root / 'profiles' / application_name())
    else:
        candidate = install / 'state'
        if _can_write_directory(candidate):
            state = candidate
        else:
            user_root = Path(user_local) / 'Lyria' / application_name()
            state = user_root / 'state'
            if not os.environ.get('LYRIA_PROFILES_DIR', '').strip():
                os.environ['LYRIA_PROFILES_DIR'] = str(user_root / 'profiles')
            if not os.environ.get('LYRIA_STORAGE_DIR', '').strip():
                os.environ['LYRIA_STORAGE_DIR'] = str(user_root / 'profiles' / application_name())
            os.environ['LYRIA_STATE_DIR'] = str(state)
    for key, name in {'TEMP': 'tmp', 'TMP': 'tmp', 'TMPDIR': 'tmp', 'APPDATA': 'roaming', 'LOCALAPPDATA': 'local', 'NUMBA_CACHE_DIR': 'numba', 'HF_HOME': 'hf', 'TORCH_HOME': 'torch', 'XDG_CACHE_HOME': 'cache', 'MPLCONFIGDIR': 'mpl', 'CUDA_CACHE_PATH': 'cuda'}.items():
        old = os.environ.get(key, '')
        if old and Path(old).is_absolute() and Path(old).drive.lower() == install.drive.lower():
            continue
        folder = state / name
        folder.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(folder)
    os.environ.update(QML_DISABLE_DISK_CACHE='1', CUDA_CACHE_DISABLE='1', HF_HUB_DISABLE_TELEMETRY='1')

