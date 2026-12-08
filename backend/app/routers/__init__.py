"""业务路由汇总：场景路由与跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import recheck, resource, cross_module

ROUTERS = [recheck, cross_module, resource]
