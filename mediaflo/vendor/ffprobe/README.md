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
November 29, 2026. Both report FFmpeg version
`n8.1.3-1004-g8524289d26-20261129`. The FFmpeg source is available at
[commit 8524289d26](https://github.com/FFmpeg/FFmpeg/tree/8524289d26), and
the build scripts and dependency recipes are available from the
[FFmpeg-Builds repository](https://github.com/FFmpeg-Builds/FFmpeg-Builds/tree/c749f2e6531ef8ff4b83c5babe7af739d5243aa6).
Run the bundled FFprobe with `-buildconf` for its complete configuration.

The downloaded release archives were checked against the publisher's
SHA-256 digests before extracting FFprobe and its libraries:

- `ffmpeg-n8.1-latest-linux64-lgpl-shared-8.1.tar.xz`:
  `049793b3061b7b0f566f31508b82a22052fa5ef31666b2e646a7062b10b5ae74`
- `ffmpeg-n8.1-latest-win64-lgpl-shared-8.1.zip`:
  `3e6dbfd3e4a559bf27853dcf380aa3064ac5671c232d9e1679dfbb0cf0db1368`

The upstream `latest` release is replaced periodically; the digests identify
the exact archives used here, not necessarily the files currently published.
