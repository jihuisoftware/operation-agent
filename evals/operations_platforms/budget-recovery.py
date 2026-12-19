"""Exercise reservation crashes and repeated delivery with an isolated, offline token ledger."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def reserve(store):
    from plugins.operations import model
    from plugins.operations.policy import local_day
    policy = store.policy()[1]
    return model.reserve_call(store, policy, local_day(policy))


def interrupt(mode):
    from agent import token_ledger
    from plugins.operations import model_budget_recovery, usage_context
    from plugins.operations.workspaces import Workspaces

    store = Workspaces().store()
    identity = reserve(store)
    if mode == "reserved":
        os._exit(73)
    context = usage_context.begin(store, identity, task_id=identity)
    model_budget_recovery.attach(store, identity, context, 0)
    token_ledger.Attempt(context=context).finish(normalized={"total_tokens": 7})
    second = token_ledger.Attempt(context=context)
    if mode == "receipts":
        second.finish(normalized={"total_tokens": 11})
    os._exit(73)


def exercise(root):
    os.environ.update(HOME=str(root), HERMES_HOME=str(root / "profile"), HERMES_RUNTIME_DIR=str(root / "runtime"))
    from agent import token_ledger
    from plugins.operations import model_budget_ledger as ledger, model_budget_recovery as recovery
    from plugins.operations import model_budget_review, model_budget_settings, usage_context
    from plugins.operations.workspaces import Workspaces

    store = Workspaces().store()
    version, policy = store.policy()
    policy.update(enabled=True, goal="核对进程中断后的预留", topic="离线核对")
    policy["modules"]["content"] = True
    store.configure(policy, version)
    env = {key: os.environ[key] for key in ("PATH", "HOME", "HERMES_HOME", "HERMES_RUNTIME_DIR")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for mode in ("reserved", "receipts", "partial"):
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), mode],
                               cwd=root, env=env, check=False, timeout=45)
        assert child.returncode == 73
    store = Workspaces().store()
    first = model_budget_settings.read(store)["usage"]
    assert first == {"calls": 3, "tokens": 25, "pending": 0, "unknown": 2}, first
    print("3 terminated workers: 3 charges, 25 known tokens, 2 incomplete receipts")
    identity = reserve(store)
    context = usage_context.begin(store, identity, task_id=identity)
    recovery.attach(store, identity, context, 0)
    attempt = token_ledger.Attempt(context=context)
    item = next(row for row in model_budget_review.report(store)["items"] if row["id"] == identity)
    recovery.recover(store, now=item["deadline"] + 1)
    assert model_budget_settings.read(store)["usage"]["unknown"] == 3
    attempt.finish(normalized={"total_tokens": 17})
    token_ledger.finish_task(context)
    recovery.recover(store, now=item["deadline"] + 62)
    response = SimpleNamespace(usage={"total_tokens": 17, "currency": "USD", "cost": 0.12})
    for reply in (response, response, None):
        ledger.settle(store, identity, reply, context, 0)
    reopened = Workspaces().store()
    final = model_budget_settings.read(reopened)["usage"]
    assert final == {"calls": 4, "tokens": 42, "pending": 0, "unknown": 2}, final
    report = model_budget_review.report(reopened)
    assert report["summary"]["amounts"] == {"USD": "0.12"}
    assert report["summary"]["missing_price"] == 3
    print("Simulated deadline, late evidence and 3 replays: 4 charges, 42 known tokens, 2 unknown, 1 price")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with TemporaryDirectory(prefix="operations-budget-") as temp:
            exercise(Path(temp))
    elif len(sys.argv) == 2 and sys.argv[1] in ("reserved", "partial", "receipts"):
        if not Path(os.environ["HOME"]).name.startswith("operations-budget-"):
            raise SystemExit("Only the isolated parent can start a test worker")
        interrupt(sys.argv[1])
    else:
        raise SystemExit("Run without arguments")
