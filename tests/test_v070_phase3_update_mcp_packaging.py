"""Phase 3 integration tests: #12 read-only fallback, MCP CSRF/offload, #10 SetupStub & in-place updater."""
from __future__ import annotations

from contextlib import closing
import gzip
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import winreg
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication
import pytest

from desktop_qt.controller import Bridge
from desktop_qt.software_update_dialog import UpdateController
from lyricsync import portable_profile, software_update, split_environment
from lyricsync.mcp_server import LyriaMcpServer, McpServerConfig
from lyricsync.model import Mapping, Translation

ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _delete_reg_tree(hive, subkey: str) -> None:
    try:
        with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_reg_tree(hive, f"{subkey}\\{child}")
        winreg.DeleteKey(hive, subkey)
    except OSError:
        pass


def _make_zip(path: Path, members: dict[str, bytes]) -> tuple[bytes, str]:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(members.items()):
            zf.writestr(name, data)
    raw = path.read_bytes()
    return raw, _sha256_bytes(raw)


def _compile_cs(sources: list[Path], out_exe: Path, *, defines: list[str] | None = None) -> None:
    assert CSC.is_file(), f"csc.exe not found at {CSC}"
    cmd = [
        str(CSC),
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
        "/win32manifest:" + str(ROOT / "packaging/updater/app.manifest"),
        "/out:" + str(out_exe),
    ]
    for d in defines or []:
        cmd.append(f"/define:{d}")
    cmd.extend(str(s) for s in sources)
    res = subprocess.run(cmd, cwd=out_exe.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert res.returncode == 0, f"csc.exe failed:\n{res.stdout}\n{res.stderr}"


def test_split_environment_and_portable_profile_fallback_when_install_dir_readonly(tmp_path, monkeypatch):
    ro_install = tmp_path / "ProgramFilesRo" / "Lyria"
    fake_exe = ro_install / "app" / "Lyria.exe"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_bytes(b"MZ")

    user_local = tmp_path / "UserLocalAppData"
    saved_env = os.environ.copy()
    try:
        for k in ("LYRIA_STATE_DIR", "LYRIA_PROFILES_DIR", "LYRIA_STORAGE_DIR", "TEMP", "TMP", "TMPDIR", "APPDATA",
                  "NUMBA_CACHE_DIR", "HF_HOME", "TORCH_HOME", "XDG_CACHE_HOME", "MPLCONFIGDIR", "CUDA_CACHE_PATH"):
            os.environ.pop(k, None)
        os.environ["LOCALAPPDATA"] = str(user_local)
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(fake_exe))

        orig_can_write = split_environment._can_write_directory
        monkeypatch.setattr(
            split_environment,
            "_can_write_directory",
            lambda d: False if Path(d).parent == ro_install else orig_can_write(d),
        )

        split_environment.initialize()
        app_name = portable_profile.application_name()
        expected_user_root = user_local / "Lyria" / app_name
        assert Path(os.environ["LYRIA_STATE_DIR"]) == expected_user_root / "state"
        assert Path(os.environ["LYRIA_PROFILES_DIR"]) == expected_user_root / "profiles"
        assert Path(os.environ["LYRIA_STORAGE_DIR"]) == expected_user_root / "profiles" / app_name
        assert (expected_user_root / "state" / "tmp").is_dir()

        # Also test default_portable_storage independent fallback if env cleared and install root denies write
        os.environ.pop("LYRIA_STORAGE_DIR", None)
        os.environ.pop("LYRIA_PROFILES_DIR", None)
        monkeypatch.setattr(portable_profile, "package_root", lambda: ro_install)
        orig_open = Path.open

        def _deny_ro_probe(self, *args, **kwargs):
            if self.parent == ro_install and self.name.startswith(".lyria-profile-probe-"):
                raise PermissionError("Simulated read-only Program Files")
            return orig_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", _deny_ro_probe)
        storage = portable_profile.default_portable_storage()
        assert Path(storage) == expected_user_root / "profiles" / app_name
    finally:
        os.environ.clear()
        os.environ.update(saved_env)


