"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services import pipeline
from app.services.base import BaseModuleService


class ArtisanService(BaseModuleService):
    MODULE = "artisan"
    ENTITY = "传承人"
    OPERATION_TERM = "认定传承人"
    LIST_FIELDS = ["姓名", "技艺方向", "传承谱系", "评定等级", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["姓名", "技艺方向", "传承谱系"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "受理认定": "待确认",
        "认定传承人": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = []

    def before_action(
        self, entry: dict[str, Any], action: str, payload: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str] | None:
        """认定相关动作改成按受理号办理认定归类回执；门类引用在签发时校验。"""
        body = dict(payload or {})
        body["artisan_id"] = entry["id"]
        body.setdefault("entry_id", entry["id"])
        result = pipeline.dispatch_receipt_action(action, body)
        if result is None:
            return None
        if result.get("code") == "no_receipt":
            # 认定员从档案直接确认：没有归类受理依据时沿用原来的状态流转。
            return None
        if not result["ok"]:
            return None, result["message"]
        return result.get("entry") or entry, result["message"]

