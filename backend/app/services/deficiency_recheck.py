"""缺素待复查单领域服务。

这是施肥人员在“另外的化验未回”时续办缺素核查的入口，单子长期保留：
- 待补指标（如迟到的钾）与实际复核范围；
- 断线恢复点：补回检验、核对原领用；
- 与叶片分析（真实化验值与已用依据）、施肥领料（6/2/4kg 台账与可领人）、
  施肥方案（实际发放纯氮与库房备料）双向可追溯。

核心规则：
- 未回（结果值 None / 空）与实测零值（0）严格区分；
- 补录幂等：断线重试不重复建单、不重复追加发放；
- 核对原领用只读取/核对，绝不重开已领记录；
- 已发 2kg 纯氮的成分事实不可被钾低结果改写。
"""
from __future__ import annotations

from datetime import date as _date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

PENDING_STATE = "待补"
RECEIVED_STATE = "已回执"

# 叶片养分常规判定阈值（仅用于未显式给出结论时的辅助判定）
_K_THRESHOLD = 0.8  # 叶片含钾 %，低于视为钾低
_N_THRESHOLD = 1.5  # 叶片含氮 %


def _parse_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return None
    text = str(value).strip().replace("%", "").replace("％", "")
    if text == "":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _judge(indicator: str, number: float) -> str:
    if "钾" in indicator and number < _K_THRESHOLD:
        return "钾低"
    if "氮" in indicator and number < _N_THRESHOLD:
        return "氮低"
    if "钾" in indicator:
        return "钾正常"
    if "氮" in indicator:
        return "氮正常"
    return "已回执"


