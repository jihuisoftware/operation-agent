"""A developer checkout and its published remote advance independently."""
from functools import partial
import subprocess

from hermes_cli import plugins_cadence, plugins_cmd, plugins_updates
from tests.pm import test_plugin_survival_contract

admission_env = test_plugin_survival_contract.admission_env


def git(directory, *args):
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
                   cwd=directory, check=True, capture_output=True)


def test_subdirectory_development_and_published_updates(admission_env, monkeypatch):
    root, _ = admission_env
    checkout = root / "checkout"
    plugin = checkout / "plugins/demo"
    plugin.mkdir(parents=True)
    entry = plugin / "__init__.py"
    manifest = plugin / "plugin.yaml"
    entry.write_text("VERSION = 1\n", encoding="utf-8")
    # A real declaration that needs consent but no network on the fixture interpreter.
    manifest.write_text("name: demo\npython_dependencies:\n  - \"Pillow>=13,<14; python_version < '2'\"\n",
                        encoding="utf-8")
    git(checkout, "init", "-qb", "main")
    git(checkout, "add", ".")
    git(checkout, "commit", "-qm", "v1")
    published = root / "published.git"
    git(root, "clone", "--bare", str(checkout), str(published))
    dev, release = root / "dev", root / "release"
    for home, repo, settings in ((dev, checkout, "  auto_update_check_hours: 0\n"), (release, published, "")):
        home.mkdir()
        (home / "config.yaml").write_text(f"plugins:\n  enabled: [demo]\n{settings}", encoding="utf-8")
        monkeypatch.setenv("HERMES_HOME", str(home))
        plugins_cmd._install_plugin_core(repo.as_uri() + "#plugins/demo", force=False, assume_deps_consent=True)

    checks = partial(plugins_updates.run_checks, include_pip=False)
    entry.write_text("VERSION = 2\n", encoding="utf-8")
    git(checkout, "commit", "-qam", "v2")
    monkeypatch.setenv("HERMES_HOME", str(dev))
    assert plugins_cadence.maybe_run_gateway_check(run_checks_fn=checks) is None
    plugins_cmd.cmd_update("demo", interactive=False)
    assert (dev / "plugins/demo/__init__.py").read_bytes() == entry.read_bytes()

    monkeypatch.setenv("HERMES_HOME", str(release))
    assert plugins_cadence.check_interval_hours() == 24
    assert checks(release / "plugins")[0].update_available is False
    assert (release / "plugins/demo/__init__.py").read_text(encoding="utf-8") == "VERSION = 1\n"
    git(checkout, "push", str(published), "main")
    results = plugins_cadence.maybe_run_gateway_check(run_checks_fn=checks)
    assert results and results[0].update_available is True
    assert (release / "plugins/demo/__init__.py").read_bytes() == entry.read_bytes()
    assert checks(release / "plugins")[0].update_available is False

    with manifest.open("a", encoding="utf-8") as stream:
        stream.write("  - 'new-package>=1,<2'\n")
    git(checkout, "commit", "-qam", "new dependency")
    monkeypatch.setenv("HERMES_HOME", str(dev))
    refused = plugins_cmd.dashboard_update_user_plugin("demo")
    assert not refused["ok"] and "new-package" in refused["error"]
    assert "new-package" not in (dev / "plugins/demo/plugin.yaml").read_text(encoding="utf-8")
