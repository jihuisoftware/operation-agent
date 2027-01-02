"""Manage one lesson in the held page's operator scope."""

from dataclasses import dataclass

from . import web_lessons, web_lesson_versions as versions

BINDING = web_lessons.FIELDS - {"rule", "action"}


@dataclass(frozen=True)
class LessonLibrary:
    namespace: str
    pause: str
    erase: str
    restore: str
    stale: str

    @property
    def actions(self):
        return ("library", self.pause, self.erase, self.restore)

    def validate(self, body):
        expected = BINDING | {"action"}
        if body["action"] != "library":
            expected |= {"issued", "channel", "review"}
        if "document" in body:
            if not web_lessons.fingerprint(body["document"]):
                raise ValueError(self.stale)
            expected.add("document")
        if body["action"] == self.restore:
            if type(body.get("target_version")) is not int:
                raise ValueError(self.stale)
            expected |= {"target_version", "document"}
        if set(body) != expected or not web_lessons.valid_binding(body):
            raise ValueError(self.stale)

    def _proof(self, body, stamp, channel, state, action, issued):
        from .web_automation import digest

        binding = [stamp, {key: body[key] for key in BINDING}]
        if "document" in body:
            binding.append(body["document"])
        return digest([self.namespace, binding, channel, state, action, issued])

    def change(self, body, stamp, states, now, *, restricted=()):
        channel, issued, action = body["channel"], body["issued"], body["action"]
        if (
            not isinstance(channel, str)
            or channel not in states
            or type(issued) is not int
            or not 0 <= now - issued < 90
            or action not in (self.pause, self.erase, self.restore)
        ):
            raise ValueError(self.stale)
        state = states[channel]
        if action == self.restore:
            target = body["target_version"]
            proof = self._proof(body, stamp, channel, state, [action, target], issued)
            if channel in restricted or body["review"] != proof:
                raise ValueError(self.stale)
            return versions.restore(state, channel, target, body["document"])
        if action == self.pause and state.get("blocked"):
            raise ValueError(self.stale)
        if body["review"] != self._proof(body, stamp, channel, state, action, issued):
            raise ValueError(self.stale)
        return versions.suspend(state, body.get("document")) if action == self.pause else {}

    def _versions(self, body, stamp, channel, state, now):
        result = []
        for entry, changes in versions.choices(state, channel):
            version = entry["version"]
            proof = self._proof(body, stamp, channel, state, [self.restore, version], now)
            result.append(dict(version=version, verified_at=entry.get("verified_at"), changes=changes, restore=proof))
        return result

    def catalog(self, body, stamp, states, now, *, restricted=()):
        items = []
        for channel, state in states.items():
            item = {
                "channel": channel,
                "version": state["version"],
                "passes": state["passes"],
                "blocked": bool(state.get("blocked")),
                **versions.suspension(state),
                "previous": bool(state.get("previous")),
                "erase": self._proof(body, stamp, channel, state, self.erase, now),
            }
            if not item["blocked"]:
                item["pause"] = self._proof(body, stamp, channel, state, self.pause, now)
            if "document" in body and channel not in restricted:
                if history := self._versions(body, stamp, channel, state, now):
                    item["versions"] = history
            items.append(item)
        return {"issued": now, "items": items}
