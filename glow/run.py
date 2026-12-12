"""CLI: python -m glow.run --fan path --official dir"""
import argparse

from glow import orchestrator


def main() -> None:
    p = argparse.ArgumentParser(description="Run GLOW on one fan clip.")
    p.add_argument("--fan", required=True, help="path to the fan clip")
    p.add_argument("--official", required=True, help="directory with official camera files")
    args = p.parse_args()
    orchestrator.run(args.fan, args.official)


if __name__ == "__main__":
    main()
