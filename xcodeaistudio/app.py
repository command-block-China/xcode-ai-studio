"""GUI 入口：python -m xcodeaistudio [project_dir]"""
from __future__ import annotations

import sys


def main(argv=None) -> int:
    from .gui.mainwindow import main as gui_main
    return gui_main(argv if argv is not None else sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
