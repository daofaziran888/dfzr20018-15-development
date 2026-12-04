"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.seed_source import SeedSourceService
from app.services.plot import PlotService
from app.services.cultivation import CultivationService
from app.services.pesticide import PesticideService
from app.services.fertilizer import FertilizerService
from app.services.irrigation import IrrigationService
from app.services.growth import GrowthService
from app.services.harvest import HarvestService
from app.services.processing import ProcessingService
from app.services.quality_test import QualityTestService
from app.services.warehouse import WarehouseService
from app.services.trace_code import TraceCodeService
from app.services.certification import CertificationService
from app.services.purchase import PurchaseService
from app.services.shipment import ShipmentService
from app.services.return_order import ReturnOrderService
from app.services.price_trend import PriceTrendService
from app.services.annual_output import AnnualOutputService
from app.services.patrol import PatrolAcceptanceService

# 巡田验收汇单的主模块键为 patrol_acceptance；patrol_sheet 作为同义键注册，
# 方便按「汇单」命名习惯走通用资源路由 /api/patrol_sheet。
patrol_acceptance_service = PatrolAcceptanceService()

SERVICES: dict[str, BaseModuleService] = {
    "seed_source": SeedSourceService(),
    "plot": PlotService(),
    "cultivation": CultivationService(),
    "pesticide": PesticideService(),
    "fertilizer": FertilizerService(),
    "irrigation": IrrigationService(),
    "growth": GrowthService(),
    "harvest": HarvestService(),
    "processing": ProcessingService(),
    "quality_test": QualityTestService(),
    "warehouse": WarehouseService(),
    "trace_code": TraceCodeService(),
    "certification": CertificationService(),
    "purchase": PurchaseService(),
    "shipment": ShipmentService(),
    "return_order": ReturnOrderService(),
    "price_trend": PriceTrendService(),
    "annual_output": AnnualOutputService(),
    "patrol_acceptance": patrol_acceptance_service,
    "patrol_sheet": patrol_acceptance_service,
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
