"""Pliki infrastruktury: poprawny YAML workflowów, brak sekretów w repo."""
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SECRET = re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+")


def test_workflows_are_valid_yaml_with_expected_triggers():
    scrape = yaml.safe_load((ROOT / ".github/workflows/scrape.yml").read_text(encoding="utf-8"))
    trig = scrape.get("on") or scrape.get(True)
    assert trig["schedule"][0]["cron"] == "15 */4 * * *" and "workflow_dispatch" in trig
    tests = yaml.safe_load((ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))
    assert "pytest" in tests["jobs"]


def test_webhook_only_from_secret_in_workflow():
    text = (ROOT / ".github/workflows/scrape.yml").read_text(encoding="utf-8")
    assert "secrets.DISCORD_WEBHOOK_URL" in text and "::add-mask::" in text and not SECRET.search(text)


def test_no_webhook_url_in_tracked_files():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    for f in [x for x in files if not x.startswith("tests/")]:
        p = ROOT / f
        if p.suffix in {".py", ".yml", ".md", ".ps1", ".js", ".html", ".txt", ".example"} or p.name == ".env.example":
            assert not SECRET.search(p.read_text(encoding="utf-8", errors="ignore")), f


def test_env_example_has_no_value():
    line = [l for l in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if l.startswith("DISCORD_WEBHOOK_URL")]
    assert line and line[0].strip() == "DISCORD_WEBHOOK_URL="


def test_all_modules_import_and_cli_commands_exist():
    import importlib
    import pkgutil

    import gpubot

    for m in pkgutil.walk_packages(gpubot.__path__, "gpubot."):
        importlib.import_module(m.name)
    from gpubot import cli

    for fn in ("cmd_run", "cmd_test_alert", "cmd_summary", "cmd_export", "cmd_discover"):
        assert callable(getattr(cli, fn))
