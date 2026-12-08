"""缺素待复查单与施肥领料的场景接口。

通用资源路由（/api/{module} 与 /api/{module}/{id}/actions）已覆盖登记和动作；
本路由只提供跨模块的结构化作业接口：补回化验回执、核对原领用、L5 全链路追溯、
领料分配核对与实发登记。业务判断全部在 app/services 中，路由层只做参数收发。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import CorrectCompositionRequest, IssueRequest, SupplementRequest
from app.services import service_for

router = APIRouter(prefix="/api", tags=["缺素待复查与领料核对"])


def _recheck_service():
    service = service_for("deficiency_recheck")
    if service is None:  # pragma: no cover - 注册表完整时不会发生
        raise HTTPException(status_code=404, detail="未知业务模块：deficiency_recheck")
    return service


def _pickup_service():
    service = service_for("fertilizer_pickup")
    if service is None:  # pragma: no cover
        raise HTTPException(status_code=404, detail="未知业务模块：fertilizer_pickup")
    return service


@router.get("/deficiency_recheck/scenario/{sample_code}")
def scenario_trace(sample_code: str) -> dict:
    """按叶样编号（如 L5）返回 叶片分析→复查单→领料→分配→施肥方案 全链路追溯。"""
    result = _recheck_service().trace(sample_code)
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=f"未找到叶样 {sample_code} 的缺素待复查单")
    return result


@router.post("/deficiency_recheck/{order_id}/supplement")
def supplement_indicator(order_id: int, payload: SupplementRequest) -> dict:
    """正式补录迟到的化验指标（L5 钾低回执）；断线重试幂等。"""
    entry, message = _recheck_service().supplement_indicator(
        order_id, payload.model_dump(exclude_none=True)
    )
    if entry is None:
        return {"ok": False, "message": message, "entry": None}
    return {"ok": True, "message": message, "entry": entry}


@router.post("/deficiency_recheck/{order_id}/check-pickup")
def check_original_pickup(order_id: int) -> dict:
    """沿原待办查回原领用记录，核对已发数量与真实成分（不重开已领记录）。"""
    entry, message = _recheck_service().check_original_pickup(order_id)
    if entry is None:
        return {"ok": False, "message": message, "entry": None}
    return {"ok": True, "message": message, "entry": entry}


@router.get("/fertilizer_pickup/allocation")
def pickup_allocation(
    sample: str = Query(default="L5", description="叶样编号，如 L5"),
    batch: str | None = Query(default=None, description="库房批次编号，不传则按叶样定位"),
    persist: bool = Query(default=True, description="是否把核对结论写回领料单"),
) -> dict:
    """刷新施肥领料列表并核对批次未发余量的实际可领人。"""
    return _pickup_service().verify_allocation(batch_code=batch, sample_code=sample, persist=persist)


@router.post("/fertilizer_pickup/{pickup_id}/issue")
def issue_pickup(pickup_id: int, payload: IssueRequest) -> dict:
    """对领料单登记一笔实际发放（追加新发放明细；额度、成分、编号防重校验）。"""
    entry, message = _pickup_service().issue(pickup_id, payload.model_dump(exclude_none=True))
    if entry is None:
        return {"ok": False, "message": message, "entry": None}
    return {"ok": True, "message": message, "entry": entry}


@router.post("/fertilizer_pickup/{pickup_id}/correct-composition")
def correct_composition(pickup_id: int, payload: CorrectCompositionRequest) -> dict:
    """尝试更正已发记录成分——已领出肥料按真实成分锁定，此接口恒拒绝并说明原因。"""
    entry, message = _pickup_service()._guard_forbidden_reopen(
        pickup_id, "更正已发成分",
        {"issue_code": payload.issue_code, "composition": payload.composition},
    )
    return {"ok": False, "message": message, "entry": entry}
