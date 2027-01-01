"""Запуск GUI ITSM из исходников: python run_gui.py."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from itsm.bootstrap import setup  # noqa: E402
setup()

from itsm.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
