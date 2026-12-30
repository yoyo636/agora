"""Run with: python3 -m agora.cli --home <dir> <command>"""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
