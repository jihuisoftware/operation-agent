"""Exercise the compact Mac payload outside the checkout with package downloads disabled."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def smoke(app: Path, home: Path) -> None:
    payload = app.resolve() / "Contents/Resources/agent-payload"
    runtime = json.loads((payload / "manifest.json").read_bytes())["runtime"]
    tools = payload / runtime["toolsDir"]
    facts = json.loads((tools / "facts.json").read_bytes())["packages"]
    if (payload / "uv-cache").exists():
        raise ValueError("轻量包不应包含离线缓存")
    optional = {"chromium", "cua-driver", "llamacpp-metal", "llamacpp-cpu"}
    if optional.intersection(facts) or not {"python", "node", "ffmpeg", "uv"} <= facts.keys():
        raise ValueError(f"轻量包工具集异常：{sorted(facts)}")

    # Mirror the Desktop launcher's environment without inheriting user paths or credentials.
    env = {
        "HOME": str(home), "HERMES_HOME": str(home / "profile"), "HERMES_RUNTIME_DIR": str(tools),
        "PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        "UV_OFFLINE": "1", "npm_config_offline": "true", "HERMES_DISABLE_LAZY_INSTALLS": "1",
    }
    python_path = os.pathsep.join(str(payload / runtime[key]) for key in ("repoDir", "sitePackages"))
    subprocess.run([payload / runtime["storePython"], "-S", "-B", "-c",
                    "from PIL import Image; import plugins.operations.content_writer, "
                    "plugins.operations.image_comparison, plugins.operations.analytics, browser_harness, cron.jobs"],
                   check=True, cwd=home, env={**env, "PYTHONPATH": python_path}, timeout=60)
    gateway = [payload / runtime["commands"]["hermes"], "gateway"]
    subprocess.run([*gateway, "stop"], check=True, cwd=home, env=env, timeout=60)
    try:
        result = subprocess.run([*gateway, "ensure", "--json", "--timeout", "90"],
                                check=True, cwd=home, env=env, stdout=subprocess.PIPE, timeout=120)
        if json.loads(result.stdout)["state"] != "ready":
            raise RuntimeError("轻量包本地后台未就绪")
    finally:
        subprocess.run([*gateway, "stop"], check=True, cwd=home, env=env, timeout=60)
    print("轻量包运营依赖和本地后台启动验证通过")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    with tempfile.TemporaryDirectory(prefix="compact-") as directory:
        smoke(parser.parse_args().app, Path(directory))
