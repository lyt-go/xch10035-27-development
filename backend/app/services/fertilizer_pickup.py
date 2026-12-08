"""施肥领料领域服务：库房领料申请、实际发放、成分核对与余量可领人判定。

关键业务不变量（L5 场景）：
1. 一笔申请的预留/申请量、已发量、余量始终可对账（余量 = 预留量 - 已发量）。
2. 发放明细只追加、不改写；已领已用的 2kg 纯氮按真实成分锁定，
   任何把它改记成氮钾混合肥的尝试都被拒绝。
3. 原申请的历史发放不得重开成“第二次”；续领只能生成新的发放明细。
4. 同一库房批次上的竞争申请，按“专属预留 + 原单接续”规则判定实际可领人：
   L5 的 4kg 未发余量由 PICK-L5-01 原申请继续领；
   另一组 PICK-G2-01 即便依据合格，也不承接该预留批次，转待调配。
"""
from __future__ import annotations

from datetime import date as _date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def _to_kg(value: Any) -> float:
    """把 KG 字段（数字或带单位字符串）解析为千克数值。"""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip()
    for token in ("kg纯氮", "kg", "KG", "千克", "公斤"):
        text = text.replace(token, "")
    text = text.strip()
    if not text:
        return 0.0
    return float(text)


class FertilizerPickupService(BaseModuleService):
    MODULE = "fertilizer_pickup"
    ENTITY = "施肥领料单"
    LIST_FIELDS = [
        "领料编号", "单据类型", "叶样编号", "古树编号", "关联复查单", "关联分析编号",
        "申请组", "申请人", "肥料名称", "肥料成分", "批次编号",
        "申请量KG", "预留量KG", "已发量KG", "余量KG", "计量单位",
        "合格依据", "申请日期", "实际可领人", "可领状态", "分配结论",
    ]
    REQUIRED_FIELDS = ["领料编号", "申请组", "肥料成分"]
    STATUS_ORDER = ["待分配核对", "部分发放", "已发清", "转待调配", "已关闭"]
    ACTION_RULES = {
        "核对可领人": "待分配核对",
        "登记实发": "部分发放",
        "核对成分": "部分发放",
        "完成发放": "已发清",
        "转待调配": "转待调配",
        "关闭申请": "已关闭",
    }
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 登记与默认值
    # ------------------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return None, missing
        apply_kg = _to_kg(values.get("申请量KG") or values.get("申请量"))
        reserve_kg = _to_kg(values.get("预留量KG") or apply_kg)
        issued_kg = _to_kg(values.get("已发量KG"))
        entry["申请量KG"] = apply_kg
        entry["预留量KG"] = reserve_kg
        entry["已发量KG"] = issued_kg
        entry["余量KG"] = round(reserve_kg - issued_kg, 3)
        entry["发放明细"] = entry.get("发放明细") or []
        entry["实际可领人"] = entry.get("实际可领人") or ""
        entry["分配结论"] = entry.get("分配结论") or ""
        entry["可领状态"] = entry.get("可领状态") or "申请已受理，待核对批次可领额度"
        return entry, []

    # ------------------------------------------------------------------
    # 动作分派：结构化动作走领域方法，其余走基类状态流转
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "核对可领人":
            row = self.get_entry(entry_id)
            if row is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            report = self.verify_allocation(
                batch_code=row.get("批次编号") or None,
                sample_code=row.get("叶样编号") or None,
            )
            updated = self.get_entry(entry_id)
            line = next((item for item in report["lines"] if item["领料编号"] == updated.get("领料编号")), None)
            if line is None:
                return updated, "已刷新领料分配核对"
            return updated, f"领料列表已刷新：{line['实际可领人']}。{line['分配结论']}"
        if action == "登记实发":
            return self.issue(entry_id, values)
        if action == "核对成分":
            return self.verify_composition(entry_id)
        if action in ("更正已发成分", "重开原领用"):
            # 显式拦截：这两类操作在业务上永远不允许，返回失败且不改数据
            return self._guard_forbidden_reopen(entry_id, action, values)
        return super().run_action(entry_id, action, values)

    # ------------------------------------------------------------------
    # 发放：追加新明细，校验额度与成分，禁止重复发放同一笔编号
    # ------------------------------------------------------------------
    def issue(self, entry_id: int, data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        try:
            qty = _to_kg(data.get("quantity_kg") or data.get("实发量KG"))
        except (TypeError, ValueError):
            return None, "实发数量无效：请填写大于 0 的千克数"
        if qty <= 0:
            return None, "实发数量必须大于 0；未发放应保持 0，不能登记负数或空值"
        composition = str(data.get("composition") or data.get("肥料成分") or "").strip()
        if not composition:
            return None, "缺少肥料真实成分，无法按成分核对发放"

        with store.edit(self.MODULE):
            row = store.find(self.MODULE, entry_id)
            if row is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if row.get("status") == "已关闭":
                return None, f"领料单 {row.get('领料编号')} 已关闭，不能再登记发放"

            details: list[dict[str, Any]] = row.setdefault("发放明细", [])
            existing_codes = {item.get("发放编号") for item in details}
            issue_code = str(data.get("issue_code") or "").strip()
            if issue_code and issue_code in existing_codes:
                return None, (
                    f"发放编号 {issue_code} 已存在（原已领记录已锁定），"
                    "不得重开成第二次；余量续领请生成新的发放明细"
                )

            issued = round(sum(_to_kg(item.get("数量KG")) for item in details), 3)
            reserved = _to_kg(row.get("预留量KG") or row.get("申请量KG"))
            remaining = round(reserved - issued, 3)
            if qty > remaining + 1e-9:
                return None, (
                    f"发放超额：{row.get('领料编号')} 预留 {reserved:g}kg、已发 {issued:g}kg、"
                    f"余量仅 {remaining:g}kg，本次申请 {qty:g}kg"
                )

            # 成分一致性：同一预留批次的实物成分以原申请登记的真实成分为准；
            # 已发历史明细的成分不允许被新发放覆盖。
            batch_composition = str(row.get("肥料成分") or "").strip()
            if batch_composition and composition != batch_composition:
                return None, (
                    f"成分核对不一致：本单预留肥料成分为「{batch_composition}」，"
                    f"本次登记为「{composition}」；如化验结果要求改配方，应走复查单的下一次领用调整，"
                    "不得改写本批已发纯氮记录"
                )

            seq = len(details) + 1
            if not issue_code:
                issue_code = f"ISS-{row.get('领料编号', 'PICK')}-{seq:02d}"
            today = str(data.get("date") or _date.today().isoformat())
            new_line = {
                "发放编号": issue_code,
                "日期": today,
                "数量KG": qty,
                "成分": composition,
                "成分核对": f"按真实成分登记为{composition}，与批次成分一致",
                "领用人": data.get("operator") or row.get("申请人", ""),
                "用途": data.get("usage") or row.get("用途范围", ""),
                "用途株数": data.get("plant_scope") or "",
                "使用依据": data.get("basis") or row.get("合格依据", ""),
                "已使用": bool(data.get("used", True)),
                "使用量KG": qty if data.get("used", True) else 0,
                "状态": "已领（新发放明细，原发放记录不受影响）",
            }
            details.append(new_line)
            new_issued = round(issued + qty, 3)
            row["已发量KG"] = new_issued
            row["余量KG"] = round(reserved - new_issued, 3)
            row["status"] = "已发清" if row["余量KG"] <= 1e-9 else "部分发放"
            row["pending"] = row["status"] != "已发清"
            row.setdefault("发放日志", []).append({
                "时间": today, "发放编号": issue_code, "数量KG": qty,
                "成分": composition, "操作人": new_line["领用人"],
                "说明": f"续领发放 {qty:g}kg（新明细），累计已发 {new_issued:g}kg",
            })
            return row, (
                f"{row.get('领料编号')} 登记实发 {qty:g}kg {composition}（{issue_code}）；"
                f"累计已发 {new_issued:g}kg，库房余量 {row['余量KG']:g}kg；"
                "原发放明细保持不变，未重开历史领用"
            )

    def verify_composition(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """逐笔核对已发记录的真实成分，发现被改记（如纯氮→氮钾混合肥）即报错。"""
        row = self.get_entry(entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        problems: list[str] = []
        for item in row.get("发放明细", []):
            comp = str(item.get("成分") or "").strip()
            if not comp:
                problems.append(f"{item.get('发放编号')} 缺少成分")
            elif "混合" in comp or "复合" in comp or "NPK" in comp.upper():
                # 纯氮批次的已发记录若出现混合肥成分，说明历史被错误改写
                if "纯氮" in str(row.get("肥料成分", "")):
                    problems.append(
                        f"{item.get('发放编号')} 已发 {item.get('数量KG')}kg 原是纯氮，"
                        f"却被记成「{comp}」，与真实出库成分不符"
                    )
        if problems:
            return row, "成分核对发现问题：" + "；".join(problems)
        total = round(sum(_to_kg(i.get("数量KG")) for i in row.get("发放明细", [])), 3)
        return row, (
            f"{row.get('领料编号')} 成分核对一致：{len(row.get('发放明细', []))} 笔发放共 {total:g}kg，"
            f"全部按真实成分「{row.get('肥料成分')}」登记；已发纯氮未被改记为氮钾混合肥"
        )

    def _guard_forbidden_reopen(
        self, entry_id: int, action: str, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        row = self.get_entry(entry_id)
        code = str(values.get("issue_code") or values.get("发放编号") or "").strip()
        if action == "更正已发成分":
            target = next((i for i in row.get("发放明细", []) if i.get("发放编号") == code), None) if row else None
            if target is None and row is not None and row.get("发放明细"):
                target = row["发放明细"][0]
            old_comp = (target or {}).get("成分", "纯氮")
            return None, (
                f"已领出的肥料按真实成分核对锁定：{target.get('发放编号', code or '原发放') if target else code or '原发放'} "
                f"实际成分为「{old_comp}」，不能改记为「{values.get('composition') or values.get('成分') or '其他成分'}」；"
                "钾低更正只作用于下一次领用"
            )
        # 重开原领用
        first = row.get("发放明细", [{}])[0] if row else {}
        return None, (
            f"{row.get('领料编号') if row else entry_id} 的原领用 "
            f"{first.get('发放编号', '')}（{first.get('数量KG', '')}kg {first.get('成分', '纯氮')}，"
            "已领已用）已锁定，不得重开成第二次；余量续领请通过「登记实发」追加新发放明细"
        )

    # ------------------------------------------------------------------
    # 分配核对：刷新领料列表，判定批次未发余量的实际可领人
    # ------------------------------------------------------------------
    def verify_allocation(
        self,
        *,
        batch_code: str | None = None,
        sample_code: str | None = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        rows = list(store.rows(self.MODULE))
        target_batch = batch_code
        if not target_batch and sample_code:
            direct = next((r for r in rows if r.get("叶样编号") == sample_code), None)
            target_batch = (direct or {}).get("批次编号")
        batch_rows = [r for r in rows if r.get("批次编号") == target_batch] if target_batch else list(rows)

        primary = next(
            (r for r in batch_rows if str(r.get("单据类型")) == "领料申请" and _to_kg(r.get("预留量KG")) > 0),
            None,
        )
        if primary is None:
            primary = next((r for r in batch_rows if r.get("关联复查单")), None)

        prepared = round(sum(_to_kg(r.get("预留量KG") or r.get("申请量KG")) for r in batch_rows
                             if str(r.get("单据类型")) == "领料申请"), 3)
        # 批次实物余量以原预留单的对账数为准（竞争申请不增加库存）
        primary_issued = round(
            sum(_to_kg(i.get("数量KG")) for i in primary.get("发放明细", [])), 3
        ) if primary else 0.0
        primary_reserved = _to_kg(primary.get("预留量KG") or primary.get("申请量KG")) if primary else 0.0
        balance = round(primary_reserved - primary_issued, 3)

        lines: list[dict[str, Any]] = []
        for row in batch_rows:
            issued = round(sum(_to_kg(i.get("数量KG")) for i in row.get("发放明细", [])), 3)
            reserved = _to_kg(row.get("预留量KG") or 0)
            requested = _to_kg(row.get("申请量KG"))
            has_basis = bool(str(row.get("合格依据") or "").strip())
            is_primary = primary is not None and row["id"] == primary["id"]

            if is_primary:
                eligible_person = f"{row.get('申请人', '')}（{row.get('申请组', '')}）"
                decision = (
                    f"本批次 {primary_reserved:g}kg 为 {row.get('叶样编号')} 专属预留；"
                    f"已发 {primary_issued:g}kg，未发余量 {balance:g}kg 由原申请 {row.get('领料编号')} "
                    "沿原复查单继续领（续领追加新发放明细，不重开已发记录）"
                )
                status_text = f"余量{balance:g}kg待原单续领，实际可领人：{eligible_person}"
                allocatable = balance
                route = "原单继续领用"
            else:
                eligible_person = "不可承接本预留批次"
                if not has_basis:
                    decision = f"{row.get('领料编号')} 缺少合格依据，不予核对分配"
                    status_text = "依据不足，暂不分配"
                    route = "补合格依据后另案申请"
                else:
                    decision = (
                        f"{row.get('领料编号')}（{row.get('申请组')}）虽有合格依据，"
                        f"但申请的 {requested:g}kg 指向 {primary.get('领料编号') if primary else '原单'} "
                        f"专属预留批次的未发余量 {balance:g}kg；按预留优先规则，该余量仍归原单接续"
                    )
                    status_text = "申请有效但不承接本批，转库房同成分另备料/排队"
                    route = "转待调配（另备纯氮批次）"
                allocatable = 0.0

            line = {
                "id": row["id"],
                "领料编号": row.get("领料编号"),
                "单据类型": row.get("单据类型"),
                "叶样编号": row.get("叶样编号"),
                "申请组": row.get("申请组"),
                "申请人": row.get("申请人"),
                "申请量KG": requested,
                "预留量KG": reserved,
                "已发量KG": issued,
                "余量KG": round(reserved - issued, 3) if is_primary else requested,
                "合格依据": row.get("合格依据", ""),
                "依据合格": has_basis,
                "实际可领人": eligible_person,
                "可领KG": allocatable,
                "分配结论": decision,
                "可领状态": status_text,
                "后续路由": route,
                "is_primary": is_primary,
            }
            lines.append(line)

            if persist:
                with store.edit(self.MODULE):
                    live = store.find(self.MODULE, row["id"])
                    if live is not None:
                        live["实际可领人"] = eligible_person
                        live["分配结论"] = decision
                        live["可领状态"] = status_text
                        if not is_primary and has_basis:
                            live["status"] = "转待调配"
                            live["pending"] = True
                        elif is_primary and balance <= 1e-9:
                            live["status"] = "已发清"
                            live["pending"] = False

        eligible = next((line for line in lines if line["is_primary"]), None)
        return {
            "批次编号": target_batch,
            "样品": sample_code or (primary or {}).get("叶样编号"),
            "备料总量KG": prepared or primary_reserved,
            "已发总量KG": primary_issued,
            "未发余量KG": balance,
            "分配规则": "专属预留 + 原单接续：部分发放不消灭原申请对余量的承接权；竞争申请凭合格依据可受理但不挪用预留批次",
            "eligible": eligible,
            "lines": lines,
        }
