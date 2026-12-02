#!/bin/sh
# Builds FFmpeg and FFprobe 9.1 for Apple Silicon Macs as LGPL shared libraries, into
# mediaflo/vendor/ffprobe/macos-arm64, the way MediaFlo bundles them on Linux and Windows. FFmpeg-Builds, where those
# come from, publishes no macOS builds. Runs on macOS with Xcode's command line tools. The source is FFmpeg's n9.1 tag,
# checked against its commit; nothing outside macOS itself is linked, and no GPL parts are enabled.
set -eu

TAG=n9.1
COMMIT=74e4393595cf2b5857f0da925c4e0dd74ea306e5
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
WORK=$ROOT/build/macos/ffmpeg
TARGET=$ROOT/mediaflo/vendor/ffprobe/macos-arm64

rm -rf "$WORK" "$TARGET"
mkdir -p "$WORK"
git clone --quiet --depth 1 --branch "$TAG" https://github.com/FFmpeg/FFmpeg.git "$WORK/source"
actual=$(git -C "$WORK/source" rev-parse HEAD)
if [ "$actual" != "$COMMIT" ]; then
    echo "FFmpeg $TAG is commit $actual, not the expected $COMMIT." >&2
    exit 1
fi

cd "$WORK/source"
# The libraries are found through the programs' rpath, ../lib beside bin, so the folder works wherever it is copied.
./configure --prefix="$WORK/install" --arch=arm64 --enable-shared --disable-static --disable-doc --disable-debug \
    --disable-ffplay --disable-autodetect --enable-zlib --enable-bzlib --enable-iconv --enable-videotoolbox \
    --enable-audiotoolbox --install-name-dir=@rpath --extra-ldflags="-Wl,-rpath,@loader_path/../lib"
make -j"$(sysctl -n hw.ncpu)"
make install

mkdir -p "$TARGET/bin" "$TARGET/lib"
cp "$WORK/install/bin/ffmpeg" "$WORK/install/bin/ffprobe" "$TARGET/bin/"
cp -a "$WORK/install/lib/"*.dylib "$TARGET/lib/"
cat LICENSE.md COPYING.LGPLv2.1 > "$TARGET/LICENSE.txt"
"$TARGET/bin/ffprobe" -version | head -1 | tee "$TARGET/VERSION.txt"

# Anything linked from outside macOS or this folder would be missing on other Macs.
if otool -L "$TARGET/bin/ffmpeg" "$TARGET/bin/ffprobe" "$TARGET"/lib/*.dylib | grep -v -E '^[^[:space:]]|@rpath/|/usr/lib/|/System/Library/' | grep -q .; then
    otool -L "$TARGET/bin/ffmpeg" "$TARGET/bin/ffprobe" "$TARGET"/lib/*.dylib >&2
    echo "FFmpeg links a library from outside macOS or the bundle." >&2
    exit 1
fi
