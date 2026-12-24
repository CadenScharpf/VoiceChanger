import multiprocessing
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()
    os.chdir(Path(__file__).resolve().parent)
    if sys.stdout is None:
        Path(".local").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(".local/application.log", "a", encoding="utf8", buffering=1)
    from voicechanger.ui import run

    sys.exit(run())
