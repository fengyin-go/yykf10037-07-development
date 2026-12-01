"""业务路由汇总：通用资源路由 + 跨模块协同路由 + 家庭入住路由。"""
from __future__ import annotations

from app.routers import cross_module, family_checkin, resource

ROUTERS = [family_checkin, resource, cross_module]