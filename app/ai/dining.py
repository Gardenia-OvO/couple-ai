"""只在本地使用本轮预算和已确认的饮食记忆，不把它们拼进地图参数。"""

from dataclasses import dataclass
from decimal import Decimal
import re


_TAGS = (
    "川菜", "粤菜", "湘菜", "江浙菜", "日料", "寿司", "西餐", "意面", "披萨",
    "火锅", "烤肉", "烧烤", "海鲜", "素食", "面馆", "咖啡", "甜品", "茶餐厅",
    "清淡", "麻辣", "牛肉", "羊肉", "猪肉", "鸡肉", "花生", "坚果", "香菜",
    "牛奶", "鸡蛋", "鱼", "虾", "蟹", "辣", "贝类", "乳制品", "闽菜", "面食",
)
_DINING = re.compile(r"吃|餐|美食|饭店|约会|人均|预算|两人|双人|每人|" + "|".join(_TAGS))
_FOOD = re.compile(r"餐|美食|饭店|小吃|菜馆|料理|面食|烤鱼|奶茶|" + "|".join(_TAGS))
_TERM = "(?:" + "|".join(_TAGS) + ")"
_CHOICE = re.compile(
    r"(?:(?P<avoid>不吃|不能吃|不要|不喜欢|不爱吃|忌口|忌|避开|怕|过敏|不喝|不想吃|不能喝|吃不了|不碰)"
    r"|(?P<like>喜欢|爱吃|想吃|想喝|优先|偏好))[:：\s]*(?:吃|喝)?"
    rf"(?P<foods>{_TERM}(?:(?:、|和|或|及){_TERM})*)"
)
_ALLERGY = re.compile(rf"({_TERM})(?:严重)?(?:过敏|不耐受)")
_WORD = re.compile(_TERM)
_BUDGET = re.compile(
    r"(?P<unit>人均|每人|两个人|两人|双人|二人|总预算|预算|总价|一共|合计|总共)"
    r"\s*(?:的)?(?:总共|合计|一共|总)?(?:预算)?(?:是|为|不超过|最多|上限|不高于|控制在|在|[:：])?\s*[¥￥]?"
    r"(?P<amount>\d{1,5}(?:\.\d{1,2})?)(?![\d.])\s*(?:元|块钱|块)?"
)


def contains_private_requirements(text):
    return bool(re.search(r"过敏|不耐受|忌|不吃|不能吃|吃不了|不喜欢|不喝|不碰|怕辣|避开|不要|预算|人均|每人|总价|[¥￥]|\d+元", "".join(text.split())))


def per_person(query, scope=None):
    matches = list(_BUDGET.finditer(query))
    if len(matches) != 1:
        return None
    match = matches[0]
    rest = query[match.end():].lstrip()
    if rest and not re.match(r"以内|以下|封顶|[，,。！？?!]|的|找|推荐|吃", rest):
        return None
    amount = Decimal(match["amount"])
    if not amount:
        return None
    if match["unit"] in ("人均", "每人") or scope in ("self", "partner"):
        return amount
    if re.search("我们俩|我俩|咱俩|两个?人|双人|二人|我和[他她]|[他她]和我", query):
        return amount / 2
    return None


@dataclass(frozen=True)
class Dining:
    limit: Decimal | None
    likes: frozenset[str]
    avoid: frozenset[str]
    verify: bool

    def rank(self, item):
        """None 表示排除。只检查店名和分类，地址中出现菜名不算。"""
        info = item.get("detail_info")
        info = info if isinstance(info, dict) else {}
        label = f"{item.get('name', '')} {item.get('tag', '')} {info.get('tag', '')}"
        label = label.replace("不辣", "").replace("无辣", "")
        if any(word in label for word in self.avoid):
            return None
        if self.limit is not None:
            price = str(info.get("price", "")).strip().lstrip("¥￥").strip()
            if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", price) or not 0 < Decimal(price) <= self.limit:
                return None
        return -sum(word in label for word in self.likes)

    def note(self):
        notes = []
        if self.limit is not None:
            notes.append(f"按地图参考人均不超过 {self.limit:f} 元筛选，未标价的店未列入。")
        if self.likes:
            notes.append("优先列出店名或分类匹配饮食偏好的候选。")
        if self.verify:
            notes.append("仅排除了店名或分类有明显冲突的候选，请向商家核实食材及过敏风险。")
        return "".join(notes)


def dining_request(query):
    return bool(_DINING.search(query))


def food_keyword(keyword):
    return bool(_FOOD.search(keyword))


def preferences(query, memories, scope=None):
    liked, excluded = set(), set()
    verify = False
    current = set()
    for index, text in enumerate([*memories, query]):
        if index == len(memories):
            parts = re.split(r"[，,。；;！？\n]", query)
            if scope == "self":
                parts = [p for p in parts if not re.match(r"\s*(她|他|对方|伴侣)", p)]
            if scope == "partner":
                parts = [p for p in parts if not re.match(r"\s*我(?:不|喜欢|爱吃|怕|对|忌)", p)]
            text = "，".join(parts)
        if re.search(r"过敏|忌口|不能吃|不吃", text):
            verify = True
        excluded.update(_ALLERGY.findall(text))
        for choice in _CHOICE.finditer(text):
            target = excluded if choice["avoid"] else (current if index == len(memories) else liked)
            target.update(_WORD.findall(choice["foods"]))
    if "海鲜" in excluded:
        excluded.update(("虾", "蟹", "生蚝", "贝类"))
    liked = current or liked
    limit = per_person(query, scope)
    if limit is None and not (liked or excluded or verify):
        return None
    return Dining(limit, frozenset(liked - excluded), frozenset(excluded), verify or bool(excluded))
