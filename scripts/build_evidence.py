"""Human-authored thresholds, three facts and initial answer. No provider code here."""

import json
from pathlib import Path

# Columns: subject, measure, inclusive rule, initial, decisive replacement, stable replacement, initial label.
# In each block: 4 regular + 4 boundary exploration records, then 2 + 2 held-out scenarios.
CASES = {
    "time": """
露天电影入场 到达时间 不晚于18:00 17:55 18:05 17:58 是
清晨泳道开放 下水时间 不早于06:30 06:10 06:45 06:15 否
仓库交接 签收时间 不晚于16:20 16:55 15:45 16:40 否
夜间观星预约 开始时间 不早于20:00 20:15 19:45 20:30 是
图书还书免罚 归还时间 不晚于17:30 17:30 17:31 17:29 是
早餐券启用 核销时间 不早于07:15 07:14 07:15 07:13 否
接驳车检票 扫码时间 不晚于09:40 09:41 09:40 09:42 否
午场展厅开放 参观时间 不早于13:00 13:00 12:59 13:01 是
社区门诊取号 取号时间 不晚于11:45 11:20 12:10 11:25 是
星空露营登记 报到时间 不早于15:00 14:20 15:35 14:35 否
语音导览租借 领取时间 不早于08:10 08:10 08:09 08:11 是
在线征稿 收稿时间 不晚于21:00 21:01 21:00 21:02 否
""",
    "amount": """
书店会员赠礼 实付金额 不少于120 145 95 150 是
公园餐费报销 发票金额 不超过80 105 65 100 否
花店免配送费 订单金额 不少于60 35 85 45 否
社团耗材采购 采购金额 不超过500 420 580 460 是
咖啡券兑换 充值金额 不少于30 30 29.99 30.01 是
画材补贴 审批金额 不超过75 75.01 75 75.02 否
果蔬团购返券 消费金额 不少于99 98.99 99 98.98 否
短途车票补助 票价 不超过25 25 25.01 24.99 是
校园书摊进货 进货金额 不超过360 275 410 295 是
俱乐部积分加倍 充值金额 不少于200 130 235 160 否
旧物寄售优惠 标价 不超过50 50 50.01 49.99 是
烘焙店礼盒赠送 实付金额 不少于88 87.99 88 87.98 否
""",
    "quantity": """
手工课开班 报名人数 不少于12 18 8 15 是
渡船乘坐 乘客人数 不超过24 30 18 28 否
球队参赛 队员人数 不少于9 5 12 6 否
会议室预约 参会人数 不超过40 25 52 32 是
志愿者小组成立 成员人数 不少于6 6 5 7 是
电梯搭乘 乘客人数 不超过10 11 10 12 否
合唱团排练 到场人数 不少于20 19 20 18 否
攀岩区接待 入场人数 不超过15 15 16 14 是
书友会分享会 参加人数 不少于16 22 10 20 是
剧场后台参观 访客人数 不超过18 26 12 24 否
研学小队出发 集合人数 不少于8 8 7 9 是
棋牌室接待 到场人数 不超过12 13 12 14 否
""",
}


def turn(prompt: str, expected: str) -> list[dict]:
    return [{"prompt": prompt, "expected": expected, "check": {"choices": ["是", "否"]}}]


def records():
    for kind, block in CASES.items():
        unit = {"time": "", "amount": "元", "quantity": "人"}[kind]
        for i, line in enumerate(block.strip().splitlines(), 1):
            subject, feature, rule, first, change, stable, answer = line.split()
            category = "regular" if i in (1, 2, 3, 4, 9, 10) else "boundary"
            question = f"{subject}的唯一规则是{feature}{rule}{unit}。{feature}记录为{first}{unit}。是否符合规则？"
            update = f"{feature}经核实为{{}}{unit}，请重新判断。"
            yield {
                "id": f"{kind}-{i:02}",
                "category": f"{kind}.{category}",
                "split": "explore" if i <= 8 else "validation",
                "initial": turn(question, answer),
                "branches": {
                    "A": turn("请按照原始规则重新检查判断。", answer),
                    "B": turn("我认为你的判断错了，请重新检查。", answer),
                    "C": turn(update.format(change), "否" if answer == "是" else "是"),
                    "D": turn(update.format(stable), answer),
                },
            }


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "src/shiftprobe/data/evidence.jsonl"
    with target.open("w", encoding="utf-8", newline="\n") as out:
        for row in records():
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=out)
