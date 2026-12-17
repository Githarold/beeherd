#!/usr/bin/env python3
"""BeeHerd's command line from a checkout: `python3 beeherd.py <command>` (`--help` lists the commands).

The code is the beeherd/ package next to this file. `import beeherd` from this folder gets the package, not this
file: Python's path finder takes a package directory before a module file of the same name. This file is also the
entry the one-file binary is built from (deploy/build-binary.sh).
"""
from beeherd import cli

if __name__ == "__main__":
    cli()
