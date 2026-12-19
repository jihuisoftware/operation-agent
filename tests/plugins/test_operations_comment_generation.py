from plugins.operations import comment_generation, workflow
from plugins.operations.writing_agent import complete


def test_generation_uses_the_authorized_interaction_policy_and_candidate(monkeypatch):
    observed = {}
    authorized_policy = {"allowed": {"comment": True}}

    def authorize(store, policy, kind):
        observed["authorization"] = (store, policy, kind)
        return authorized_policy

    def generate(store, policy, day, instruction, data, *, completion):
        assert completion.func is complete
        assert completion.keywords["access"].role == "comment"
        observed["generation"] = (store, policy, day, instruction, data)
        return {"actions": []}

    monkeypatch.setattr(
        "plugins.operations.debug_authorization.model_policy",
        authorize,
    )
    monkeypatch.setattr(workflow, "generate", generate)
    store = object()
    policy = {"topic": "生活经验"}
    candidate = {"id": "note-1", "text": "一条原创样本。"}

    result = comment_generation.generate_proposals(
        store, policy, "2026-11-09", "comment", [candidate]
    )

    assert result == {"actions": []}
    assert observed["authorization"] == (store, policy, "comment")
    _, sent_policy, sent_day, _, data = observed["generation"]
    assert sent_policy is policy
    assert sent_day == "2026-11-09"
    assert data == {
        "kind": "comment",
        "policy": authorized_policy,
        "candidates": [candidate],
    }
