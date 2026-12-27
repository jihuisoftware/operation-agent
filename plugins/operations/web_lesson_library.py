"""Scope a pause or removal to one lesson already held by this operator."""

from dataclasses import dataclass

from . import web_lessons

BINDING = web_lessons.FIELDS - {"rule", "action"}


@dataclass(frozen=True)
class LessonLibrary:
    namespace: str
    pause: str
    erase: str
    stale: str

    @property
    def actions(self):
        return ("library", self.pause, self.erase)

    def validate(self, body):
        expected = BINDING | {"action"}
        if body["action"] != "library":
            expected |= {"issued", "channel", "review"}
        if set(body) != expected or not web_lessons.valid_binding(body):
            raise ValueError(self.stale)

    def _proof(self, body, stamp, channel, state, action, issued):
        from .web_automation import digest

        binding = [stamp, {key: body[key] for key in BINDING}]
        return digest([self.namespace, binding, channel, state, action, issued])

    def change(self, body, stamp, states, now):
        channel, issued, action = body["channel"], body["issued"], body["action"]
        if (
            not isinstance(channel, str)
            or channel not in states
            or type(issued) is not int
            or not 0 <= now - issued < 90
            or action not in (self.pause, self.erase)
        ):
            raise ValueError(self.stale)
        state = states[channel]
        if action == self.pause and state.get("blocked"):
            raise ValueError(self.stale)
        if body["review"] != self._proof(body, stamp, channel, state, action, issued):
            raise ValueError(self.stale)
        return {**state, "blocked": True} if action == self.pause else {}

    def catalog(self, body, stamp, states, now):
        items = []
        for channel, state in states.items():
            item = {
                "channel": channel,
                "version": state["version"],
                "passes": state["passes"],
                "blocked": bool(state.get("blocked")),
                "previous": bool(state.get("previous")),
                "erase": self._proof(body, stamp, channel, state, self.erase, now),
            }
            if not item["blocked"]:
                item["pause"] = self._proof(body, stamp, channel, state, self.pause, now)
            items.append(item)
        return {"issued": now, "items": items}
