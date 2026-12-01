"""CLI: python -m gpubot <polecenie>"""
import sys


def main() -> int:
    from .env import load_dotenv

    load_dotenv()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "probe":
        from .probe import main as probe_main

        return probe_main(sys.argv[2:])
    if cmd == "run":
        from .cli import cmd_run

        return cmd_run(sys.argv[2:])
    if cmd == "test-alert":
        from .cli import cmd_test_alert

        return cmd_test_alert(sys.argv[2:])
    if cmd == "discover-shops":
        from .cli import cmd_discover

        return cmd_discover(sys.argv[2:])
    if cmd == "export":
        from .cli import cmd_export

        return cmd_export(sys.argv[2:])
    if cmd == "summary":
        from .cli import cmd_summary

        return cmd_summary(sys.argv[2:])
    if cmd == "probe-access":
        from . import access
        from .config import load_shops

        return access.main(load_shops())
    if cmd == "probe-slots":
        from .slots_probe import main as slots_main

        return slots_main(sys.argv[2:])
    print("Polecenia: probe, probe-slots, run, summary, export, test-alert, discover-shops, probe-access")
    return 0 if cmd == "help" else 2


if __name__ == "__main__":
    raise SystemExit(main())
