"""Bounded model turns shared by daily decisions, topic planning and writing."""

from abc import ABC, abstractmethod

import httpx
from openai import APIError

from ..agent_tools import AgentTools
from ..model_errors import ModelServiceUnavailable
from ..outcomes import DecisionChanged, StageSkipped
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


class PinnedTools(PlanningTools, ABC):
    """Stop a planning conversation if its user-provided evidence is withdrawn."""

    stopped = None
    sent = 0

    @abstractmethod
    def validate_evidence(self, db):
        """Raise StageSkipped on a change to the inputs for this session."""

    def begin(self, message, agent):
        attached = getattr(self, "agent", None) is agent
        super().begin(message, agent)
        self.sent = 0
        if attached:
            return
        send = agent._interruptible_api_call

        def send_request(request):
            try:
                self.check_current()
            except DecisionChanged as exc:
                agent.interrupt(hard_cancel=True)
                # The runtime handles InterruptedError without entering provider retry.
                raise InterruptedError(str(exc)) from exc
            self.sent += 1
            return send(request)

        agent._interruptible_api_call = send_request

    def check_current(self):
        if self.stopped:
            raise DecisionChanged(self.stopped)
        try:
            with self.store.connection() as db:
                db.execute("BEGIN")
                self.validate_evidence(db)
        except StageSkipped as exc:
            self.stopped = str(exc)
            raise DecisionChanged(self.stopped) from exc

    def _check_access(self):
        super()._check_access()
        try:
            self.check_current()
        except DecisionChanged as exc:
            # AgentTools converts rejected reads into a non-disclosing tool result.
            raise ValueError(self.stopped) from exc


class PinnedSession(PlanningSession):
    def _request_count(self, result):
        # A blocked follow-up still counts as an iteration in the shared runtime.
        return self.access.sent

    def _run(self, messages, max_tokens, timeout):
        try:
            result = super()._run(messages, max_tokens, timeout)
        except ModelServiceUnavailable as exc:
            if self.access.stopped:
                raise DecisionChanged(self.access.stopped) from exc
            raise
        # A final answer can arrive after withdrawal without another tool turn.
        self.access.check_current()
        return result
