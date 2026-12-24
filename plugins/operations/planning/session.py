"""Bounded model turns shared by daily decisions and topic planning."""

import httpx
from openai import APIError

from ..agent_tools import AgentTools
from ..model_errors import ModelServiceUnavailable
from ..writing_agent import TextSession


class PlanningTools(AgentTools):
    provider_error = None

    def begin(self, message, agent):
        super().begin(message, agent)
        agent._disable_streaming = True
        send = agent._interruptible_api_call

        def send_request(request):
            self.provider_error = None
            if request.get("tools") and (not self.remaining or agent._api_call_count >= agent.max_iterations):
                choice = {"type": "none"} if agent.api_mode == "anthropic_messages" else "none"
                request = {**request, "tool_choice": choice}
            try:
                return send(request)
            except (APIError, httpx.TransportError, TimeoutError, ConnectionError) as exc:
                self.provider_error = exc
                raise

        agent._interruptible_api_call = send_request


class PlanningSession(TextSession):
    def _run(self, messages, max_tokens, timeout):
        try:
            return super()._run(messages, max_tokens, timeout)
        except ModelServiceUnavailable as exc:
            # Hermes flattens provider errors into text. The scheduler needs the
            # final transport exception to distinguish sleep, timeout and HTTP 429.
            if self.access.provider_error is not None:
                raise self.access.provider_error from exc
            raise
