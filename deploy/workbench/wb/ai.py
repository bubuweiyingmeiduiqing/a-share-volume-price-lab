# -*- coding: utf-8 -*-
"""
AI 解读层（AI1~AI6，DeepSeek）

铁律（设计文档三条 + AC-AI.1~5）：
  1. AI 只读不查：DeepSeek 不查数据、不编数字，只读注入的数据块。
  2. 输出中的任何数字只能等于输入数据块中的值，否则标「数据缺失」。
  3. 不输出具体买卖建议，仅给「参考」并标注非建议。
  4. 基本面/产业链/宏观标注「AI 推断，非实时查证」。

API key 从环境变量 DEEPSEEK_API_KEY 读取（不硬编码）。
temperature=0 保证关键数字可复现（AC-AI 重复性验收）。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-chat"

# .env 查找顺序（不硬编码、不进 git）：
#   1) 环境变量 DEEPSEEK_API_KEY（最高优先，cron 可通过 env 注入）
#   2) 工作台根目录 deploy/workbench/.env
#   3) ~/.workbench/env
_ENV_PATHS = [
    Path(__file__).resolve().parent.parent / ".env",
    Path.home() / ".workbench" / "env",
]


def _load_env_key() -> str:
    """从环境变量或受保护文件读取 DEEPSEEK_API_KEY。绝不硬编码。"""
    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if key:
        return key
    for p in _ENV_PATHS:
        try:
            if p.exists():
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("DEEPSEEK_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


class DeepSeekClient:
    """DeepSeek 客户端。key 从环境变量 DEEPSEEK_API_KEY 或受保护文件读。"""

    def __init__(self, api_key: str | None = None, model: str = DEFAULT_MODEL,
                 temperature: float = 0.0, timeout: int = 60):
        # None=自动从环境/.env 读；显式传值（含空串）则不再 fallback，
        # 保证「显式空 key」能正确触发缺 key 报错（测试可复现）。
        self.api_key = _load_env_key() if api_key is None else api_key
        self.model = model
        self.temperature = temperature
        self.timeout = timeout

    def chat(self, system: str, user: str) -> str:
        import requests
        if not self.api_key:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY（环境变量未设置）")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.temperature,
            "stream": False,
        }
        resp = requests.post(DEEPSEEK_URL, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }, data=json.dumps(payload), timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


# ---------------------------------------------------------------------------
# 数字一致性校验（AC-AI.2 核心验收方法）
# ---------------------------------------------------------------------------

def extract_numbers(text: str) -> set[str]:
    """提取文本中所有数字（含小数、百分号），归一化为字符串集合。

    先剔除日期(YYYY-MM-DD)与时间(HH:MM)整段，避免把年月日/时分误判为数据数字。
    保留负号与百分号语义（负数涨跌幅仍需区分方向）。
    """
    cleaned = re.sub(r"\d{4}-\d{1,2}-\d{1,2}", " ", text)  # 日期 2026-12-03
    cleaned = re.sub(r"\d{1,2}:\d{2}", " ", cleaned)       # 时间 15:45
    nums = set()
    for m in re.finditer(r"-?\d+(?:\.\d+)?%?", cleaned):
        token = m.group(0)
        # 归一化：去尾随 %
        token = token.rstrip("%")
        try:
            f = float(token)
            # 保留两位小数，去除浮点噪声
            nums.add(f"{f:.2f}")
        except ValueError:
            pass
    return nums


def collect_input_numbers(data_block: dict) -> set[str]:
    """递归收集输入数据块中的所有数字（归一化两位小数）。

    字符串里的数字（如名称/代码「沪深300」「PCB237」）也纳入输入允许集合，
    避免把指数名/代码里的数字误判为 AI 编造。
    """
    nums = set()

    def walk(x):
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            nums.add(f"{float(x):.2f}")
        elif isinstance(x, str):
            nums.update(extract_numbers(x))
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(k)  # 键名里的数字（如「沪深300」）也纳入
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(data_block)
    return nums


def check_number_consistency(output_text: str, data_block: dict) -> dict:
    """
    AC-AI.2 校验：AI 输出中的数字是否都 ∈ 输入数据块数字集合。
    返回：violations（越界数字列表）+ passed 布尔。

    匹配规则：
      1. 精确匹配（含符号）；
      2. 绝对值兜底匹配——涨跌方向由上下文「上涨/下跌」承担，
         输出「下跌 1.32%」应能匹配输入「-1.32」，不算越界。
    仍报出的 violations 即「数据块之外、且非方向重述」的数字（推导值/真编造），供人工审查。
    """
    out_nums = extract_numbers(output_text)
    in_nums = collect_input_numbers(data_block)
    in_abs = {f"{abs(float(n)):.2f}" for n in in_nums if n.lstrip("-").replace(".", "", 1).isdigit()}
    violations = sorted(n for n in out_nums
                        if n not in in_nums and n not in in_abs)
    return {"passed": len(violations) == 0, "violations": violations,
            "output_numbers": sorted(out_nums), "input_numbers": sorted(in_nums)}


# ---------------------------------------------------------------------------
# 6 个调用点
# ---------------------------------------------------------------------------

_SYSTEM_BASE = (
    "你是量化研究工作台的解读助手。铁律：\n"
    "1. 你只能使用【数据块】中给出的数字，禁止引用数据块之外的任何数字；"
    "数据块缺失的字段，一律写「数据缺失」，禁止编造。\n"
    "2. 你只做解读、综合、叙事，不做买卖决策；涉及买卖时只写「参考」，并标注「非投资建议」。\n"
    "3. 基本面/产业链/宏观等数据块未提供的判断，标注「AI 推断，非实时查证」。\n"
    "4. 每个引用的数字必须带其【来源·时间】。\n"
)


def _call(client: DeepSeekClient, instruction: str, data_block: dict) -> str:
    user = instruction + "\n\n【数据块】\n" + json.dumps(data_block, ensure_ascii=False, indent=1, default=str)
    return client.chat(_SYSTEM_BASE, user)


def ai1_daily_review(client: DeepSeekClient, data_block: dict) -> str:
    """AI1 每日复盘叙事。输出：事实/推论/结论/风险。"""
    inst = ("请基于数据块写当日复盘，严格按四段输出：\n"
            "【事实】列出关键数据（带来源时间）；\n"
            "【推论】数据之间的关系；\n"
            "【结论】一句话总结；\n"
            "【风险】需要警惕的点。")
    return _call(client, inst, data_block)


def ai2_stock_seven_dim(client: DeepSeekClient, data_block: dict) -> str:
    """AI2 七维个股分析。输出：七维打分 + 结论分层。"""
    inst = ("请对个股做七维分析（基本面/技术面/资金面/情绪面/估值面/产业链/宏观），"
            "每维给 0-10 打分并注明依据。技术/资金/估值面只用数据块数值；"
            "基本面/产业链/宏观标注「AI 推断，非实时查证」。"
            "最后给出【结论分层】事实/推论/预设/结论/风险/失效条件。"
            "标注：本分析仅供参考，非投资建议。")
    return _call(client, inst, data_block)


def ai3_holding_plan(client: DeepSeekClient, data_block: dict) -> str:
    """AI3 持仓计划。输出：状态/触发条件/失效/风险。"""
    inst = ("请基于持仓数据给出计划，按四段输出：\n"
            "【状态】当前四态；\n"
            "【触发条件】什么信号触发加减仓；\n"
            "【失效条件】什么情况本计划失效；\n"
            "【风险】主要风险。"
            "只用数据块数值，缺失写「数据缺失」。标注：仅供参考，非投资建议。")
    return _call(client, inst, data_block)


def ai4_market_state(client: DeepSeekClient, data_block: dict) -> str:
    """AI4 市场状态解读。输出：3句话 + 手紧/松依据。"""
    inst = ("请用 3 句话解读当前市场状态（情绪温度 + 估值周期），"
            "然后单独列出「手紧/手松依据」。只用数据块数值。")
    return _call(client, inst, data_block)


def ai5_signal_conflict(client: DeepSeekClient, data_block: dict) -> str:
    """AI5 信号共振/冲突。输出：共振/冲突分析。"""
    inst = ("请分析各策略信号是否共振或冲突：\n"
            "【共振】哪些信号方向一致；\n"
            "【冲突】哪些信号矛盾，如何理解。只用数据块数值。")
    return _call(client, inst, data_block)


def ai6_rotation_narrative(client: DeepSeekClient, data_block: dict) -> str:
    """AI6 轮动叙事。输出：资金从X流向Y（≤3句）。"""
    inst = ("请用不超过 3 句话描述资金轮动方向（候选行业 + 依据），"
            "格式：资金从 X 流向 Y。只用数据块数值。")
    return _call(client, inst, data_block)


# 调用点注册表
AI_CALLS = {
    "AI1": ai1_daily_review,
    "AI2": ai2_stock_seven_dim,
    "AI3": ai3_holding_plan,
    "AI4": ai4_market_state,
    "AI5": ai5_signal_conflict,
    "AI6": ai6_rotation_narrative,
}
