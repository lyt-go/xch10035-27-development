"""叶片分析领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

L5 场景扩展：迟到的化验回执（如钾）通过 ``record_receipt`` 正式补录，
空值（未回）与实测零值严格区分；补录只追加回执历史，不改写已发放肥料的成分依据。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def _is_number(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def format_percent(raw: Any) -> str:
    """把回执数值规范成带百分号的展示值；已是字符串（如 0.43%）则原样保留。"""
    if isinstance(raw, str):
        text = raw.strip()
        if text.endswith("%"):
            return text
        if _is_number(text):
            return f"{float(text):g}%"
        return text
    if isinstance(raw, (int, float)):
        return f"{raw:g}%"
    return str(raw)


class LeafAnalysisService(BaseModuleService):
    MODULE = "leaf_analysis"
    ENTITY = "分析记录"
    OPERATION_TERM = "确认均衡"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "分析编号", "古树编号", "叶片含氮", "叶片含磷", "叶片含钾",
        "微量元素", "分析人", "分析日期", "叶样编号",
    ]
    REQUIRED_FIELDS = ["分析编号", "古树编号", "叶片含氮"]
    STATUS_ORDER = ["已采样", "营养均衡", "缺素症状", "已补充"]
    ACTION_RULES = {"确认均衡": "营养均衡", "标记缺素": "缺素症状", "补充完成": "已补充"}
    NEGATIVE_ACTIONS = []

    def record_receipt(self, entry_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """在叶片分析记录上正式录入一项迟到的化验结果。

        - 空值/空字符串一律拒绝：未回必须保持“待补”，不能被写成 0；
        - 数值 0 是合法的实测零值，正常登记；
        - 每次补录追加一条回执记录，保留补录痕迹（断线重试由复查单层幂等控制）。
        """
        field = str(values.get("field") or "叶片含钾").strip()
        raw = values.get("value")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return None, f"{field} 回执为空：结果未回必须保持待补，不能用空值或 0 顶替"

        display = format_percent(raw)
        conclusion = str(values.get("conclusion") or "").strip()

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            entry[field] = display
            entry[f"{field}回执状态"] = "已回执"
            if conclusion:
                entry["本次回执判定"] = conclusion
            if values.get("operator"):
                entry["补录人"] = values["operator"]
            if values.get("date"):
                entry["补录日期"] = values["date"]
            entry.setdefault("回执记录", []).append({
                "指标": field,
                "结果": display,
                "判定": conclusion,
                "补录人": values.get("operator", ""),
                "日期": values.get("date", ""),
                "来源": values.get("source", "缺素待复查单补回检验"),
            })
            return entry, f"{self.ENTITY}已正式录入{field}={display}" + (f"（{conclusion}）" if conclusion else "")
