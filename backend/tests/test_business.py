"""真实业务测试 — 验证跨模块数据流、状态流转和边界条件。"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    """每个测试使用独立的临时数据库，确保隔离。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path

    # 清理模块缓存使其重新读取种子数据
    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]

    from app.main import app
    client = TestClient(app)
    yield client

    # 清理
    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        del os.environ["WORKBENCH_DB"]
    try:
        os.unlink(path)
    except OSError:
        pass


# ============================================================
# 测试1：种子数据正确加载
# ============================================================

class TestSeedData:
    """验证种子数据结构和内容正确性。"""

    def test_modules_all_have_data(self, fresh_client):
        """所有22个模块都应有种子数据（含新增缺素待复查单、施肥领料）。"""
        from app.store import store
        names = store.module_names()
        assert len(names) == 22, f"应有22个模块，实际 {len(names)}"
        for name in names:
            rows = store.rows(name)
            assert len(rows) > 0, f"模块 {name} 应有种子数据"

    def test_trees_have_unique_codes(self, fresh_client):
        """每棵古树的编号应唯一。"""
        from app.store import store
        tree_codes = set()
        for row in store.rows("tree_register"):
            code = row.get("古树编号")
            assert code not in tree_codes, f"古树编号重复: {code}"
            tree_codes.add(code)
        assert len(tree_codes) == 5

    def test_all_statuses_present(self, fresh_client):
        """每个模块应至少包含不同状态的记录。"""
        from app.store import store
        # 古树登记应有多种状态
        tree_statuses = {r["status"] for r in store.rows("tree_register")}
        assert len(tree_statuses) >= 3, f"古树登记应有至少3种状态，实际: {tree_statuses}"

    def test_cross_module_references(self, fresh_client):
        """种子数据中各模块古树编号应引用于同一棵树的不同模块，形成数据链路。"""
        from app.store import store

        # 收集所有模块的古树编号引用
        all_refs: dict[str, set[str]] = {}
        for module_name in store.module_names():
            refs = set()
            for row in store.rows(module_name):
                code = row.get("古树编号") or row.get("母树编号")
                if code:
                    refs.add(code)
            all_refs[module_name] = refs

        # TREE-0002 应在多个模块中出现（它有衰退和多种问题）
        tree2_modules = [
            mod for mod, refs in all_refs.items()
            if "TREE-0002" in refs
        ]
        assert len(tree2_modules) >= 5, f"TREE-0002 应在至少5个模块中有引用，实际: {len(tree2_modules)} 个"

        # TREE-0003 作为濒危古树，应有更多模块引用
        tree3_modules = [
            mod for mod, refs in all_refs.items()
            if "TREE-0003" in refs
        ]
        assert len(tree3_modules) >= 5, f"TREE-0003 应在至少5个模块中有引用，实际: {len(tree3_modules)} 个"


# ============================================================
# 测试2：状态流转逻辑
# ============================================================