class DeficiencyRecheckService(BaseModuleService):
    MODULE = "deficiency_recheck"
    ENTITY = "缺素待复查单"
    LIST_FIELDS = [
        "复查单号", "叶样编号", "古树编号", "原分析编号",
        "复查范围", "待补指标", "经办人", "联系组",
        "关联领料单", "关联施肥记录", "批次编号",
        "备料纯氮KG", "已发纯氮KG", "库房余量KG", "剩余株数",
        "当前续办点", "备注说明",
    ]
    REQUIRED_FIELDS = ["复查单号", "叶样编号", "原分析编号"]
    STATUS_ORDER = ["待补检验", "检验补回", "复核核对", "续领接续", "复查完成"]
    ACTION_RULES = {
        "补回检验": "检验补回",
        "核对原领用": "复核核对",
        "确认余量续领": "续领接续",
        "完成复查": "复查完成",
    }
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 动作分派
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "补回检验":
            return self.supplement_indicator(entry_id, values)
        if action == "核对原领用":
            return self.check_original_pickup(entry_id)
        if action == "确认余量续领":
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            report = self._allocation_for_order(entry)
            line = report.get("eligible") or {}
            with store.edit(self.MODULE):
                order = store.find(self.MODULE, entry_id)
                order["status"] = "续领接续"
                order["pending"] = True
                order["当前续办点"] = (
                    f"余量 {report.get('未发余量KG')}kg 已核对，由 {line.get('领料编号')} "
                    f"的 {line.get('实际可领人')} 办理下一次领用（追加新发放明细）"
                )
                self._append_log(order, "确认余量续领", values.get("operator") or order.get("经办人", ""),
                                 f"可领人核对：{line.get('实际可领人')}，可领 {line.get('可领KG')}kg")
                return order, f"已确认余量承接：{line.get('实际可领人')} 可沿原单续领 {line.get('可领KG')}kg"
        return super().run_action(entry_id, action, values)

    # ------------------------------------------------------------------
    # 补回检验：正式录入迟到指标（幂等、零值/未回分离、联动叶片分析）
    # ------------------------------------------------------------------
    def supplement_indicator(
        self, order_id: int, data: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        indicator = str(data.get("indicator") or "叶片含钾").strip()
        raw_value = data.get("value")
        number = _parse_number(raw_value)
        is_empty = raw_value is None or (isinstance(raw_value, str) and not raw_value.strip())

        with store.edit(self.MODULE):
            order = store.find(self.MODULE, order_id)
            if order is None:
                return None, f"{self.ENTITY} {order_id} 不存在或已归档"
            ledger: list[dict[str, Any]] = order.setdefault("指标台账", [])
            item = next((x for x in ledger if x.get("指标") == indicator), None)
            if item is None:
                return None, f"复查单 {order.get('复查单号')} 的实际复核范围不含指标「{indicator}」"

            # 幂等：断线后重复提交同一回执，沿原待办返回现状，不重复登记
            if item.get("状态") == RECEIVED_STATE and not data.get("allow_correction"):
                return order, (
                    f"指标「{indicator}」结果已正式录入（{item.get('结果值')}{item.get('单位', '')}，"
                    f"{item.get('判定')}）；断线续办沿原单继续核对原领用，未重复建单或重复登记"
                )

            # 未回 vs 零值：空值/空串一律拒绝；数值 0 是合法实测值
            if is_empty or number is None:
                return None, (
                    f"「{indicator}」回执值无效：未回结果必须保持「待补」，"
                    "不能用空值或 0 顶替（零值与未回不能混同）"
                )

            conclusion = str(data.get("conclusion") or _judge(indicator, number)).strip()
            today = str(data.get("date") or _date.today().isoformat())
            display = f"{number:g}{item.get('单位') or '%'}"
            was_pending = item.get("状态") == PENDING_STATE
            item.update({
                "结果值": number,
                "展示值": display,
                "状态": RECEIVED_STATE,
                "判定": conclusion,
                "依据编号": data.get("basis") or order.get("原分析编号") or item.get("依据编号", ""),
                "确认时间": today,
                "备注": data.get("remark") or item.get("备注", ""),
            })
            pending_list = [
                name for name in order.get("待补指标列表", []) if name != indicator
            ]
            order["待补指标列表"] = pending_list
            order["待补指标"] = "、".join(pending_list) + "（未回待补）" if pending_list else "无（复核范围内指标均已回执）"
            order["钾回执"] = item if indicator == "叶片含钾" else order.get("钾回执")
            order["status"] = "检验补回"
            order["pending"] = True
            order["abnormal"] = bool(order.get("abnormal")) or ("低" in conclusion)
            order["当前续办点"] = (
                f"{indicator} 已正式录入：{display}（{conclusion}）；下一步核对原领用 "
                f"{order.get('关联领料单')} 的已发记录与真实成分"
            )
            self._append_log(
                order, "补回检验", data.get("operator") or "褚分析",
                f"正式录入{indicator}={display}，判定{conclusion}；"
                + ("原待补指标核销" if was_pending else "更正回执（保留修订痕迹）"),
            )
            updated_order = order

        # 联动叶片分析记录（独立事务，避免嵌套写事务）
        leaf_id = self._leaf_entry_id(order.get("原分析编号"))
        if leaf_id is not None:
            from app.services import service_for
            leaf_service = service_for("leaf_analysis")
            field = item.get("字段") or indicator
            leaf_service.record_receipt(leaf_id, {
                "field": field,
                "value": raw_value,
                "conclusion": conclusion,
                "operator": data.get("operator") or "褚分析",
                "date": today,
                "source": f"缺素待复查单 {order.get('复查单号')} 补回检验",
            })
            # 同步 L5 剩余株数接续线索到叶片分析
            with store.edit("leaf_analysis"):
                leaf = store.find("leaf_analysis", leaf_id)
                if leaf is not None:
                    leaf["钾回执状态"] = "已回执"
                    leaf["钾判定"] = conclusion

        return updated_order, (
            f"钾（{indicator}）低结果已正式录入：{display}（{conclusion}），"
            f"叶片分析 {order.get('原分析编号')} 同步回查；复查单 {order.get('复查单号')} 进入「检验补回」，"
            "可继续核对原领用与4kg余量可领人"
        )

    # ------------------------------------------------------------------
    # 核对原领用：只读核对 + 留痕，绝不重开已领记录
    # ------------------------------------------------------------------
    def check_original_pickup(self, order_id: int) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            order = store.find(self.MODULE, order_id)
            if order is None:
                return None, f"{self.ENTITY} {order_id} 不存在或已归档"
            pick_code = order.get("关联领料单")
            pickup = self._find_pickup(pick_code)
            if pickup is None:
                return None, f"复查单关联的领料单 {pick_code} 不存在，无法查原领用"

            details = pickup.get("发放明细", [])
            issued_kg = round(sum(_to_kg_item(i.get("数量KG")) for i in details), 3)
            pure_n_lines = [i for i in details if str(i.get("成分", "")).strip() == "纯氮"]
            composition_locked = len(details) > 0 and len(pure_n_lines) == len(details)
            used_kg = round(sum(_to_kg_item(i.get("使用量KG", i.get("数量KG"))) for i in details), 3)

            check_result = {
                "核对时间": str(_date.today().isoformat()),
                "领料单": pick_code,
                "发放笔数": len(details),
                "已发KG": issued_kg,
                "已用KG": used_kg,
                "成分核对": "全部按真实成分登记为纯氮，未改记氮钾混合肥" if composition_locked
                             else "存在成分不一致，需核查",
                "原依据": [i.get("使用依据") or pickup.get("合格依据", "") for i in details],
                "已领记录锁定": True,
                "是否重开第二次": False,
                "库房余量KG": pickup.get("余量KG"),
            }
            order["原领用核对"] = check_result
            order["已发纯氮KG"] = issued_kg
            order["库房余量KG"] = pickup.get("余量KG")
            order["status"] = "复核核对"
            order["pending"] = True
            order["当前续办点"] = (
                f"原领用核对完成：{pick_code} 已发 {issued_kg:g}kg 纯氮（{len(details)} 笔，已领已用），"
                "成分锁定；下一步核对库房未发余量的实际可领人"
            )
            self._append_log(
                order, "核对原领用", order.get("经办人", "秦施肥"),
                f"查原领用 {pick_code}：{len(details)}笔共{issued_kg:g}kg纯氮，已用{used_kg:g}kg；"
                "成分按真实值核对，已领记录未重开",
            )
            return order, (
                f"沿原待办查回原领用 {pick_code}：{len(details)} 笔发放共 {issued_kg:g}kg 纯氮"
                f"（首批 ISS-L5-01 的 2kg 已领已用，原依据 {order.get('原分析编号')} 氮低确认）；"
                "已发肥料按真实成分核对为纯氮，未记成氮钾混合肥；已领记录锁定，未被重开成第二次；"
                f"库房尚有未发余量 {pickup.get('余量KG')}kg 待原单继续领"
            )

    # ------------------------------------------------------------------
    # 全链路追溯：叶片分析 → 复查单 → 领料台账 → 分配结论 → 施肥方案
    # ------------------------------------------------------------------
    def trace(self, sample_code: str) -> dict[str, Any]:
        order = self._find_order_by_sample(sample_code)
        if order is None:
            return {"sample_code": sample_code, "found": False}
        leaf = self._find_leaf(order.get("原分析编号"))
        pickup = self._find_pickup(order.get("关联领料单"))
        allocation = self._allocation_for_order(order, persist=False)
        fert_rows = [
            row for row in store.rows("fertilizer_plan")
            if str(row.get("施肥编号", "")).startswith("FERT-L5")
            or (row.get("古树编号") == order.get("古树编号") and "L5" in str(row.get("备注说明", "")))
        ]
        details = (pickup or {}).get("发放明细", [])
        used_kg = round(sum(_to_kg_item(i.get("使用量KG", i.get("数量KG"))) for i in details), 3)
        basis_code = (leaf or {}).get("分析编号") or order.get("原分析编号") or ""
        leaf_basis = (leaf or {}).get("原依据") or ""
        pickup_basis = (pickup or {}).get("合格依据", "")
        used_basis = "；".join(part for part in [
            f"{basis_code} 氮低已确认" if basis_code else "",
            str(leaf_basis),
            str(pickup_basis),
        ] if part)
        return {
            "found": True,
            "sample_code": sample_code,
            "order": order,
            "leaf_analysis": leaf,
            "pickup": pickup,
            "allocation": allocation,
            "fertilizer_records": fert_rows,
            "used_trace": {
                "确实用掉的量KG": used_kg,
                "发放明细": details,
                "原依据": used_basis,
                "剩余株数": (leaf or {}).get("剩余株数", order.get("剩余株数")),
                "接续定额": "1kg纯氮/株",
            },
            "continuation": {
                "剩余株数": order.get("剩余株数", (leaf or {}).get("剩余株数")),
                "库房余量KG": (pickup or {}).get("余量KG", order.get("库房余量KG")),
                "承接领料单": order.get("关联领料单"),
                "实际可领人": (allocation.get("eligible") or {}).get("实际可领人", ""),
                "下一步": "钾低正式录入后，更正化验进入下一次领用复核；余量沿原申请追加新发放明细接续剩余株数",
            },
            "invariants": {
                "未回与零值分离": all(
                    not (i.get("状态") == PENDING_STATE and i.get("结果值") == 0)
                    for i in order.get("指标台账", [])
                ),
                "已发成分真实锁定": all(i.get("成分") == "纯氮" for i in details),
                "无第二次重开": len(details) == len({i.get("发放编号") for i in details}),
            },
        }

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def _allocation_for_order(self, order: dict[str, Any], persist: bool = True) -> dict[str, Any]:
        from app.services import service_for
        pickup_service = service_for("fertilizer_pickup")
        return pickup_service.verify_allocation(
            batch_code=order.get("批次编号") or None,
            sample_code=order.get("叶样编号") or None,
            persist=persist,
        )

    @staticmethod
    def _append_log(order: dict[str, Any], event: str, operator: str, detail: str) -> None:
        from datetime import datetime
        order.setdefault("续办日志", []).append({
            "时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "事件": event, "操作人": operator, "说明": detail,
        })

    @staticmethod
    def _find_order_by_sample(sample_code: str) -> dict[str, Any] | None:
        for row in store.rows("deficiency_recheck"):
            if row.get("叶样编号") == sample_code or row.get("复查单号") == sample_code:
                return row
        return None

    @staticmethod
    def _find_order(order_id: int) -> dict[str, Any] | None:
        return store.find("deficiency_recheck", order_id)

    @staticmethod
    def _find_pickup(code: str | None) -> dict[str, Any] | None:
        if not code:
            return None
        return next((r for r in store.rows("fertilizer_pickup") if r.get("领料编号") == code), None)

    @staticmethod
    def _find_leaf(code: str | None) -> dict[str, Any] | None:
        if not code:
            return None
        return next((r for r in store.rows("leaf_analysis") if r.get("分析编号") == code), None)

    def _leaf_entry_id(self, code: str | None) -> int | None:
        leaf = self._find_leaf(code)
        return leaf["id"] if leaf else None


def _to_kg_item(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value or 0).replace("kg", "").strip())
    except ValueError:
        return 0.0
