"""Public visit/transport eligibility reminders, never a personal qualification or quote."""
from . import booking_window

OPTIONS={"student":"学生票资格","family":"儿童与随行票","senior":"长者票及服务"}
NOTICE="仅按你主动勾选的主题列出本行程匹配的官方规则。无需填写姓名、年龄、证件或学校；不判断本人资格、不减少行程预算、不代订。实际资格、日期、库存、席别以官方办理结果为准。"
RULES={
    ("12306","student"):(
        "学生票资格与适用区间",
        "核对实际乘车区间是否属于本人家庭居住地和学校之间的优惠范围。普通旅行目的地不能仅凭学生身份使用学生票；查本学年优惠余次、适用席别及资质核验，在12306办理。",
        "https://kyfw.12306.cn/otn/gonggao/student.html"),
    ("12306","family"):(
        "儿童票与免费儿童申报",
        "按乘车日年龄核对：随成人乘车，满6岁未满14岁需儿童优惠票，14岁起按全价。每名持票成人可免费带1名未满6岁且不占席儿童；超员或需占席请核对儿童票，免费儿童也应提前申报。",
        "https://help.12306.cn/cms/answer/h5/00157346038294023038448a5bdbefe0"),
    ("12306","senior"):(
        "长者卧铺候补服务",
        "如选择卧铺，12306候补规则对60岁以上旅客优先分配下铺；下铺已售完可能分配其他铺别。请核对实际订单和同行席位。未取得本次车次有效长者优惠票证据，不预估折扣。",
        "https://mobile.12306.cn/otsmobile/h5/otsbussiness/houbuRules/houbuRules.html"),
    ("故宫博物院","student"):(
        "故宫大门学生票",
        "馆方学生优惠面向年满18周岁的本科及以下学生，不含成人教育和研究生；核对适用证明和真实预约票种，持官方要求的证件入馆。仍需预约，不直接以学生身份减价。",
        "https://young.dpm.org.cn/category/122"),
    ("故宫博物院","family"):(
        "故宫未成年人参观",
        "馆方对未满18周岁中国公民（含港澳台居民）及取得永久居留权的适用外籍未成年人实行免费参观，但仍须预约。请按每名同行者的证件和适用票种办理，陪同成人不视作当然免票。",
        "https://young.dpm.org.cn/category/122"),
    ("故宫博物院","senior"):(
        "故宫长者票",
        "满60周岁的长者凭有效身份证原件可享大门票半价，仍需实名预约；具体参观项目与实际购票优惠以馆方办理结果为准。",
        "https://young.dpm.org.cn/category/122"),
    ("国家博物馆","family"):(
        "国博同行预约人数",
        "馆方预约须知列明每个账号每周最多办理1次、一次最多预约5人。亲子及家庭同行请按实际成员逐一核对预约信息，不把免费参观当作无需预约。",
        "https://wapticket.chnmuseum.cn/museum/"),
    ("国家博物馆","senior"):(
        "国博长者绿色核验通道",
        "满60周岁旅客可凭预约证件原件及预约成功信息，在预约时段由北门绿色通道核验。不是免预约，也不能据此证明全程无障碍。",
        "https://www.chnmuseum.cn/cg/"),
}


def collect(tasks):
    """Use only the exact source-matched service windows computed from current items.

    The result lists public policy choices, not any passenger's status;
    grouping by service and topic avoids duplicate outward/return explanations.
    """
    groups={}
    for task in tasks or ():
        window=task.get("booking_window")
        if not isinstance(window,dict):
            continue
        label=window.get("label")
        for topic in OPTIONS:
            rule=RULES.get((label,topic))
            if not rule:
                continue
            key=(label,topic)
            title,action,source=rule
            row=groups.setdefault(key,dict(topic=topic,service=label,title=title,
                action=action,source=source,checked_at=booking_window.CHECKED,visits=[]))
            visit=f'{task["title"]} · {task["when"]}'
            if visit not in row["visits"]:
                row["visits"].append(visit)
    return list(groups.values())


def selected(rows, topics):
    # No free form, identity or medical details; explicit known choice only.
    choices={v for v in topics if isinstance(v,str) and v in OPTIONS} if isinstance(topics,(list,tuple)) else set()
    return [r for r in rows or () if r.get("topic") in choices]


def export_text(rows, topics):
    allowed=[t for t in OPTIONS if isinstance(topics,(list,tuple)) and t in topics]
    report=selected(rows,allowed)
    lines=["随风 · 本次同行权益核对",NOTICE,"分享前请检查以下自行选择的主题。"]
    for topic in allowed:
        lines += ["", OPTIONS[topic]]
        matches=[r for r in report if r["topic"]==topic]
        if not matches:
            lines += ["本行程尚无足够匹配的官方权益依据；按实际场馆或承运方入口自行核对，不推断优惠。"]
        for r in matches:
            lines += [r["title"],"适用行程："+ " / ".join(r["visits"]),r["action"],
                      "官方来源（"+r["checked_at"]+"查阅）："+r["source"]]
    return "\n".join(lines)
