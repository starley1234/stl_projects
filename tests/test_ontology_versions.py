"""Онтология: версии узлов, голосование, build-статистика — против живого Postgres.

Тесты пропускаются без AI_GEL_DATABASE_URL (юнит-контракты версий/голосов
покрыты отдельно); в CI живой pgvector-постгрес есть.
"""
import os
import uuid

import pytest

from ai_gel.ontology.models import PartNode, node_card
from ai_gel.ontology.store import OntologyStore, _VOTE_STEP, _VOTE_CLAMP, _SUCCESS_WEIGHT, _SUCCESS_PRIOR

pytestmark = pytest.mark.skipif(
    not os.getenv("AI_GEL_DATABASE_URL"), reason="needs AI_GEL_DATABASE_URL (live Postgres)")


def _store():
    st = OntologyStore()
    st.ensure_schema()
    return st


def _node(name, default=10.0, extra_desc=""):
    return PartNode(
        name=name, category="test_versions",
        description=f"Тестовый параметрический узел версий и голосования. {extra_desc}".strip(),
        engine="openscad",
        source="d=10;\ncube([d,d,d]);",
        parameters=[{"name": "d", "label": "Габарит", "default": default, "min": 1, "max": 100}])


@pytest.fixture()
def node_id():
    st = _store()
    nid = st.add(_node(f"ver_node_{uuid.uuid4().hex[:12]}"), source="test", created_by="pytest")
    yield nid
    try:
        st.delete(nid)
    except Exception:
        pass


def test_add_bumps_version_and_snapshots(node_id):
    st = _store()
    row = st.get(node_id)
    assert int(row["version"]) == 1 and int(row["score"]) == 0
    # обновление с другим дефолтом → версия 2, история линейна
    name = row["name"]
    st.add(_node(name, default=42.0, extra_desc="rev2"), source="test", created_by="pytest", note="правка дефолта")
    row = st.get(node_id)
    assert int(row["version"]) == 2
    hist = st.history(node_id)
    assert [h["version"] for h in hist] == [2, 1]
    assert hist[0]["note"] == "правка дефолта" and hist[1]["change_kind"] == "create"
    v1 = st.get_version(node_id, 1)
    assert v1["payload"]["parameters"][0]["default"] == 10.0
    assert st.get(node_id)["payload"]["parameters"][0]["default"] == 42.0


def test_vote_one_per_voter_and_revote(node_id):
    st = _store()
    r = st.vote(node_id, "alice", 1, "хороший шаблон")
    assert r["score"] == 1 and r["votes_up"] == 1
    r = st.vote(node_id, "bob", -1)
    assert r["score"] == 0 and r["votes_down"] == 1
    r = st.vote(node_id, "alice", -1)          # перевес заменяет голос
    assert r["score"] == -2 and r["votes_down"] == 2 and r["votes_up"] == 0
    votes = st.votes(node_id)
    assert len(votes) == 2 and {v["voter"] for v in votes} == {"alice", "bob"}
    with pytest.raises(ValueError):
        st.vote(node_id, "mallory", 5)
    with pytest.raises(LookupError):
        st.vote(str(uuid.uuid4()), "ghost", 1)


def test_record_use_and_success_rate(node_id):
    st = _store()
    for ok in (True, True, False):
        st.record_use(node_id, ok)
    card = node_card(st.get(node_id))
    assert card["uses"] == 3 and card["success_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert card["version"] == 1 and "score" in card


def test_rollback_publishes_old_payload_as_new_version(node_id):
    st = _store()
    name = st.get(node_id)["name"]
    st.add(_node(name, default=77.0), source="test", created_by="pytest")
    assert st.get(node_id)["payload"]["parameters"][0]["default"] == 77.0
    st.rollback(node_id, 1, changed_by="pytest")
    row = st.get(node_id)
    assert int(row["version"]) == 3
    assert row["payload"]["parameters"][0]["default"] == 10.0
    hist = st.history(node_id)
    assert [h["version"] for h in hist[:3]] == [3, 2, 1]
    assert "rollback to v1" in (hist[0]["note"] or "")
    with pytest.raises(LookupError):
        st.rollback(node_id, 99)


def test_search_reports_and_applies_community_trust(node_id):
    st = _store()
    st.vote(node_id, "carol", 1)
    st.vote(node_id, "dave", 1)
    st.record_use(node_id, True)
    st.record_use(node_id, True)
    rows = st.search("узел версий голосования", limit=10)
    hit = next((r for r in rows if str(r["id"]) == node_id), None)
    assert hit is not None, "свежий узел должен находиться по своему описанию"
    # similarity = base*(1+step*clamp(score)) + weight*(success|prior) — проверяем формулу честно
    base = float(hit["base_similarity"])
    expected = (base * (1.0 + _VOTE_STEP * max(-_VOTE_CLAMP, min(_VOTE_CLAMP, 2)))
                + _SUCCESS_WEIGHT * 1.0)
    assert float(hit["similarity"]) == pytest.approx(expected, rel=1e-6)
    assert int(hit["score"]) == 2 and int(hit["uses"]) == 2
