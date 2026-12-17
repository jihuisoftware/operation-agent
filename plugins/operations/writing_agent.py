"""Isolated text sessions on the active Profile’s configured model."""

from contextlib import closing
from types import SimpleNamespace

from .model_errors import ModelServiceUnavailable


def _create(system, max_tokens, timeout):
    from hermes_cli.config import load_config_readonly
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from run_agent import AIAgent

    model_config = load_config_readonly().get("model") or {}
    settings = (
        model_config if isinstance(model_config, dict) else {"default": model_config}
    )
    model = settings.get("default")
    if not model:
        raise ModelServiceUnavailable("请先配置运营文本模型")
    runtime = resolve_runtime_provider(
        requested=settings.get("provider"),
        target_model=model,
        explicit_base_url=settings.get("base_url"),
    )
    agent = AIAgent(
        model=model,
        **{
            key: runtime.get(key)
            for key in (
                "provider",
                "api_key",
                "api_mode",
                "base_url",
                "credential_pool",
                "request_overrides",
                "command",
                "args",
            )
        },
        enabled_toolsets=[],
        skip_memory=True,
        skip_context_files=True,
        skip_background_review=True,
        max_tokens=max_tokens,
        max_iterations=1,
        run_budget_seconds=timeout,
        quiet_mode=True,
        ephemeral_system_prompt=system,
    )
    # Manuscripts and bounded debug evidence belong to the operations store.
    agent._persist_disabled = True
    return agent


class TextSession:
    """One budget reservation per turn. Keep the same agent and exact prior messages."""

    def __init__(self):
        self.agent = None
        self.history = None
        self.total = 0

    def __call__(self, *, messages, max_tokens, timeout):
        from agent.token_ledger import CONTEXT

        if self.agent is None:
            self.agent = _create(messages[0]["content"], max_tokens, timeout)
        kwargs = {"conversation_history": self.history} if self.history else {}
        result = self.agent.run_conversation(
            messages[1]["content"], usage_context=CONTEXT.get(), **kwargs
        )
        if (
            result.get("error")
            or result.get("failed")
            or result.get("interrupted")
            or result.get("completed") is False
        ):
            reason = (
                result.get("error")
                or result.get("turn_exit_reason")
                or "运营 Agent 已中断"
            )
            error = ModelServiceUnavailable(str(reason))
            error.turn_exit_reason = result.get("turn_exit_reason")
            raise error
        self.history = result.get("messages")
        total = self.agent.session_total_tokens - self.total
        self.total = self.agent.session_total_tokens
        last_message = next(
            (
                m
                for m in reversed(result.get("messages") or [])
                if m.get("role") == "assistant"
            ),
            {},
        )
        choice = SimpleNamespace(
            message=SimpleNamespace(content=result.get("final_response")),
            finish_reason=result.get("finish_reason")
            or last_message.get("finish_reason"),
        )
        return SimpleNamespace(
            choices=[choice], usage={"total_tokens": total} if total else None
        )

    def close(self):
        if self.agent is not None:
            self.agent.close()


def complete(*, messages, max_tokens, timeout):
    with closing(TextSession()) as session:
        return session(messages=messages, max_tokens=max_tokens, timeout=timeout)
