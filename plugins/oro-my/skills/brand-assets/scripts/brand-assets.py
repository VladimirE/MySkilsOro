"""Entry point: `python3 <skill>/scripts/brand-assets.py <command> ...`. See `--help`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if '' in sys.path:
    sys.path.remove('')  # never import from the working directory, which may hold downloaded files

from brandkit.cli import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