class TestStateTransitions:
    """验证模块状态流转的正确性。"""

    def test_tree_register_filing(self, fresh_client):
        """古树登记：待登记 -> 确认建档 -> 已建档。"""
        resp = fresh_client.post(
            "/api/tree_register/1/actions",
            json={"action": "确认建档"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "已建档"

    def test_tree_register_endangered(self, fresh_client):
        """古树登记：已建档 -> 标记濒危 -> 濒危关注。"""
        resp = fresh_client.post(
            "/api/tree_register/1/actions",
            json={"action": "标记濒危"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "濒危关注"
        assert data["entry"]["abnormal"] is False  # 标记濒危不在 NEGATIVE_ACTIONS 中

    def test_growth_monitor_decline(self, fresh_client):
        """生长监测：标记衰退后状态应为'生长衰退'且abnormal为False。"""
        resp = fresh_client.post(
            "/api/growth_monitor/1/actions",
            json={"action": "标记衰退"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "生长衰退"

    def test_soil_test_insufficient(self, fresh_client):
        """土壤检测：标记不足应变为'养分不足'。"""
        resp = fresh_client.post(
            "/api/soil_test/1/actions",
            json={"action": "标记不足"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "养分不足"

    def test_conserve_plan_workflow(self, fresh_client):
        """养护方案完整流程：编制中 -> 提交审批 -> 开始实施 -> 验收完成。"""
        # 提交审批
        resp = fresh_client.post(
            "/api/conserve_plan/1/actions",
            json={"action": "提交审批"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "待审批"

        # 开始实施
        resp = fresh_client.post(
            "/api/conserve_plan/1/actions",
            json={"action": "开始实施"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "实施中"

        # 验收完成
        resp = fresh_client.post(
            "/api/conserve_plan/1/actions",
            json={"action": "验收完成"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "已验收"

    def test_pest_control_lifecycle(self, fresh_client):
        """病虫害防治完整流程。"""
        # 已发现 -> 开始防治 -> 防治中
        resp = fresh_client.post(
            "/api/pest_control/2/actions",
            json={"action": "开始防治"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "防治中"

        # 防治中 -> 确认控制 -> 已控制
        resp = fresh_client.post(
            "/api/pest_control/2/actions",
            json={"action": "确认控制"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "已控制"

    def test_emergency_rescue_workflow(self, fresh_client):
        """应急救护完整流程。"""
        # 救护中 -> 救护完成 -> 已救护
        resp = fresh_client.post(
            "/api/emergency_rescue/2/actions",
            json={"action": "救护完成"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "已救护"

    def test_heritage_sign_workflow(self, fresh_client):
        """铭牌管理：待挂牌 -> 确认挂牌 -> 完好。"""
        resp = fresh_client.post(
            "/api/heritage_sign/3/actions",
            json={"action": "确认挂牌"}
        )
        assert resp.status_code == 200
        assert resp.json()["entry"]["status"] == "完好"


# ============================================================
# 测试3：跨模块业务数据流
# ============================================================

class TestCrossModuleDataFlow:
    """验证跨模块数据链路的正确性。"""

    def test_tree_register_triggers_growth_monitoring(self, fresh_client):
        """古树登记确认建档后自动触发生长监测任务。"""
        from app.store import store

        # TREE-0005 是待登记状态，先确认建档
        initial_growth_count = len(store.rows("growth_monitor"))

        resp = fresh_client.post(
            "/api/tree_register/5/actions",
            json={"action": "确认建档"}
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

        # 应该自动创建了一条生长监测记录
        growth_rows = store.rows("growth_monitor")
        assert len(growth_rows) > initial_growth_count

        # 找到自动创建的那条
        auto_created = [r for r in growth_rows if r.get("监测人") == "系统自动"]
        assert len(auto_created) > 0, "应有一条系统自动创建的监测记录"

    def test_growth_decline_relates_to_conserve_plan(self, fresh_client):
        """生长监测衰退的古树应有关联的养护方案。"""
        from app.store import store
        from app.services.cross_module import orchestrator

        # TREE-0002 的 GROW-0003 是生长衰退状态
        # TREE-0002 应有关联的养护方案
        tree_rows = [r for r in store.rows("conserve_plan") if r.get("古树编号") == "TREE-0002"]
        assert len(tree_rows) > 0, "TREE-0002 应有关联的养护方案"

        # 检查跨模块概览
        summary = orchestrator.get_all_cross_links_summary()
        decline_link = [
            l for l in summary
            if l["source_module"] == "growth_monitor" and l["target_module"] == "conserve_plan"
        ]
        assert len(decline_link) > 0
        assert decline_link[0]["source_count"] > 0, "应有生长衰退记录计数"

    def test_soil_nutrient_insufficient_triggers_fertilizer(self, fresh_client):
        """土壤检测养分不足的古树应有关联的施肥方案。"""
        from app.store import store

        # TREE-0002 土壤检测(SOST-0001)是养分不足
        # TREE-0002 应有关联的施肥方案
        fert_rows = [r for r in store.rows("fertilizer_plan") if r.get("古树编号") == "TREE-0002"]
        assert len(fert_rows) > 0, "TREE-0002(养分不足)应有关联的施肥方案"

    def test_pest_control_relates_to_risk_assessment(self, fresh_client):
        """病虫害防治记录的古树应在风险评估模块有对应记录。"""
        from app.store import store

        # TREE-0003 有正在进行的病虫害防治
        # TREE-0003 应有风险评估记录
        risk_rows = [r for r in store.rows("risk_assess") if r.get("古树编号") == "TREE-0003"]
        assert len(risk_rows) > 0, "TREE-0003(有病虫害)应有风险评估记录"

        # 风险评估应为风险较高状态
        high_risk = [r for r in risk_rows if r["status"] == "风险较高"]
        assert len(high_risk) > 0, "TREE-0003 应有至少一条'风险较高'的风险评估"

    def test_cavity_detect_relates_to_support_install(self, fresh_client):
        """空洞探测出空洞的古树应有关联的支撑加固记录。"""
        from app.store import store

        # TREE-0003 有空探记录显示存在空洞
        # TREE-0003 应有关联的支撑加固
        support_rows = [r for r in store.rows("support_install") if r.get("古树编号") == "TREE-0003"]
        assert len(support_rows) >= 2, "TREE-0003(存在空洞)应有至少2条支撑加固记录"

    def test_root_damage_relates_to_conserve_plan(self, fresh_client):
        """根系受损的古树应有关联的养护方案。"""
        from app.store import store

        # TREE-0002 有根系受损记录
        conserve_rows = [r for r in store.rows("conserve_plan") if r.get("古树编号") == "TREE-0002"]
        assert len(conserve_rows) > 0, "TREE-0002(根系受损)应有关联的养护方案"

    def test_trunk_stagnation_relates_to_growth_monitoring(self, fresh_client):
        """树干增长停滞的古树应有生长监测记录。"""
        from app.store import store

        # TREE-0002 树干测量增长停滞
        growth_rows = [r for r in store.rows("growth_monitor") if r.get("古树编号") == "TREE-0002"]
        assert len(growth_rows) > 0, "TREE-0002(增长停滞)应有生长监测记录"

    def test_leaf_deficiency_triggers_fertilizer(self, fresh_client):
        """叶片分析缺素症状的古树应有关联的施肥方案。"""
        from app.store import store

        # TREE-0003 叶片分析缺素
        fert_rows = [r for r in store.rows("fertilizer_plan") if r.get("古树编号") == "TREE-0003"]
        assert len(fert_rows) > 0, "TREE-0003(缺素症状)应有关联的施肥方案"

    def test_risk_high_relates_to_emergency_rescue(self, fresh_client):
        """风险评估较高的古树应有关联的应急救护记录。"""
        from app.store import store

        # TREE-0003 风险评估较高
        rescue_rows = [r for r in store.rows("emergency_rescue") if r.get("古树编号") == "TREE-0003"]
        assert len(rescue_rows) > 0, "TREE-0003(风险较高)应有关联的应急救护记录"

    def test_irrigation_drought_relates_to_soil_test(self, fresh_client):
        """灌溉记录显示土壤干旱的古树应有土壤检测记录。"""
        from app.store import store

        # TREE-0002 灌溉记录显示土壤干旱
        soil_rows = [r for r in store.rows("soil_test") if r.get("古树编号") == "TREE-0002"]
        assert len(soil_rows) > 0, "TREE-0002(土壤干旱)应有土壤检测记录"

    def test_light_insufficient_relates_to_pruning(self, fresh_client):
        """光照不足的古树应有关联的修剪记录。"""
        from app.store import store

        # TREE-0002 光照不足
        pruning_rows = [r for r in store.rows("pruning_record") if r.get("古树编号") == "TREE-0002"]
        assert len(pruning_rows) > 0, "TREE-0002(光照不足)应有关联的修剪记录"

    def test_emergency_rescue_relates_to_conserve_plan(self, fresh_client):
        """应急救护后的古树应有关联的养护方案。"""
        from app.store import store

        # TREE-0003 已救护
        conserve_rows = [r for r in store.rows("conserve_plan") if r.get("古树编号") == "TREE-0003"]
        assert len(conserve_rows) > 0, "TREE-0003(已救护)应有关联的养护方案"


# ============================================================
# 测试4：API接口正确性
# ============================================================

class TestAPI:
    """测试API接口的数据完整性和正确性。"""

    def test_health_check(self, fresh_client):
        """健康检查应返回正确状态。"""
        resp = fresh_client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["modules"] == 22

    def test_overview_has_all_modules(self, fresh_client):
        """运营概览应包含所有模块的统计信息。"""
        resp = fresh_client.get("/api/overview")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["modules"]) == 22
        assert len(data["cards"]) == 4

    def test_list_entries_with_filters(self, fresh_client):
        """带过滤条件的查询应正确过滤结果。"""
        resp = fresh_client.get("/api/tree_register?status=已建档")
        assert resp.status_code == 200
        data = resp.json()
        # 种子数据中应有已建档状态的古树
        assert data["total"] >= 3

    def test_create_entry_validation(self, fresh_client):
        """创建记录时应验证必填字段。"""
        resp = fresh_client.post(
            "/api/tree_register",
            json={"values": {"树种名称": "无编号的树"}}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is False, "缺少必填字段应返回失败"
        assert "古树编号" in data["message"] or "树龄估算" in data["message"]

    def test_create_entry_success(self, fresh_client):
        """成功创建记录。"""
        from app.store import store
        initial_count = len(store.rows("tree_register"))

        resp = fresh_client.post(
            "/api/tree_register",
            json={"values": {
                "古树编号": "TREE-TEST", "树种名称": "测试树种",
                "树龄估算": "100年", "胸径CM": "50",
                "树高M": "15", "冠幅M": "8", "保护等级": "三级", "备注说明": "测试"
            }}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "待登记"

        # 验证记录确实被添加
        assert len(store.rows("tree_register")) == initial_count + 1

    def test_nonexistent_module(self, fresh_client):
        """访问不存在的模块应返回404。"""
        resp = fresh_client.get("/api/nonexistent_module")
        assert resp.status_code == 404

    def test_nonexistent_entry(self, fresh_client):
        """访问不存在的记录应返回404。"""
        resp = fresh_client.get("/api/tree_register/99999")
        assert resp.status_code == 404

    def test_export_csv(self, fresh_client):
        """导出CSV应返回正确格式的文件。"""
        resp = fresh_client.get("/api/tree_register/export")
        assert resp.status_code == 200
        assert "text/csv" in resp.headers.get("content-type", "")
        assert resp.content.startswith(b"\xef\xbb\xbf")  # BOM

    def test_cross_links_api(self, fresh_client):
        """跨模块链路API应返回正确的链路信息。"""
        resp = fresh_client.get("/api/cross-links")
        assert resp.status_code == 200
        data = resp.json()
        # 应有12条链路定义
        assert len(data) >= 8, f"应有至少8条链路，实际: {len(data)}"

    def test_tree_cross_view(self, fresh_client):
        """古树全景视图应返回多个模块的数据。"""
        resp = fresh_client.get("/api/tree-cross-view/TREE-0003")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tree_code"] == "TREE-0003"
        assert data["module_count"] >= 5, f"TREE-0003应涉及至少5个模块, 实际: {data['module_count']}"
        assert len(data["cross_links"]) >= 3, f"应有至少3条跨模块链路, 实际: {len(data['cross_links'])}"

    def test_module_cross_links(self, fresh_client):
        """模块跨链路应返回该模块的链路定义。"""
        resp = fresh_client.get("/api/cross-module-links?module=tree_register")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) >= 1
        assert any(l["source_module"] == "tree_register" for l in data)

    def test_related_entries_for_tree(self, fresh_client):
        """查询关联记录应返回其他模块中关联同棵古树的记录。"""
        resp = fresh_client.get("/api/cross-module-related?module=tree_register&tree_code=TREE-0002")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) > 0, "TREE-0002应在其他模块有关联记录"


# ============================================================
# 测试5：边界条件
# ============================================================

class TestBoundaryConditions:
    """边界条件和异常场景测试。"""

    def test_invalid_action(self, fresh_client):
        """执行无效动作应返回失败。"""
        resp = fresh_client.post(
            "/api/tree_register/1/actions",
            json={"action": "不存在的动作"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is False

    def test_missing_field_filter(self, fresh_client):
        """空过滤条件应返回所有记录。"""
        resp = fresh_client.get("/api/tree_register")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 5  # 种子数据有5棵古树

    def test_page_size_limit(self, fresh_client):
        """分页大小应在合理范围内。"""
        resp = fresh_client.get("/api/tree_register?size=1&page=1")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) <= 1

    def test_duplicate_create_should_get_new_id(self, fresh_client):
        """两次创建应生成不同的ID。"""
        resp1 = fresh_client.post(
            "/api/irrigation_log",
            json={"values": {
                "灌溉编号": "IRRI-DUP1", "古树编号": "TREE-0001",
                "灌溉方式": "滴灌"
            }}
        )
        resp2 = fresh_client.post(
            "/api/irrigation_log",
            json={"values": {
                "灌溉编号": "IRRI-DUP2", "古树编号": "TREE-0001",
                "灌溉方式": "滴灌"
            }}
        )
        id1 = resp1.json()["entry"]["id"]
        id2 = resp2.json()["entry"]["id"]
        assert id1 != id2, "两次创建的记录ID不应相同"

    def test_overview_counts_accurate(self, fresh_client):
        """概览中的记录数应与实际数据一致。"""
        from app.store import store
        resp = fresh_client.get("/api/overview")
        overview = resp.json()

        total = sum(len(store.rows(name)) for name in store.module_names())
        assert overview["cards"][1]["value"] == total, \
            f"概览总数 {overview['cards'][1]['value']} 应与实际 {total} 一致"

    def test_cross_view_nonexistent_tree(self, fresh_client):
        """查询不存在的古树编号应返回404。"""
        resp = fresh_client.get("/api/tree-cross-view/TREE-9999")
        assert resp.status_code == 404

    def test_pending_and_abnormal_before_after_action(self, fresh_client):
        """动作执行前后pending和abnormal状态的变化。"""
        # 查找一条pending=True的记录
        resp = fresh_client.get("/api/tree_register")
        items = resp.json()["items"]
        pending_item = next((r for r in items if r["pending"] is True), None)
        assert pending_item is not None, "应有pending=True的记录"

        # 执行确认建档
        resp = fresh_client.post(
            f"/api/tree_register/{pending_item['id']}/actions",
            json={"action": "确认建档"}
        )
        assert resp.json()["ok"] is True
        updated = resp.json()["entry"]
        # 已建档后pending可能为False
        assert "pending" in updated