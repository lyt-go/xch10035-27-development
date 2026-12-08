"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 结构化动作参数（如补回化验结果的指标/数值、领料实发数量与成分）；
    # 老客户端只传 action 时默认为空字典，行为与旧契约完全一致。
    values: dict[str, Any] = Field(default_factory=dict)


class SupplementRequest(BaseModel):
    """缺素待复查单上正式补录一个迟到的化验指标（如钾回执）。"""

    indicator: str = "叶片含钾"
    value: str | int | float | None = None
    unit: str | None = "%"
    conclusion: str | None = None
    operator: str | None = None
    date: str | None = None
    basis: str | None = None
    remark: str | None = None


class IssueRequest(BaseModel):
    """领料单登记一笔实际发放（生成新的发放明细，绝不重开历史发放）。"""

    quantity_kg: float
    composition: str = "纯氮"
    operator: str | None = None
    date: str | None = None
    usage: str | None = None
    plant_scope: str | None = None
    issue_code: str | None = None


class CorrectCompositionRequest(BaseModel):
    """尝试更正某笔已发记录的真实成分（已领出的肥料按真实成分锁定核对）。"""

    issue_code: str
    composition: str
