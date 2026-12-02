#!/usr/bin/env bash
# MSYS2 Bash launched from an x64 MSVC Native Tools prompt.
set -euo pipefail
if [[ $# != 3 ]]; then
  echo "usage: build_qt_ffmpeg.sh FFMPEG-7.1.5.tar.xz zlib-1.3.1.tar.gz NEW-WORK-DIR" >&2
  exit 2
fi
ffmpeg=$(realpath "$1")
zlib=$(realpath "$2")
work=$(realpath -m "$3")
mkdir "$work"
cd "$work"
printf '%s  %s\n' de668509caf9e35e3cd162473441fdb29538c6d96ed080292b3cf9e6fc5d558f "$ffmpeg" \
               9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23 "$zlib" | sha256sum -c -
tar -xf "$ffmpeg"
tar -xf "$zlib"
# Keep the MSVC linker ahead of the MSYS coreutils program of the same name.
msvc=$(dirname "$(command -v cl.exe)")
export PATH="$msvc:$PATH"
cmake -S zlib-1.3.1 -B zbuild -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=cl -DZLIB_BUILD_EXAMPLES=OFF
cmake --build zbuild --target zlibstatic
mkdir -p zdep/include zdep/lib ffbuild
cp zlib-1.3.1/zlib.h zbuild/zconf.h zdep/include/
cp zbuild/zlibstatic.lib zdep/lib/zlib.lib
inc=$(cygpath -m "$work/zdep/include")
libs=$(cygpath -m "$work/zdep/lib")
cd ffbuild
"$work/ffmpeg-7.1.5/configure" --prefix="$work/install" \
  --disable-programs --disable-doc --disable-debug --enable-network --disable-lzma \
  --enable-pic --disable-vulkan --disable-v4l2-m2m --disable-decoder=truemotion1 \
  --disable-avdevice --disable-avfilter --enable-zlib --extra-cflags="-I\"$inc\"" \
  --extra-ldflags="-LIBPATH:\"$libs\"" --toolchain=msvc --enable-shared --disable-static
make -j"$(nproc)"
make install
