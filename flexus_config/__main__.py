"""Inspect the effective Flexus configuration for a project."""

import argparse
import json
from pathlib import Path
import sys

from .configuration import ConfigError, resolve_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True, help="Raiz do projeto a inspecionar.")
    parser.add_argument("--profiles", nargs="+", metavar="PERFIL", help="Perfis explícitos para esta inspeção.")
    args = parser.parse_args()
    try:
        settings = resolve_config(args.project_dir, profile_override=args.profiles)
    except ConfigError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(settings, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
