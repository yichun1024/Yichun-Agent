"""Build original sample corpora for the three knowledge bases (xlsx + docx)."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent / "resources" / "dataset"


def build_attractions(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "attractions"
    ws.append(["城市", "景点", "等级", "参考门票", "建议游玩时长", "简介"])
    rows = [
        ("上海", "外滩", "5A", "免费", "2小时", "黄浦江畔万国建筑博览群，夜景知名，适合傍晚散步。"),
        ("上海", "豫园", "5A", "40元", "2小时", "明代江南园林，城隍庙商圈，适合体验老城厢文化。"),
        ("上海", "上海博物馆", "国家一级", "免费", "3小时", "中国古代艺术收藏丰富，需提前预约。"),
        ("北京", "故宫博物院", "5A", "60元", "4小时", "明清皇家宫殿建筑群，需提前实名预约。"),
        ("北京", "颐和园", "5A", "30元", "3小时", "清代皇家园林，昆明湖与长廊为代表性景观。"),
        ("杭州", "西湖", "5A", "免费", "4小时", "世界文化遗产，环湖步道与十景适合慢行。"),
        ("成都", "宽窄巷子", "4A", "免费", "2小时", "清代街巷格局，适合体验川西民俗与小吃。"),
        ("深圳", "莲花山公园", "4A", "免费", "2小时", "登顶可俯瞰福田中心区，适合晨间锻炼。"),
        ("广州", "陈家祠", "5A", "10元", "1.5小时", "岭南传统建筑艺术代表，木雕砖雕精美。"),
        ("西安", "秦始皇兵马俑", "5A", "120元", "3小时", "世界文化遗产，建议提前预约并请讲解。"),
    ]
    for row in rows:
        ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def build_docx(path: Path, sections: list[tuple[str, list[str]]]) -> None:
    doc = Document()
    for heading, paragraphs in sections:
        doc.add_heading(heading, level=1)
        for para in paragraphs:
            doc.add_paragraph(para)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def main() -> None:
    build_attractions(ROOT / "tourist_attraction.xlsx")
    build_docx(
        ROOT / "business_travel_policy.docx",
        [
            (
                "差旅住宿标准",
                [
                    "住宿费用按职级与城市等级分档控制。一线城市 P7-P8 职级每晚上限 900 元，P5-P6 职级每晚上限 600 元。",
                    "新一线城市 P7-P8 职级每晚上限 700 元，P5-P6 职级每晚上限 450 元。其他城市 P7-P8 职级每晚上限 500 元。",
                    "超出住宿标准的，需要在差旅申请中说明理由，并由部门负责人审批通过后方可报销。",
                ],
            ),
            (
                "交通舱位标准",
                [
                    "P5-P6 职级乘坐飞机限经济舱，高铁限二等座。P7-P8 职级可乘坐公务舱与高铁一等座。",
                    "P9 及以上职级可乘坐头等舱与高铁商务座。所有舱位选择需与出差事由及行程紧急程度匹配。",
                ],
            ),
            (
                "提交审批要求",
                [
                    "预计差旅总费用超过 5000 元（P5-P8 职级）需要在出发前提交差旅申请并完成审批。",
                    "差旅申请应至少提前 3 个工作日提交；紧急出差需在申请中注明原因。",
                ],
            ),
        ],
    )
    build_docx(
        ROOT / "business_travel_guidelines.docx",
        [
            (
                "出行注意事项",
                [
                    "出行前请确认证件有效期，国内航班需携带有效身份证件，国际行程需检查签证与护照有效期。",
                    "乘坐高铁建议提前 45 分钟到达车站，乘坐飞机建议提前 90 分钟到达机场。",
                ],
            ),
            (
                "报销规定",
                [
                    "报销需在差旅结束后 15 个工作日内提交，发票抬头须为公司全称，发票内容应与实际行程一致。",
                    "同一张发票不得重复报销；电子发票需保留原始文件备查。",
                ],
            ),
            (
                "安全与行为准则",
                [
                    "出差期间应遵守当地法律法规与公司行为准则，不得接受供应商安排的高消费娱乐活动。",
                    "夜间出行尽量选择正规交通工具，并将行程告知同事或家人。",
                ],
            ),
        ],
    )
    print("dataset generated:", sorted(p.name for p in ROOT.iterdir()))


if __name__ == "__main__":
    main()
