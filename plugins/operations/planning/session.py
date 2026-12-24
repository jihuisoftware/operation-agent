"""Bounded model turns shared by daily decisions, topic planning and writing."""

import httpx
from openai import APIError

from ..agent_tools import AgentTools
from ..model_errors import ModelServiceUnavailable
from ..writing_agent import TextSession
from .tool_response import restore_call


class PlanningTools(AgentTools):
    provider_error = None

    def begin(self, message, agent):
        attached = getattr(self, "agent", None) is agent
        super().begin(message, agent)
        # A manuscript reuses its agent across outline, draft and revision turns.
        if attached:
            return
        agent._disable_streaming = True
        send = agent._interruptible_api_call

        def send_request(request):
            self.provider_error = None
            if request.get("tools") and (not self.remaining or agent._api_call_count >= agent.max_iterations):
                choice = {"type": "none"} if agent.api_mode == "anthropic_messages" else "none"
                request = {**request, "tool_choice": choice}
            try:
                response = send(request)
            except (APIError, httpx.TransportError, TimeoutError, ConnectionError) as exc:
                self.provider_error = exc
                raise
            if (request.get("tools") and request.get("tool_choice") in (None, "auto")
                    and agent.api_mode == "chat_completions"):
                restore_call(response, request["tools"], self)
            return response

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