def test_mcp_origin_and_content_type_csrf_guards_and_key_name():
    server = LyriaMcpServer(McpServerConfig(port=0, read_only=True), lambda n, a: {"ok": True})
    server.start()
    try:
        uri = urlsplit(server.endpoint_url)
        assert server.client_config_snippet("cursor")["mcpServers"].get("lyria") is not None

        def send(body: bytes, headers: dict[str, str]):
            with closing(HTTPConnection(uri.hostname, uri.port, timeout=5)) as conn:
                conn.request("POST", uri.path, body=body, headers=headers)
                with conn.getresponse() as resp:
                    return resp.status, resp.read()

        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")

        # Cross-origin / null origin rejected with 403
        assert send(payload, {"Origin": "https://evil.example", "Content-Type": "application/json"})[0] == 403
        assert send(payload, {"Origin": "null", "Content-Type": "application/json"})[0] == 403
        assert send(payload, {"Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"})[0] == 403

        # Wrong Content-Type rejected with 415
        assert send(payload, {"Content-Type": "text/plain"})[0] == 415

        # Valid same-origin + application/json succeeds
        st, raw = send(
            payload,
            {
                "Origin": f"http://127.0.0.1:{uri.port}",
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "application/json; charset=utf-8",
            },
        )
        assert st == 200 and json.loads(raw)["result"] == {}
    finally:
        server.stop()


