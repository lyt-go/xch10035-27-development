"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.tree_register import TreeRegisterService
from app.services.growth_monitor import GrowthMonitorService
from app.services.soil_test import SoilTestService
from app.services.conserve_plan import ConservePlanService
from app.services.pest_control import PestControlService
from app.services.cavity_detect import CavityDetectService
from app.services.pruning_record import PruningRecordService
from app.services.support_install import SupportInstallService
from app.services.root_protect import RootProtectService
from app.services.trunk_measure import TrunkMeasureService
from app.services.leaf_analysis import LeafAnalysisService
from app.services.deficiency_recheck import DeficiencyRecheckService
from app.services.fertilizer_pickup import FertilizerPickupService
from app.services.irrigation_log import IrrigationLogService
from app.services.heritage_sign import HeritageSignService
from app.services.light_condition import LightConditionService
from app.services.risk_assess import RiskAssessService
from app.services.fertilizer_plan import FertilizerPlanService
from app.services.surround_env import SurroundEnvService
from app.services.propagation import PropagationService
from app.services.emergency_rescue import EmergencyRescueService
from app.services.archive_report import ArchiveReportService

SERVICES: dict[str, BaseModuleService] = {
    "tree_register": TreeRegisterService(),
    "growth_monitor": GrowthMonitorService(),
    "soil_test": SoilTestService(),
    "conserve_plan": ConservePlanService(),
    "pest_control": PestControlService(),
    "cavity_detect": CavityDetectService(),
    "pruning_record": PruningRecordService(),
    "support_install": SupportInstallService(),
    "root_protect": RootProtectService(),
    "trunk_measure": TrunkMeasureService(),
    "leaf_analysis": LeafAnalysisService(),
    "deficiency_recheck": DeficiencyRecheckService(),
    "fertilizer_pickup": FertilizerPickupService(),
    "irrigation_log": IrrigationLogService(),
    "heritage_sign": HeritageSignService(),
    "light_condition": LightConditionService(),
    "risk_assess": RiskAssessService(),
    "fertilizer_plan": FertilizerPlanService(),
    "surround_env": SurroundEnvService(),
    "propagation": PropagationService(),
    "emergency_rescue": EmergencyRescueService(),
    "archive_report": ArchiveReportService(),
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
