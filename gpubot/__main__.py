"""CLI: python -m gpubot <polecenie>"""
import sys


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "probe":
        from .probe import main as probe_main

        return probe_main(sys.argv[2:])
    print("Polecenia: probe")
    return 0 if cmd == "help" else 2


if __name__ == "__main__":
    raise SystemExit(main())
