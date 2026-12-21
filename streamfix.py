"""Start the checkout in an isolated Python environment."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from streamfix_player.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
