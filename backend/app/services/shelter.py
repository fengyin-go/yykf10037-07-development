"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.family_checkin import family_checkin


class ShelterService(BaseModuleService):
    MODULE = "shelter"
    ENTITY = "场所"
    OPERATION_TERM = "确认准备"
    LIST_FIELDS = ["场所名称", "场所类型", "容纳人数", "所在区域", "设施情况", "管理单位", "场所状态", "备注说明"]
    REQUIRED_FIELDS = ["场所名称", "场所类型", "容纳人数"]
    STATUS_ORDER = ["草稿", "待准备", "已启用", "已关闭"]
    ACTION_RULES = {"确认准备": "已启用", "扩容调整": "待准备", "关闭撤离": "已关闭"}
    NEGATIVE_ACTIONS = []

    def board(self) -> dict:
        """家庭入住看板：候选场所、可办理名额、候选单、候补家庭与临时接待。"""
        return family_checkin.get_board()

    def run_action(self, entry_id: int, action: str):
        """关闭场所后不再向新到家庭发放床位；已有入住保持原状。"""
        entry, message = super().run_action(entry_id, action)
        if entry is not None and action == "关闭撤离":
            message = f"{entry.get('场所名称')}已关闭，不再向新到家庭发放床位"
        return entry, message
