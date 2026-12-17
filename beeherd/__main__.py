"""`python3 -m beeherd`, and `python3 <path>/beeherd` (the package folder: how `beeherd app` starts its server from a checkout)."""
import sys
from pathlib import Path

if not __package__:  # run as a folder: sys.path[0] is the folder itself, the package is importable from its parent
    sys.path[0] = str(Path(__file__).resolve().parent.parent)
from beeherd import cli

cli()
