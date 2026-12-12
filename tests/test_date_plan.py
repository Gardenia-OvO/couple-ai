from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.ai import places, vector_store
from app.ai.agent import run_tools
from app.models import Memory
from app.services import chat_service
from app.services.date_plan import wants_plan


def test_intent():
    for text in ("周末想带她出去玩，有什么建议？", "帮我找附近适合约会的餐厅", "我们今晚吃什么"):
        assert wants_plan(text)
    for text in ("她喜欢吃什么", "今天是我们在一起的第几天", "昨天约会吵架了", "我不想约会"):
        assert not wants_plan(text)


def test_recall_and_region(session, demo, monkeypatch):
    space = demo["space_a"]
    def remember(text, speaker, subject="self"):
        row = Memory(content=text, category="喜好", space_id=space,
                     subject=subject, subject_user_id=demo[speaker])
        session.add(row)
        return row

    remember("花生过敏", "hong")
    remember("喜欢陶艺", "ming", "partner")
    for i in range(10):
        remember(f"喜欢散步{i}", "ming")
    session.commit()
    # 即使向量检索漏召回，也保留双方的记录。新记录同时命中时不重复。
    latest = remember("喜欢喝茶", "ming")
    session.commit()
    monkeypatch.setattr(chat_service, "retrieve_memories", lambda *a, **kw: [latest])
    query = "周末去集美约会，推荐一家茶馆"
    place = places.Place(latitude=31.2, longitude=121.4)
    prompt = chat_service.build_system_prompt(
        session, space_id=space, user_id=demo["ming"], query=query, place=place
    )
    assert "花生过敏" in prompt and "喜欢陶艺" in prompt
    assert prompt.count("喜欢喝茶") == 1
    assert "双人约会建议" in prompt
    requests = []

    def fetch(params):
        requests.append(params)
        return {"status": 0, "results": [{"name": "样例茶馆", "address": "样例路"}]}

    monkeypatch.setattr(places, "baidu_fetch", fetch)
    monkeypatch.setattr(places, "map_ak", lambda: "test-only")

    class Model:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            if isinstance(messages[-1], ToolMessage):
                return AIMessage(content=messages[-1].content)
            return AIMessage(content="", tool_calls=[{
                "name": "search_nearby", "id": "place1",
                "args": {"keyword": "茶馆", "region": "厦门市集美区"},
            }])

    answer, _ = run_tools([SystemMessage(content=prompt), HumanMessage(content=query)],
                          model=Model(), place=place)
    assert "样例茶馆" in answer
    assert len(requests) == 1 and requests[0]["region"] == "厦门市集美区"
    assert "location" not in requests[0] and "花生" not in str(requests)


def test_other_space_cannot_leak_even_with_stale_index(session, demo, monkeypatch):
    foreign = Memory(space_id=demo["space_b"], category="饮食", content="外部空间忌口")
    session.add(foreign)
    session.commit()
    monkeypatch.setattr(vector_store, "search", lambda *args: [foreign.id])
    for query in ("约会去哪", "早安"):
        prompt = chat_service.build_system_prompt(
            session, space_id=demo["space_a"], user_id=demo["ming"], query=query
        )
        assert "外部空间忌口" not in prompt
        assert ("先问城市或商圈" in prompt) == (query == "约会去哪")


def test_tool_logs_omit_private_inputs_and_results(caplog, monkeypatch):
    from app.ai import agent

    caplog.set_level("INFO", logger=agent.__name__)
    monkeypatch.setattr(agent, "search_nearby_places", lambda *a, **kw: "私人地址")
    agent._run_one({"name": "search_nearby", "args": {"keyword": "私人地点"}})
    agent._run_one({"name": "propose_memory", "args": {"content": "私人偏好"}},
                   propose=lambda args: "私人记忆")
    assert "search_nearby" in caplog.text and "propose_memory" in caplog.text
    assert "私人" not in caplog.text
