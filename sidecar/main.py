"""Entrypoint utama PyInstaller untuk membangun `engine.exe`."""

import sys
from fulgur_engine.cli import main

if __name__ == "__main__":
    sys.exit(main())
