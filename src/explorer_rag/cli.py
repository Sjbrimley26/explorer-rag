"""Command line entry point (subcommands arrive in later phases)."""

import argparse

from . import __version__


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="explorer-rag")
    parser.add_argument("--version", action="version", version=__version__)
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
