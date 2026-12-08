"""L5 缺素待复查单场景测试。

覆盖任务要求的完整业务链路：
- 叶片分析登记氮低，钾结果迟到时保持待补，零值与未回不混同；
- 新增缺素待复查单保留待补指标与实际复核范围，是施肥人员续办入口；
- L5 原留料 6kg 纯氮、实发 2kg 已用、余 4kg 在库，另一组凭合格依据申请同批余量；
- 钾低正式录入（幂等、断线可续），已发纯氮按真实成分锁定，不得改记氮钾混合肥；
- 刷新领料列表核对 4kg 实际可领人 = L5 原申请；
- 叶片分析可回查已用 2kg 的原依据与剩余株数接续；
- 续领只能追加新发放明细，已领记录不得重开成第二次；超额/重复编号/违规改成分均被拒绝。
"""
from __future__ import annotations

import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_client():
    """每个测试使用独立临时数据库并重新导入 app，保证种子场景隔离。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path

    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]

    from app.main import app
    client = TestClient(app)
    yield client

    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


RECHECK_ID = 1  # QFC-L5-001
LEAF_ID = 4     # LEAF-L5
PICK_L5 = 1     # PICK-L5-01
PICK_G2 = 2     # PICK-G2-01


class TestL5SeedScenario:
    """种子数据应完整呈现任务开始时的场景事实。"""

    def test_new_modules_registered(self, fresh_client):
        resp = fresh_client.get("/api/health")
        assert resp.json()["modules"] == 22
        resp = fresh_client.get("/api/deficiency_recheck")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        order = data["items"][0]
        assert order["复查单号"] == "QFC-L5-001"
        assert order["叶样编号"] == "L5"
        assert order["status"] == "待补检验"
        assert order["备料纯氮KG"] == 6
        assert order["已发纯氮KG"] == 2
        assert order["库房余量KG"] == 4
        assert order["剩余株数"] == 4
        assert "钾" in order["复查范围"] and "待补" in order["复查范围"]

    def test_pending_indicator_is_none_not_zero(self, fresh_client):
        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        ledger = {item["指标"]: item for item in order["指标台账"]}
        n = ledger["叶片含氮"]
        k = ledger["叶片含钾"]
        p = ledger["叶片含磷"]
        assert n["状态"] == "已回执" and n["结果值"] == 1.06 and n["判定"] == "氮低"
        assert p["状态"] == "已回执"
        # 钾未回：结果值必须是 None，状态待补——不能写成 0
        assert k["状态"] == "待补"
        assert k["结果值"] is None
        assert order["待补指标列表"] == ["叶片含钾"]

        leaf = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert leaf["分析编号"] == "LEAF-L5"
        assert leaf["叶片含氮"] == "1.06%"
        assert leaf["叶片含钾"] is None
        assert leaf["钾回执状态"] == "未回待补"
        assert leaf["剩余株数"] == 4 and leaf["已施株数"] == 2

    def test_pickup_ledger_6_2_4_and_competing_application(self, fresh_client):
        data = fresh_client.get("/api/fertilizer_pickup?size=50").json()
        by_code = {row["领料编号"]: row for row in data["items"]}
        l5 = by_code["PICK-L5-01"]
        assert l5["申请量KG"] == 6 and l5["预留量KG"] == 6
        assert l5["已发量KG"] == 2 and l5["余量KG"] == 4
        assert l5["肥料成分"] == "纯氮"
        assert len(l5["发放明细"]) == 1
        issue = l5["发放明细"][0]
        assert issue["发放编号"] == "ISS-L5-01"
        assert issue["数量KG"] == 2 and issue["成分"] == "纯氮"
        assert issue["已使用"] is True and issue["使用量KG"] == 2

        g2 = by_code["PICK-G2-01"]
        assert g2["申请量KG"] == 4
        # 另一组尚未发放：已发量是真实的 0，不是缺失
        assert g2["已发量KG"] == 0
        assert g2["发放明细"] == []
        assert "LEAF-0001" in g2["合格依据"] and "氮低" in g2["合格依据"]
        assert g2["批次编号"] == "BATCH-N-PURE-06" == l5["批次编号"]

    def test_filter_recheck_by_sample_code(self, fresh_client):
        resp = fresh_client.get("/api/deficiency_recheck", params={"叶样编号": "L5"})
        assert resp.json()["total"] == 1
        resp = fresh_client.get("/api/deficiency_recheck", params={"叶样编号": "G2"})
        assert resp.json()["total"] == 0

    def test_cross_links_include_recheck_chain(self, fresh_client):
        links = fresh_client.get("/api/cross-links").json()
        pairs = {(l["source_module"], l["target_module"]) for l in links}
        assert ("leaf_analysis", "deficiency_recheck") in pairs
        assert ("deficiency_recheck", "fertilizer_pickup") in pairs


class TestZeroVsMissing:
    """零值与未回不能混同。"""

    def test_empty_receipt_rejected_and_stays_pending(self, fresh_client):
        resp = fresh_client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/supplement",
            json={"indicator": "叶片含钾", "value": "", "conclusion": "钾低"},
        )
        data = resp.json()
        assert data["ok"] is False
        assert "待补" in data["message"] or "未回" in data["message"]
        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        k = next(i for i in order["指标台账"] if i["指标"] == "叶片含钾")
        assert k["状态"] == "待补" and k["结果值"] is None
        leaf = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert leaf["叶片含钾"] is None

    def test_measured_zero_is_a_real_receipt(self, fresh_client):
        resp = fresh_client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/supplement",
            json={"indicator": "叶片含钾", "value": 0, "conclusion": "钾极低"},
        )
        assert resp.json()["ok"] is True
        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        k = next(i for i in order["指标台账"] if i["指标"] == "叶片含钾")
        assert k["状态"] == "已回执"
        assert k["结果值"] == 0  # 实测零值被保留，而不是被当成未回
        leaf = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert leaf["叶片含钾"] == "0%"


class TestL5NarrativeWorkflow:
    """按任务叙述执行：钾正式录入 → 核对原领用 → 刷新领料列表核对可领人 → 回叶片分析追溯。"""

    def _enter_potassium(self, client: TestClient, value="0.43%", conclusion="钾低"):
        return client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/supplement",
            json={"indicator": "叶片含钾", "value": value, "conclusion": conclusion,
                  "operator": "褚分析", "date": "2026-12-08"},
        )

    def test_potassium_low_formally_entered_and_synced_to_leaf(self, fresh_client):
        resp = self._enter_potassium(fresh_client)
        data = resp.json()
        assert data["ok"] is True, data["message"]
        assert data["entry"]["status"] == "检验补回"

        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        k = next(i for i in order["指标台账"] if i["指标"] == "叶片含钾")
        assert k["状态"] == "已回执" and k["结果值"] == 0.43 and k["判定"] == "钾低"
        assert order["待补指标列表"] == []
        assert "无" in order["待补指标"]
        assert "钾低" in order["当前续办点"]

        leaf = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert leaf["叶片含钾"] == "0.43%"
        assert leaf["钾判定"] == "钾低"
        assert leaf["钾回执状态"] == "已回执"
        assert len(leaf["回执记录"]) == 1
        assert leaf["回执记录"][0]["结果"] == "0.43%"

    def test_supplement_retry_after_disconnect_is_idempotent(self, fresh_client):
        self._enter_potassium(fresh_client)
        leaf_before = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        logs_before = len(fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()["续办日志"])

        # 断线后客户端重发同一回执
        resp = self._enter_potassium(fresh_client)
        data = resp.json()
        assert data["ok"] is True
        assert "已正式录入" in data["message"] and "未重复" in data["message"]

        leaf_after = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert len(leaf_after["回执记录"]) == len(leaf_before["回执记录"]) == 1
        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        assert len(order["续办日志"]) == logs_before  # 幂等重试不追加日志/单据

    def test_check_original_pickup_keeps_issued_record_locked(self, fresh_client):
        self._enter_potassium(fresh_client)
        resp = fresh_client.post(f"/api/deficiency_recheck/{RECHECK_ID}/check-pickup")
        data = resp.json()
        assert data["ok"] is True, data["message"]
        message = data["message"]
        assert "2kg" in message and "纯氮" in message
        assert "第二次" in message  # 明确未重开

        order = fresh_client.get(f"/api/deficiency_recheck/{RECHECK_ID}").json()
        check = order["原领用核对"]
        assert check["发放笔数"] == 1
        assert check["已发KG"] == 2
        assert check["已用KG"] == 2
        assert check["已领记录锁定"] is True
        assert check["是否重开第二次"] is False
        assert "纯氮" in check["成分核对"]

        pickup = fresh_client.get(f"/api/fertilizer_pickup/{PICK_L5}").json()
        assert len(pickup["发放明细"]) == 1
        assert pickup["已发量KG"] == 2

    def test_allocation_identifies_l5_original_application_as_eligible_receiver(self, fresh_client):
        self._enter_potassium(fresh_client)
        fresh_client.post(f"/api/deficiency_recheck/{RECHECK_ID}/check-pickup")

        resp = fresh_client.get("/api/fertilizer_pickup/allocation", params={"sample": "L5"})
        assert resp.status_code == 200
        report = resp.json()
        assert report["批次编号"] == "BATCH-N-PURE-06"
        assert report["备料总量KG"] == 6
        assert report["已发总量KG"] == 2
        assert report["未发余量KG"] == 4

        eligible = report["eligible"]
        assert eligible["领料编号"] == "PICK-L5-01"
        assert eligible["is_primary"] is True
        assert eligible["可领KG"] == 4
        assert "秦施肥" in eligible["实际可领人"] and "L5养护组" in eligible["实际可领人"]

        g2 = next(line for line in report["lines"] if line["领料编号"] == "PICK-G2-01")
        assert g2["依据合格"] is True  # 另一组确有合格依据
        assert g2["可领KG"] == 0
        assert g2["实际可领人"] == "不可承接本预留批次"
        assert "转待调配" in g2["后续路由"]

        # 核对结论已写回领料列表，刷新列表即可见
        pickup_g2 = fresh_client.get(f"/api/fertilizer_pickup/{PICK_G2}").json()
        assert pickup_g2["status"] == "转待调配"
        assert "不可承接" in pickup_g2["实际可领人"]
        pickup_l5 = fresh_client.get(f"/api/fertilizer_pickup/{PICK_L5}").json()
        assert "PICK-L5-01" in pickup_l5["分配结论"] or "原申请" in pickup_l5["分配结论"]

    def test_leaf_trace_verifies_used_basis_and_remaining_plants(self, fresh_client):
        self._enter_potassium(fresh_client)
        fresh_client.post(f"/api/deficiency_recheck/{RECHECK_ID}/check-pickup")
        fresh_client.get("/api/fertilizer_pickup/allocation", params={"sample": "L5"})

        resp = fresh_client.get("/api/deficiency_recheck/scenario/L5")
        assert resp.status_code == 200
        trace = resp.json()
        assert trace["found"] is True
        assert trace["leaf_analysis"]["分析编号"] == "LEAF-L5"
        assert trace["leaf_analysis"]["叶片含钾"] == "0.43%"

        used = trace["used_trace"]
        assert used["确实用掉的量KG"] == 2
        assert used["发放明细"][0]["发放编号"] == "ISS-L5-01"
        assert "氮低" in used["原依据"] or "LEAF-L5" in used["原依据"]

        cont = trace["continuation"]
        assert cont["剩余株数"] == 4
        assert cont["库房余量KG"] == 4
        assert cont["承接领料单"] == "PICK-L5-01"
        assert "秦施肥" in cont["实际可领人"]

        invariants = trace["invariants"]
        assert invariants["未回与零值分离"] is True
        assert invariants["已发成分真实锁定"] is True
        assert invariants["无第二次重开"] is True

        # 施肥方案模块留有从复查单登记的实际发放与库房备料
        fert = fresh_client.get("/api/fertilizer_plan?size=50").json()
        codes = {row["施肥编号"]: row for row in fert["items"]}
        assert "FERT-L5-01" in codes
        assert "2kg" in codes["FERT-L5-01"]["施肥量"] and "4kg" in codes["FERT-L5-01"]["施肥量"]
        assert "纯氮" in codes["FERT-L5-01"]["肥料类型"]
        assert "FERT-L5-02" in codes  # 原配料与新化验冲突的记录

    def test_full_sequence_via_generic_actions_with_values(self, fresh_client):
        """标准动作接口携带 values 也能完成补回检验与核对原领用。"""
        resp = fresh_client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/actions",
            json={"action": "补回检验", "values": {"indicator": "叶片含钾", "value": 0.41,
                                                    "conclusion": "钾低", "operator": "褚分析"}},
        )
        data = resp.json()
        assert data["ok"] is True, data["message"]
        assert data["entry"]["status"] == "检验补回"
        leaf = fresh_client.get(f"/api/leaf_analysis/{LEAF_ID}").json()
        assert leaf["叶片含钾"] == "0.41%"

        resp = fresh_client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/actions",
            json={"action": "核对原领用"},
        )
        assert resp.json()["ok"] is True
        assert resp.json()["entry"]["status"] == "复核核对"


class TestCompositionAndReopenGuards:
    """成分锁定与防重开。"""

    def test_cannot_relabel_issued_pure_nitrogen_as_npk(self, fresh_client):
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/correct-composition",
            json={"issue_code": "ISS-L5-01", "composition": "氮钾混合肥"},
        )
        data = resp.json()
        assert data["ok"] is False
        assert "纯氮" in data["message"] and ("锁定" in data["message"] or "不能" in data["message"])

        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/actions",
            json={"action": "更正已发成分",
                  "values": {"发放编号": "ISS-L5-01", "composition": "氮钾混合肥"}},
        )
        assert resp.json()["ok"] is False

        pickup = fresh_client.get(f"/api/fertilizer_pickup/{PICK_L5}").json()
        line = pickup["发放明细"][0]
        assert line["成分"] == "纯氮"  # 历史成分未被改写
        assert line["数量KG"] == 2

        # 成分核对动作应确认一致
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/actions", json={"action": "核对成分"}
        )
        assert resp.json()["ok"] is True
        assert "一致" in resp.json()["message"]

    def test_cannot_reopen_original_issuance_as_second_time(self, fresh_client):
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/actions", json={"action": "重开原领用"}
        )
        data = resp.json()
        assert data["ok"] is False
        assert "不得重开" in data["message"] or "第二次" in data["message"]

        # 用已存在的发放编号重复登记同样被拒
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/issue",
            json={"quantity_kg": 2, "composition": "纯氮", "issue_code": "ISS-L5-01"},
        )
        assert resp.json()["ok"] is False
        pickup = fresh_client.get(f"/api/fertilizer_pickup/{PICK_L5}").json()
        assert len(pickup["发放明细"]) == 1

    def test_next_pickup_appends_new_issuance_and_trace_totals(self, fresh_client):
        fresh_client.post(
            f"/api/deficiency_recheck/{RECHECK_ID}/supplement",
            json={"indicator": "叶片含钾", "value": "0.43%", "conclusion": "钾低"},
        )
        fresh_client.get("/api/fertilizer_pickup/allocation", params={"sample": "L5"})

        # 更正化验进入下一次领用：L5 剩余 4 株沿原单续领库房余 4kg
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/issue",
            json={"quantity_kg": 4, "composition": "纯氮", "operator": "秦施肥",
                  "date": "2026-12-08", "usage": "L5剩余4株接续施用",
                  "plant_scope": "L5-03至L5-06"},
        )
        data = resp.json()
        assert data["ok"] is True, data["message"]
        entry = data["entry"]
        assert entry["已发量KG"] == 6
        assert entry["余量KG"] == 0
        assert entry["status"] == "已发清"
        assert len(entry["发放明细"]) == 2

        old, new = entry["发放明细"]
        assert old["发放编号"] == "ISS-L5-01" and old["数量KG"] == 2 and old["成分"] == "纯氮"
        assert new["发放编号"] != "ISS-L5-01" and new["数量KG"] == 4 and new["成分"] == "纯氮"

        trace = fresh_client.get("/api/deficiency_recheck/scenario/L5").json()
        assert trace["used_trace"]["确实用掉的量KG"] == 6
        assert trace["invariants"]["无第二次重开"] is True

        # 余量为 0 后再发超额被拒
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/issue",
            json={"quantity_kg": 1, "composition": "纯氮"},
        )
        assert resp.json()["ok"] is False
        assert "超额" in resp.json()["message"]

    def test_issue_requires_positive_quantity_and_matching_composition(self, fresh_client):
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/issue",
            json={"quantity_kg": 0, "composition": "纯氮"},
        )
        assert resp.json()["ok"] is False
        resp = fresh_client.post(
            f"/api/fertilizer_pickup/{PICK_L5}/issue",
            json={"quantity_kg": 1, "composition": "氮钾混合肥"},
        )
        assert resp.json()["ok"] is False
        assert "成分" in resp.json()["message"]


class TestCompetingApplication:
    """另一组新建合格申请仍不能挪用 L5 预留余量。"""

    def test_new_competing_application_is_recorded_but_allocation_stays_l5(self, fresh_client):
        resp = fresh_client.post("/api/fertilizer_pickup", json={"values": {
            "领料编号": "PICK-G2-02",
            "单据类型": "余料申请",
            "叶样编号": "G3",
            "古树编号": "TREE-0003",
            "关联分析编号": "LEAF-0002",
            "申请组": "G3养护组",
            "申请人": "孙植保",
            "肥料成分": "纯氮",
            "批次编号": "BATCH-N-PURE-06",
            "申请量KG": "4",
            "合格依据": "LEAF-0002叶片含氮0.9%，缺素症状，依据合格",
        }})
        assert resp.json()["ok"] is True
        new_id = resp.json()["entry"]["id"]
        assert resp.json()["entry"]["已发量KG"] == 0
        assert resp.json()["entry"]["余量KG"] == 4
        assert resp.json()["entry"]["发放明细"] == []

        report = fresh_client.get("/api/fertilizer_pickup/allocation",
                                  params={"sample": "L5"}).json()
        codes = {line["领料编号"]: line for line in report["lines"]}
        assert "PICK-G2-02" in codes
        assert codes["PICK-G2-02"]["可领KG"] == 0
        assert codes["PICK-L5-01"]["可领KG"] == 4
        assert report["eligible"]["领料编号"] == "PICK-L5-01"

    def test_create_pickup_requires_business_fields(self, fresh_client):
        resp = fresh_client.post("/api/fertilizer_pickup", json={"values": {
            "领料编号": "PICK-BAD",
        }})
        data = resp.json()
        assert data["ok"] is False
        assert "申请组" in data["message"] or "肥料成分" in data["message"]

    def test_scenario_trace_404_for_unknown_sample(self, fresh_client):
        resp = fresh_client.get("/api/deficiency_recheck/scenario/NOPE")
        assert resp.status_code == 404
