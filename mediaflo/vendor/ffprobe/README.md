# FFprobe and FFmpeg third-party notices

MediaFlo uses FFprobe from the [FFmpeg project](https://ffmpeg.org/) to read
media properties, and FFmpeg to take frames from videos as artwork. FFmpeg
comes from the same release archives as FFprobe, listed below, and uses the
same shared libraries. These builds are distributed under the GNU Lesser General
Public License, version 3. The license text is included as `LICENSE.txt` in
each platform directory, with the referenced [GNU GPL version 3](GPL-3.0.txt).
The FFmpeg shared libraries remain replaceable independently of MediaFlo.

The binaries are the LGPL shared builds published by
[FFmpeg-Builds](https://github.com/FFmpeg-Builds/FFmpeg-Builds), built on
December 2, 2026. Both report FFmpeg version
`n9.1-7-gb19b76de55-20261202`, from the FFmpeg 9.1 release branch. The FFmpeg
source is available at
[commit b19b76de55](https://github.com/FFmpeg/FFmpeg/tree/b19b76de5528db185d0887a931957afbb16d3194),
and the build scripts and dependency recipes are available from the
[FFmpeg-Builds repository](https://github.com/FFmpeg-Builds/FFmpeg-Builds/tree/451e14d68f79cb7aa7916ff7f50961fc306ffb1f).
Run the bundled FFprobe with `-buildconf` for its complete configuration.

The downloaded release archives were checked against the publisher's
SHA-256 digests before extracting FFprobe, FFmpeg, and their libraries:

- `ffmpeg-n9.1-latest-linux64-lgpl-shared-9.1.tar.xz`:
  `577a00c85500bcb797707a9910937b3580f65e60eda780653c812fb33daa137c`
- `ffmpeg-n9.1-latest-win64-lgpl-shared-9.1.zip`:
  `d8a723a5e012b96657162a559598dab3e758544fb8c829fb2e3c42887e86f6f9`

The upstream `latest` release is replaced periodically; the digests identify
the exact archives used here, not necessarily the files currently published.

On Apple Silicon Macs, FFprobe and FFmpeg 9.1 are built from source by
`packaging/macos/build_ffmpeg.sh`, because FFmpeg-Builds publishes no macOS
builds. The source is FFmpeg's `n9.1` tag, checked against
[commit 74e43935](https://github.com/FFmpeg/FFmpeg/tree/74e4393595cf2b5857f0da925c4e0dd74ea306e5).
It is configured without GPL or non-free parts and links only macOS's own libraries,
so it is distributed under the GNU Lesser General Public License, version 2.1
or later; the build script lists the exact configuration, and the license text
is included as `LICENSE.txt` in `macos-arm64`. The libraries are shared and
remain replaceable.