def test_mcp_hardsub_runs_off_gui_thread(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    bridge = Bridge(storage_dir=tmp_path / "mcp_offload")
    try:
        p = bridge.document.project
        p.video = dict(width=1280, height=720, duration=4.0)
        src_vid = tmp_path / "src.mp4"
        src_vid.write_bytes(b"fake-video")
        p.inputs["video"] = str(src_vid)
        p.translations = [Translation("t0", "测试字幕")]
        p.mappings = [Mapping("m0", ["t0"], start=0.2, end=1.8, confirmed=True)]
        bridge._changed()

        ui_thread = QThread.currentThread()
        observed = {}

        def fake_burn(project, **kwargs):
            observed["same_as_ui_thread"] = (QThread.currentThread() == ui_thread)
            observed["has_cancel_event"] = kwargs.get("cancel_event") is not None
            return {"output_path": kwargs["output_path"], "ok": True}

        monkeypatch.setattr("lyricsync.hardsub_burn.burn_hardsub_video", fake_burn)
        out_vid = tmp_path / "out.mp4"

        result_holder = {}
        err_holder = {}

        def worker():
            try:
                result_holder["res"] = bridge._mcp_bridge._dispatch_from_worker(
                    "lyria_export_hardsub_video",
                    {"output_path": str(out_vid)},
                )
            except BaseException as exc:
                err_holder["err"] = exc

        t = threading.Thread(target=worker)
        t.start()
        while t.is_alive():
            app.processEvents()
            time.sleep(0.01)
        t.join(timeout=2)

        assert "err" not in err_holder, repr(err_holder.get("err"))
        assert result_holder["res"]["ok"] is True
        assert observed["same_as_ui_thread"] is False
        assert observed["has_cancel_event"] is True
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(app)


def test_software_update_proxy_and_incremental_controller(tmp_path):
    # Verify _page uses proxy-aware opener and incremental metadata is parsed
    seen_urls = []

    class FakeResp:
        status = 200
        def __init__(self, data: bytes):
            self._data = data
        def read(self, _n=-1):
            return self._data
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class FakeOpener:
        def open(self, req, timeout=6):
            seen_urls.append(req.full_url)
            tag = "v0.7.0"
            body = json.dumps([{
                "tag_name": tag,
                "draft": False,
                "prerelease": True,
                "body": "v0.7.0 测试更新说明",
                "assets": [
                    {
                        "name": f"Lyria-{tag}-Beta-Setup-x64.exe",
                        "state": "uploaded",
                        "browser_download_url": software_update.installer_url(tag, f"Lyria-{tag}-Beta-Setup-x64.exe"),
                    },
                    {
                        "name": "manifest.json",
                        "state": "uploaded",
                        "browser_download_url": software_update.release_asset_url(tag, "manifest.json"),
                    },
                    {
                        "name": "app.zip",
                        "state": "uploaded",
                        "browser_download_url": software_update.release_asset_url(tag, "app.zip"),
                    },
                    {
                        "name": "runtime.zip",
                        "state": "uploaded",
                        "browser_download_url": software_update.release_asset_url(tag, "runtime.zip"),
                    },
                ],
            }]).encode("utf-8")
            return FakeResp(body)

    rows = software_update._page(1, opener=FakeOpener())
    assert seen_urls == ["https://api.github.com/repos/YukokuSuzuko/Lyria/releases?per_page=100&page=1"]
    status = software_update.select_release(rows, current="v0.6.4")
    assert status.state == "available"
    assert status.manifest_url.endswith("/v0.7.0/manifest.json")
    assert status.app_zip_url.endswith("/v0.7.0/app.zip")
    assert status.runtime_zip_url.endswith("/v0.7.0/runtime.zip")

    # Verify UpdateController launches copied LyriaUpdater.exe from temp
    app = QApplication.instance() or QApplication([])
    bridge = Bridge(storage_dir=tmp_path / "upd_ctrl")
    launched = []
    fake_updater = tmp_path / "LyriaUpdater.exe"
    fake_updater.write_bytes(b"MZ-updater")
    try:
        ctrl = UpdateController(
            bridge,
            updater_locator=lambda: fake_updater,
            launcher=lambda cmd: launched.append(cmd),
        )
        ctrl.status = status
        assert ctrl.can_in_app_update() is True
        assert ctrl.apply_in_place_update(install_root=tmp_path / "install_root", exit_after_launch=False) is True
        assert len(launched) == 1
        cmd = launched[0]
        # Must be copied into a temp directory, not locked inside install_root
        assert Path(cmd[0]).name == "LyriaUpdater.exe"
        assert Path(cmd[0]).resolve() != fake_updater.resolve()
        assert Path(cmd[0]).is_file()
        assert "--mode" in cmd and "in-app" in cmd
        assert "--manifest-url" in cmd and status.manifest_url in cmd
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(app)


def test_real_csharp_updater_patch064_rollback_and_setupstub(tmp_path):
    build_dir = tmp_path / "cs_bin"
    build_dir.mkdir()
    safe_cs = ROOT / "packaging/updater/SafeFiles.cs"
    updater_cs = ROOT / "packaging/updater/LyriaUpdater.cs"
    setup_cs = ROOT / "packaging/media-security/setup/SetupStub.cs"

    updater_exe = build_dir / "LyriaUpdater.exe"
    patch_stub_exe = build_dir / "PatchStub.exe"
    setup_stub_exe = build_dir / "SetupStub.exe"
    _compile_cs([safe_cs, updater_cs], updater_exe)
    _compile_cs([safe_cs, updater_cs], patch_stub_exe, defines=["PATCH_FROM_064"])
    _compile_cs([safe_cs, setup_cs], setup_stub_exe)

    # Prepare synthetic v0.7.0 app & runtime files (including static app/_internal runtime reuse)
    app_exe_bytes = b"MZ-LYRIA-070-APP"
    app_exe_071_bytes = b"MZ-LYRIA-071-APP-SLIM"
    retired_old_bytes = b"RETIRED-064-FFMPEG-OLD"
    old_main_bytes = b"MZ-LYRIA-064-OLD"
    qt_static_bytes = b"QT6CORE-STATIC-RUNTIME-DLL"
    rt_bytes = b"RUNTIME-SHARED-LIB"
    rt_manifest_bytes = json.dumps({"schema": 1, "python": "3.12.15"}).encode("utf-8")

    app_zip = tmp_path / "app.zip"
    _, app_zip_sha = _make_zip(app_zip, {
        "app/Lyria.exe": app_exe_bytes,
        "app/_internal/core.txt": b"core-v070",
    })
    rt_zip = tmp_path / "runtime.zip"
    _, rt_zip_sha = _make_zip(rt_zip, {
        "app/_internal/PySide6/Qt6Core.dll": qt_static_bytes,
        "shared-runtime/lyria-shared-runtime.json": rt_manifest_bytes,
        "shared-runtime/python.dll": rt_bytes,
    })

    manifest_doc = {
        "schema": 1,
        "version": "v0.7.0",
        "display_version": "v0.7.0 测试版",
        "entry_exe": "app/Lyria.exe",
        "updater_exe": "app/LyriaUpdater.exe",
        "packages": {
            "app": {"asset": "app.zip", "bytes": app_zip.stat().st_size, "sha256": app_zip_sha, "file_count": 2},
            "runtime": {
                "asset": "runtime.zip",
                "bytes": rt_zip.stat().st_size,
                "sha256": rt_zip_sha,
                "file_count": 3,
                "runtime_pin_sha256": _sha256_bytes(rt_manifest_bytes),
                "directml_pin_sha256": "",
            },
        },
        "files": [
            {"path": "app/Lyria.exe", "group": "app", "bytes": len(app_exe_bytes), "sha256": _sha256_bytes(app_exe_bytes)},
            {"path": "app/_internal/core.txt", "group": "app", "bytes": 9, "sha256": _sha256_bytes(b"core-v070")},
            {"path": "app/_internal/PySide6/Qt6Core.dll", "group": "runtime", "bytes": len(qt_static_bytes), "sha256": _sha256_bytes(qt_static_bytes)},
            {"path": "shared-runtime/lyria-shared-runtime.json", "group": "runtime", "bytes": len(rt_manifest_bytes), "sha256": _sha256_bytes(rt_manifest_bytes)},
            {"path": "shared-runtime/python.dll", "group": "runtime", "bytes": len(rt_bytes), "sha256": _sha256_bytes(rt_bytes)},
        ],
    }
    manifest_bytes = (json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_bytes(manifest_bytes)

    # Helper to populate an existing v0.6.4 directory (with static PySide6/Qt6Core.dll)
    def seed_064(target: Path) -> None:
        (target / "v0.6.4/_internal/cv2").mkdir(parents=True, exist_ok=True)
        (target / "v0.6.4/_internal/PySide6").mkdir(parents=True, exist_ok=True)
        (target / "v0.6.4/Lyria.exe").write_bytes(old_main_bytes)
        (target / "v0.6.4/_internal/PySide6/Qt6Core.dll").write_bytes(qt_static_bytes)
        (target / "v0.6.4/_internal/cv2/opencv_videoio_ffmpeg500_64.dll").write_bytes(retired_old_bytes)
        (target / "shared-runtime").mkdir(parents=True, exist_ok=True)
        (target / "shared-runtime/lyria-shared-runtime.json").write_bytes(rt_manifest_bytes)
        (target / "shared-runtime/python.dll").write_bytes(rt_bytes)
        (target / "profiles/user_note.txt").parent.mkdir(parents=True, exist_ok=True)
        (target / "profiles/user_note.txt").write_text("KEEP-ME-USER-DATA", encoding="utf-8")
        old_base = {
            "version": "0.6.4",
            "files": [
                {"path": "v0.6.4/Lyria.exe", "bytes": len(old_main_bytes), "sha256": _sha256_bytes(old_main_bytes)},
                {"path": "v0.6.4/_internal/PySide6/Qt6Core.dll", "bytes": len(qt_static_bytes), "sha256": _sha256_bytes(qt_static_bytes)},
                {"path": "v0.6.4/_internal/cv2/opencv_videoio_ffmpeg500_64.dll", "bytes": len(retired_old_bytes), "sha256": _sha256_bytes(retired_old_bytes)},
                {"path": "shared-runtime/lyria-shared-runtime.json", "bytes": len(rt_manifest_bytes), "sha256": _sha256_bytes(rt_manifest_bytes)},
                {"path": "shared-runtime/python.dll", "bytes": len(rt_bytes), "sha256": _sha256_bytes(rt_bytes)},
            ],
        }
        (target / "base-files.json").write_text(json.dumps(old_base), encoding="utf-8")

    # 1. Test isolated Uninstall registry refresh + in-place upgrade via LyriaUpdater.exe --mode local
    install_a = tmp_path / "install_a"
    seed_064(install_a)
    test_reg_root = rf"SOFTWARE\LyriaTestUpdater\{os.getpid()}\Uninstall"
    test_reg_entry = rf"{test_reg_root}\Lyria064"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, test_reg_entry, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Lyria v0.6.4 测试版")
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, "0.6.4")
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_a))
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(install_a / "v0.6.4" / "Lyria.exe") + ",0")

    try:
        res = subprocess.run([
            str(updater_exe), "--mode", "local",
            "--install-root", str(install_a),
            "--manifest", str(manifest_file),
            "--app-zip", str(app_zip),
            "--registry-subkey", test_reg_root,
            "--silent",
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert res.returncode == 0, res.stdout + res.stderr

        assert (install_a / "app/Lyria.exe").read_bytes() == app_exe_bytes
        assert (install_a / "app/_internal/core.txt").read_bytes() == b"core-v070"
        assert (install_a / "app/_internal/PySide6/Qt6Core.dll").read_bytes() == qt_static_bytes
        assert (install_a / "manifest.json").is_file()
        assert not (install_a / "v0.6.4").exists()
        assert not (install_a / "base-files.json").exists()
        assert (install_a / "profiles/user_note.txt").read_text(encoding="utf-8") == "KEEP-ME-USER-DATA"

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, test_reg_entry) as key:
            assert winreg.QueryValueEx(key, "DisplayVersion")[0] == "0.7.0"
            assert "0.7.0" in winreg.QueryValueEx(key, "DisplayName")[0]
            assert winreg.QueryValueEx(key, "DisplayIcon")[0].endswith(r"app\Lyria.exe,0")

        # 1b. Second in-place slim update (0.7.0 -> 0.7.1) with only app.zip (runtime skipped via IsRuntimeUpToDate)
        app_zip_071 = tmp_path / "app_071.zip"
        _, app_071_sha = _make_zip(app_zip_071, {
            "app/Lyria.exe": app_exe_071_bytes,
            "app/_internal/core.txt": b"core-v071",
        })
        mf_071 = dict(manifest_doc)
        mf_071["version"] = "v0.7.1"
        mf_071["display_version"] = "v0.7.1 测试版"
        mf_071["packages"] = {
            "app": {"asset": "app.zip", "bytes": app_zip_071.stat().st_size, "sha256": app_071_sha, "file_count": 2},
            "runtime": manifest_doc["packages"]["runtime"],
        }
        mf_071["files"] = [
            {"path": "app/Lyria.exe", "group": "app", "bytes": len(app_exe_071_bytes), "sha256": _sha256_bytes(app_exe_071_bytes)},
            {"path": "app/_internal/core.txt", "group": "app", "bytes": 9, "sha256": _sha256_bytes(b"core-v071")},
            manifest_doc["files"][2],
            manifest_doc["files"][3],
            manifest_doc["files"][4],
        ]
        mf_071_file = tmp_path / "manifest_071.json"
        mf_071_file.write_bytes(json.dumps(mf_071, ensure_ascii=False, indent=2).encode("utf-8"))
        res_071 = subprocess.run([
            str(updater_exe), "--mode", "local",
            "--install-root", str(install_a),
            "--manifest", str(mf_071_file),
            "--app-zip", str(app_zip_071),
            "--registry-subkey", test_reg_root,
            "--silent",
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert res_071.returncode == 0, res_071.stdout + res_071.stderr
        assert (install_a / "app/Lyria.exe").read_bytes() == app_exe_071_bytes
        assert (install_a / "app/_internal/PySide6/Qt6Core.dll").read_bytes() == qt_static_bytes
        assert (install_a / "shared-runtime/python.dll").read_bytes() == rt_bytes
    finally:
        _delete_reg_tree(winreg.HKEY_CURRENT_USER, rf"SOFTWARE\LyriaTestUpdater\{os.getpid()}")

    # 2. Test automatic rollback when an old managed file is locked exclusively during commit
    install_rb = tmp_path / "install_rollback"
    seed_064(install_rb)
    locked_target = install_rb / "v0.6.4/_internal/cv2/opencv_videoio_ffmpeg500_64.dll"
    with open(locked_target, "rb") as _locked_handle:
        res_rb = subprocess.run([
            str(updater_exe), "--mode", "local",
            "--install-root", str(install_rb),
            "--manifest", str(manifest_file),
            "--app-zip", str(app_zip),
            "--silent",
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert res_rb.returncode != 0

    # Original v0.6.4 tree must remain completely intact (no partial state, no temp backup/stage)
    assert (install_rb / "v0.6.4/Lyria.exe").read_bytes() == old_main_bytes
    assert (install_rb / "v0.6.4/_internal/PySide6/Qt6Core.dll").read_bytes() == qt_static_bytes
    assert (install_rb / "base-files.json").is_file()
    assert not (install_rb / "app/Lyria.exe").exists()
    assert not list(install_rb.glob(".lyria-update-*"))

    # 3. Test one-time Update-from-0.6.4.exe embedded trailer payload (with gzip manifest)
    patch_exe = build_dir / "Lyria-v0.7.0-Update-from-0.6.4.exe"
    stub_bytes = patch_stub_exe.read_bytes()
    mf_gz = gzip.compress(manifest_bytes, compresslevel=9)
    mf_off = len(stub_bytes)
    app_off = mf_off + len(mf_gz)
    app_raw = app_zip.read_bytes()
    trailer = struct.pack(
        "<16sQQ32sQQ32s",
        b"LYRIA070PATCH\0\0\0",
        mf_off, len(mf_gz), hashlib.sha256(mf_gz).digest(),
        app_off, len(app_raw), hashlib.sha256(app_raw).digest(),
    )
    patch_exe.write_bytes(stub_bytes + mf_gz + app_raw + trailer)

    install_p = tmp_path / "install_patch064"
    seed_064(install_p)
    res_p = subprocess.run(
        [str(patch_exe), "--dir", str(install_p / "v0.6.4"), "--silent"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res_p.returncode == 0, res_p.stdout + res_p.stderr
    assert (install_p / "app/Lyria.exe").read_bytes() == app_exe_bytes
    assert (install_p / "app/_internal/PySide6/Qt6Core.dll").read_bytes() == qt_static_bytes
    assert not (install_p / "v0.6.4").exists()
    assert (install_p / "profiles/user_note.txt").read_text(encoding="utf-8") == "KEEP-ME-USER-DATA"

    # 4. Test SetupStub.exe #10 retired managed file cleanup while preserving user notes
    full_zip = tmp_path / "full_portable.zip"
    full_raw, _ = _make_zip(full_zip, {
        "manifest.json": manifest_bytes,
        "app/Lyria.exe": app_exe_bytes,
        "app/_internal/core.txt": b"core-v070",
        "app/_internal/PySide6/Qt6Core.dll": qt_static_bytes,
        "shared-runtime/lyria-shared-runtime.json": rt_manifest_bytes,
        "shared-runtime/python.dll": rt_bytes,
    })
    setup_exe = build_dir / "Lyria-v0.7.0-Beta-Setup-x64.exe"
    s_stub = setup_stub_exe.read_bytes()
    s_footer = struct.pack("<16sQQ32s", b"LYRIA070SETUP\0\0\0", len(s_stub), len(full_raw), hashlib.sha256(full_raw).digest())
    setup_exe.write_bytes(s_stub + full_raw + s_footer)

    install_s = tmp_path / "install_setup_overlap"
    seed_064(install_s)
    res_s = subprocess.run(
        [str(setup_exe), "--silent", "--dir", str(install_s)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res_s.returncode == 0, res_s.stdout + res_s.stderr
    assert (install_s / "app/Lyria.exe").read_bytes() == app_exe_bytes
    assert not (install_s / "v0.6.4").exists()
    assert not (install_s / "base-files.json").exists()
    assert (install_s / "profiles/user_note.txt").read_text(encoding="utf-8") == "KEEP-ME-USER-DATA"
