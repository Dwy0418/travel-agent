"""Food-allergy preflight using scoped official public advice, not medical claims.

A restaurant category, menu, rating or map entry cannot establish that the
actual dish and kitchen handling meet an individual's allergy requirements.
Current inventory has no independently verified meal-level allergen controls.
"""
import re

CHECKED="2027-01-02"
SOURCES=(
    {"title":"新疆市场监管局 · 旅游期间餐饮食品消费提示","url":"https://scjgj.xinjiang.gov.cn/xjaic/tzgg/202604/c972a12c99e4439f8d9df19383ed8103.shtml","published":"2026-04-24","detail":"旅游就餐时应向餐厅厨师说明食物过敏情况；预包装食品注意配料和过敏原信息。"},
    {"title":"英国食品标准局 FSA · 中餐过敏原操作指导","url":"https://www.food.gov.uk/sites/default/files/media/document/fsa-sfbb-chinese-cuisine-cross-contamination-food-allergies_0.pdf","published":"官方操作资料","detail":"调味品、烹调用油、器具与制备/上菜过程都可能影响实际过敏原接触；这是操作指导，并非某家门店的证明。"},
    {"title":"美国 FDA · 食物过敏与过敏原交叉接触","url":"https://www.fda.gov/food/nutrition-food-labeling-and-critical-foods/food-allergies","published":"公开监管资料","detail":"区分配料标示与实际交叉接触；不同食品共用设备可能带入过敏原。"},
)
FOODS=("海鲜","贝类","甲壳类","鱼虾","鱼类","虾","螃蟹","蟹","鱼","花生","坚果","核桃","杏仁","腰果","牛奶","乳制品","奶制品","奶粉","鸡蛋","蛋类","小麦","麸质","面筋","大豆","豆制品","芝麻","芒果","菠萝","猕猴桃","草莓","蘑菇")
NONFOOD=("花粉","尘螨","药物","抗生素","青霉素","化妆品","酒精消毒","猫毛","狗毛","紫外线","日晒","蚊虫","冷空气")
NEGATIVE=re.compile(r"(?:没有|并非|不是|无|不存在)(?:任何|明显|已知|食物|食品)?[^，。；;！？!?]{0,12}过敏|不(?:对[^，。；;！？!?]{1,12})?过敏|非过敏")
EXAMPLE=re.compile(r"^(?:比如|例如|假如|假设|举例)")


def identify(value,*,dietary=False):
    """Return explicit food allergy/clinical food-avoidance labels only."""
    found=[];previous_food=[]
    for clause in re.split(r"[，。；;！!？?\n]|但是|不过|而是|但",str(value or "")):
        clause=clause.strip()
        if not clause or EXAMPLE.match(clause) or NEGATIVE.search(clause):
            previous_food=[];continue
        if "乳糜泻" in clause and not re.search(r"(?:无|没有|不是|非)乳糜泻",clause):
            found.append("乳糜泻饮食要求")
        if re.search(r"(?:医生|医嘱|医学).{0,12}(?:严格)?无麸质|无麸质.{0,12}(?:医嘱|医学|医生)",clause):
            found.append("医学无麸质要求")
        if "过敏" not in clause:
            previous_food=[food for food in FOODS if food in clause and any(x in clause for x in ("不吃","不能吃","忌口","避免","禁食","不要吃"))]
            continue
        if previous_food and re.search(r"(?:因为|因|会|容易|食用后).{0,5}过敏|^过敏$",clause) and not any(term in clause for term in NONFOOD):
            found.extend(food+"过敏" for food in previous_food if not any(food!=other and food in other for other in previous_food))
        previous_food=[]
        positions=[m.start() for m in re.finditer("过敏",clause)]
        labels=[]
        for food in FOODS:
            for m in re.finditer(re.escape(food),clause):
                if any(0<=a-m.end()<=8 and not any(term in clause[m.end():a] for term in NONFOOD) for a in positions):
                    labels.append(food);break
                if re.search(r"过敏原(?:为|是|包括|有)?[^，。；;]{0,16}"+re.escape(food),clause):
                    labels.append(food);break
        # Remove redundant substrings, but do not assume different allergens
        # are interchangeable; only the traveler's explicit labels are used.
        labels=[food for food in labels if not any(food!=other and food in other for other in labels)]
        if labels:found.extend(food+"过敏" for food in labels);continue
        if re.search(r"(?:食物|食品|饮食|餐食)过敏|过敏原.{0,6}(?:严格|必须|不得|不能)|(?:严格|必须|不得|不能).{0,8}过敏原",clause):
            found.append("食物过敏（具体食物尚未明确）");continue
        specific=re.search(r"对([\u4e00-\u9fff]{1,12})过敏",clause)
        if specific and not any(term in specific[1] for term in NONFOOD) and dietary:
            found.append(specific[1]+"过敏")
        elif dietary and not any(term in clause for term in NONFOOD):
            found.append("饮食过敏（具体食物尚未明确）")
    return list(dict.fromkeys(found))


def requirements(c):
    return list(dict.fromkeys([*identify(c.get("dietary"),dietary=True),
                              *identify(c.get("request")),*identify(c.get("idea"))]))


def report(c):
    from . import self_meals
    labels=requirements(c);own=self_meals.enabled(c) and not self_meals.scope_issue(c)
    return {"required":bool(labels),"labels":labels,"checked_at":CHECKED,
            "scope":"饮食过敏资料核对 · 不是某道菜、门店或医疗安全证明",
            "release_allowed":not labels or own,
            "reason":(self_meals.NOTICE if own else "明确饮食过敏条件需要逐店、逐菜品核对配料、制备与交叉接触；当前没有独立证据闭合完整餐饮安排。" if labels else "本次未识别明确的食物过敏或医学饮食条件；普通偏好仍按实际公开餐厅信息安排，不作过敏安全保证。"),
            "rows":[
                {"title":"先明确本次饮食条件","ask":"具体需要避开的食物是什么？同行人是否另有独立要求？无需上传病历或个人证明。"},
                {"title":"预订或出发前核对具体门店","ask":"向餐厅说明需避开的食物，请其确认计划日期可提供的具体菜品、全部配料、酱汁及烹调用油。"},
                {"title":"核对制备及服务过程","ask":"请门店说明是否会共用设备、器具、油锅或备餐区域，以及如何避免交叉接触。不能确认时不要将该处当作已落实的餐食。"},
                {"title":"另行落实实际餐食安排","ask":"保留独立用餐时间与可行的实际餐食安排；按本人适用的专业指导及店家实际确认决定，不由随风替代。"},
            ],"sources":list(SOURCES)}


def blocker(c):
    from . import self_meals
    if self_meals.enabled(c):return self_meals.scope_issue(c)
    r=report(c)
    if not r["required"]:return ""
    return ("本次明确的饮食安全条件（"+"、".join(r["labels"])+"）尚无完整餐饮证据："
            "地图店名、口碑和公开菜单不能证明实际配料或交叉接触。为不误导执行，暂不发布正式餐厅行程。"
            "请先打开饮食安全核对表，向具体门店确认；不会擅自删去过敏要求。")
