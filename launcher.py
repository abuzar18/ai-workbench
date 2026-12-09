"""PyInstaller entry script (kept outside the package so relative imports resolve inside it)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from workbench.entry import main
    sys.exit(main())
