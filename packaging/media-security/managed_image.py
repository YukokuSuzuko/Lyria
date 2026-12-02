"""Restore the recorded identifiers emitted by the .NET Framework C# compiler."""
import os
from pathlib import Path
import struct
import subprocess
import uuid

from release_inputs import HERE, LOCK, check_file, require


def compile_image(source_args, output, icon=None, bundle=None):
    system = Path(os.environ["WINDIR"])
    compiler = system / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    args = [str(compiler), "/nologo", "/target:winexe", "/platform:x64"]
    args += ["/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.IO.Compression.dll"]
    if icon:
        args += ["/win32icon:" + str(icon), "/r:System.IO.Compression.FileSystem.dll"]
    if bundle:
        args += ["/optimize+", "/utf8output", "/win32manifest:" + str(HERE / "autofind/app.manifest"),
                 "/resource:" + str(bundle) + ",Lyria.Bundle"]
    subprocess.run([*args, "/out:" + str(output), *map(str, source_args)], cwd=output.parent, check=True)


def restore_identity(path, profile, build_identity=None):
    data = bytearray(path.read_bytes())
    pe = struct.unpack_from("<I", data, 0x3c)[0]
    require(data[pe:pe + 4] == b"PE\0\0", "Missing PE header")
    optional = pe + 24
    require(struct.unpack_from("<H", data, optional)[0] == 0x20b, "Expected x64 PE")
    require(data[optional + 112 + 8 * 4:optional + 112 + 8 * 5] == bytes(8), "Signed input image")
    meta = data.index(b"BSJB")
    length = struct.unpack_from("<I", data, meta + 12)[0]
    entry = meta + ((16 + length + 3) & ~3)
    count = struct.unpack_from("<H", data, entry + 2)[0]
    entry += 4
    for _ in range(count):
        offset, size = struct.unpack_from("<II", data, entry)
        end = data.index(0, entry + 8)
        name = data[entry + 8:end]
        entry = (end + 4) & ~3
        if name == b"#GUID":
            require(size == 16, "Unexpected module GUID table")
            identity = LOCK["managed_builds"][profile] if build_identity is None else build_identity
            struct.pack_into("<I", data, pe + 8, identity["coff_timestamp"])
            current = uuid.UUID(bytes_le=bytes(data[meta + offset:meta + offset + 16]))
            expected = uuid.UUID(bytes_le=bytes.fromhex(identity["module_guid_le"]))
            # C# also incorporates its MVID into generated private implementation type names.
            data = data.replace(str(current).upper().encode("ascii"), str(expected).upper().encode("ascii"))
            data[meta + offset:meta + offset + 16] = expected.bytes_le
            path.write_bytes(data)
            return
    raise ValueError("Missing CLI GUID stream")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Compile and verify the original Windows Setup stub")
    parser.add_argument("--output", type=Path, required=True, help="New directory for SetupStub.exe")
    work = parser.parse_args().output.resolve()
    work.mkdir(parents=True, exist_ok=False)
    stub = work / "SetupStub.exe"
    compile_image([HERE / "setup/SetupStub.cs"], stub, icon=HERE.parents[1] / "desktop_qt/assets/app/lyria.ico")
    restore_identity(stub, "setup")
    print(check_file(stub, LOCK["baseline"]["setup_stub"]), stub.name)


if __name__ == "__main__":
    main()
