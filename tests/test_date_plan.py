from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.ai import places, vector_store
from app.ai.agent import run_tools
from app.models import Memory
from app.services import chat_service
from app.services.date_plan import dining_scope, wants_plan


def test_intent():
    for text in ("周末想带她出去玩，有什么建议？", "帮我找附近适合约会的餐厅", "我们今晚吃什么"):
        assert wants_plan(text)
    for text in ("她喜欢吃什么", "今天是我们在一起的第几天", "昨天约会吵架了", "我不想约会"):
        assert not wants_plan(text)


def test_recall_and_region(session, demo, monkeypatch):
    space = demo["space_a"]
    def remember(text, speaker, subject="self"):
        row = Memory(visibility="shared", content=text, category="喜好", space_id=space, created_by=demo[speaker],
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
    foreign = Memory(visibility="shared", space_id=demo["space_b"], category="饮食", content="外部空间忌口")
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


def test_dining_scope():
    assert dining_scope("附近有什么好吃的") == "both"
    assert dining_scope("今晚点啥外卖") == "both"
    assert dining_scope("我一个人吃什么") == "self"
    assert dining_scope("帮她点份外卖") == "partner"
    assert dining_scope("周末带她约会吃饭") == "both"
    assert dining_scope("她喜欢吃什么") is None
    assert dining_scope("给她点的外卖快到了提醒我") is None
    assert dining_scope("我今天吃得好撑") is None
    assert dining_scope("外卖怎么还没到") is None
    assert dining_scope("一个人看电影") is None
    assert dining_scope("周末带她逛街") is None
    assert dining_scope("帮她点的外卖到了提醒我") is None
    assert dining_scope("我一个人，附近有什么好吃的") == "self"
    assert dining_scope("她一个人吃什么") == "partner"
    assert dining_scope("给他推荐一家餐厅") == "partner"
    assert dining_scope("我们今晚吃什么") == "both"


def test_dining_recall_for_both_viewpoints(session, demo, monkeypatch):
    space = demo["space_a"]
    def record(text, anchor, subject, category="饮食"):
        return Memory(visibility="shared", space_id=space, created_by=demo.get(anchor, demo["ming"]), category=category, content=text, subject=subject,
                      subject_user_id=demo.get(anchor))

    rows = [
        record("不吃羊肉", "ming", "self"),
        record("花生过敏", "hong", "partner", "其他"),
        record("不喝牛奶", "hong", "self"),
        record("不吃海鲜", "ming", "partner"),
        record("都不吃辣", "ming", "both"),
        record("旧记录忌口未标人", None, "unspecified"),
        record("旧成员不吃螃蟹", "gang", "self"),
        record("喜欢粤菜", "ming", "self", "喜好"),
    ]
    session.add_all(rows)
    session.commit()
    # 模拟不加区分的向量召回，不能从这条路径混回另一人的忌口。
    monkeypatch.setattr(chat_service, "retrieve_memories", lambda *a, **kw: rows)
    for who, query, eating in [
        ("ming", "我一个人找家餐厅", "ming"),
        ("ming", "给她推荐一家餐厅", "hong"),
        ("hong", "给他点份外卖", "ming"),
        ("hong", "我今晚吃什么", "hong"),
        ("hong", "两个人约会吃饭", "both"),
    ]:
        prompt = chat_service.build_system_prompt(session, space_id=space, user_id=demo[who], query=query)
        for content in ("不吃羊肉", "花生过敏", "喜欢粤菜"):
            assert prompt.count(content) == (eating != "hong")
        for content in ("不喝牛奶", "不吃海鲜"):
            assert prompt.count(content) == (eating != "ming")
        assert prompt.count("都不吃辣") == 1 and "旧记录忌口未标人" in prompt
        assert "旧成员不吃螃蟹" not in prompt
        assert ("双人约会建议" in prompt) == (eating == "both")
        assert ("按一人估算" in prompt) == (eating != "both")


def test_dining_supplement_balances_people_before_limiting(session, demo, monkeypatch):
    space = demo["space_a"]
    session.add_all([
        Memory(visibility="shared", space_id=space, created_by=demo["ming"], content="共同忌口花生", subject="both"),
        Memory(visibility="shared", space_id=space, created_by=demo["hong"], content="对虾过敏", subject="self", subject_user_id=demo["hong"]),
        *[Memory(visibility="shared", space_id=space, created_by=demo["ming"], content=f"不吃测试食物{i}", subject="self",
                 subject_user_id=demo["ming"]) for i in range(25)],
    ])
    session.commit()
    monkeypatch.setattr(chat_service, "retrieve_memories", lambda *a, **kw: [])
    def prompt(query):
        return chat_service.build_system_prompt(session, space_id=space, user_id=demo["ming"], query=query)

    together = prompt("今晚吃什么")
    assert "共同忌口花生" in together and "对虾过敏" in together and "不吃测试食物24" in together
    assert "双人约会建议" not in together
    other = prompt("帮她点份外卖")
    assert "共同忌口花生" in other and "对虾过敏" in other and "不吃测试食物" not in other
    assert "对虾过敏" not in prompt("提醒我取外卖")
    assert "对虾过敏" not in prompt("她喜欢吃什么")


def test_other_tools_and_unknown_budgets_are_not_filtered():
    from app.ai.dining import preferences, food_keyword

    assert preferences("推荐一家餐厅，预算160元", [], "both") is None
    dining = preferences("两个人找餐厅，人均不超过80元，不吃辣，喜欢粤菜", [], "both")
    assert dining.limit == 80
    assert not food_keyword("电影院")
    assert dining.rank({"name": "香辣火锅", "detail_info": {"price": 55}}) is None
    assert dining.rank({"name": "粤菜", "detail_info": {"price": 80}}) == -1
    assert dining.rank({"name": "粤菜"}) is None
    assert dining.rank({"name": "粤菜", "detail_info": {"price": 80.01}}) is None
    assert preferences("一个人找餐厅", [], "self") is None


def test_meal_constraints_respect_explicit_subject_and_bounds():
    from app.ai.dining import preferences

    dining = preferences("我不吃羊肉，帮她找餐厅，她喜欢粤菜，人均80元以上", [], "partner")
    assert dining.limit is None
    assert dining.rank({"name": "羊肉馆"}) == 0
    assert dining.rank({"name": "粤菜馆"}) == -1
    dining = preferences("我一个人找家餐厅，想吃川菜，预算60到90元", ["喜欢粤菜"], "self")
    assert dining.limit is None
    assert dining.rank({"name": "川菜馆"}) == -1 and dining.rank({"name": "粤菜馆"}) == 0


def test_map_rejects_dietary_notes_in_model_arguments():
    calls = []
    for keyword, region in [("花生过敏的餐厅", ""), ("餐厅", "示例区，不吃海鲜"), ("人均80元", "")]:
        result = places.search_nearby_places(
            keyword, region=region, place=places.Place(area="示例区"),
            ak="mock", fetch=calls.append,
        )
        assert "重试" in result
    assert not calls
