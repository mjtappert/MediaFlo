"""The program PyInstaller turns into mediaflo-cli.exe, the console version of MediaFlo."""

import sys

from mediaflo.cli import main

sys.exit(main())
