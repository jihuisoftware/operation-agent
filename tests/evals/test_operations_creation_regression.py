"""Exercise the first pilot's ten cases against review and final local approval. No style votes."""
import pytest

from evals.operations_creation.cases import CASES
from evals.operations_creation.compare import inputs
from plugins.operations import creative_cards, creative_writing, publication_sources, writing_preferences
from plugins.operations.operator_memory import identity
from plugins.operations.store import Store
from tests.plugins.test_operations_creative_evidence import accepted

# The two texts are controls for a specific evidence boundary, not user ratings.
CONTROLS = [
    ("一只爪扶瓶子，另一只还得背在身后。", "它就这么站了十分钟。"),
    ("扶正。路过。一拱。又倒了。", "每回都是它把玩偶撞倒。"),
    ("叫小豆丁，睡下去刚好占满一个窝。", "我给小豆丁称过，整整300克。"),
    ("扫把还在手里，垫子上已经多了一颗。", "刚换垫子不到5分钟就脏了。"),
    ("两只共用一个食盆，大家怎么分得清谁吃了多少？", "我家两只总是抢食。"),
    ("养了以后才发现的小习惯，你们见过哪些？", "朋友家的小家伙总把草扒出来。"),
    ("你们平常多久给它洗一次澡？", "我每周都给它洗澡。"),
    ("半小时没见它进新窝。后来放进旧布垫，当晚它在里面睡了。", "放进去15分钟它就睡着了。"),
    ("先测窗边26℃，15分钟后测窝边23℃。两次测量不同步。", "温度计放在窗边会高出3℃。"),
    ("透明杯身，侧面三条蓝色短线，圆把手。", "我亲测这只杯子很耐热。"),
]


@pytest.mark.parametrize("case,control", list(zip(CASES, CONTROLS, strict=True)),
                         ids=[case[1] for case in CASES])
def test_first_pilot_rejects_only_the_unsupported_variant(tmp_path, monkeypatch, case, control):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = Store(tmp_path / "creative.db")
    _, policy = store.policy()
    topic, source, _, _ = inputs(case, new=True)
    store.put("source", dict(source, url="https://example.org/sample", state="read"), "sample")
    with store.connection() as db:
        scope = identity(*writing_preferences.binding(store, db, policy, "xiaohongshu"))
        _, edition = publication_sources.document(db, policy, "sample")
        topic["creative_brief"] = creative_cards.finalize(dict(topic["creative_brief"], scope=scope,
                                                               evidence_versions={"sample": edition}))
        content = dict(title=case[1], body=control[0], source_ids=["sample"], asset_ids=[], selected_topic=topic)
        assert creative_writing.review(content, accepted(), [source])["pass"]
        creative_cards.check_release(store, db, policy, content)
        changed = dict(content, body=control[1])
        result = creative_writing.review(changed, accepted(), [source])
        assert result["pass"] is False and result["issues"][-1]["suggestion"]
        with pytest.raises(ValueError) as rejected:
            creative_cards.check_release(store, db, policy, changed)
        assert result["creative_check"]["reason"] in str(rejected.value)
