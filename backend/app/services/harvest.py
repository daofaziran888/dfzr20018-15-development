"""采收记录领域服务。

既有规则：校验关联地块存在且为已确认状态、校验种源存在。
新增巡田验收汇单联动：
* 采收记录登记时可（纳入巡田管理的地块则必须）关联「巡田验收汇单」；
* 汇单中该地块必须属于本轮且已通过成熟核对、持有有效回执，否则拒绝登记；
* 登记成功后把采收批次回写到汇单 item / 开工单，形成可追溯闭环。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.patrol import PatrolRuleError, patrol_domain
from app.store import store


class HarvestService(BaseModuleService):
    MODULE = "harvest"
    ENTITY = "采收批次"
    OPERATION_TERM = "登记采收"
    LIST_FIELDS = ["采收日期", "采收部位", "鲜重公斤", "采收方法", "登记编号", "负责人",
                   "生效版本", "关联巡田验收汇单", "备注说明"]
    REQUIRED_FIELDS = ["采收日期", "采收部位", "鲜重公斤"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记采收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        # 校验关联地块：主地块台账或巡田地块档案至少能解析到一个
        plot_id = values.get("关联地块")
        patrol_plot = patrol_domain.resolve_plot(plot_id) if plot_id else None
        if plot_id:
            plot = store.find_by_field("plot", "登记编号", plot_id)
            if plot is None and patrol_plot is None:
                errors.append(f"地块编号 {plot_id} 不存在")
            elif plot is not None and plot.get("status") != "已确认":
                errors.append(f"地块 {plot_id} 状态为 {plot.get('status')}，需先确认地块")
        # 巡田验收汇单闸门：本轮已通过成熟核对的地块才能办理采收
        errors.extend(patrol_domain.validate_harvest_registration(values))
        return errors

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None and values.get("关联巡田验收汇单"):
            # 采收事务已提交，再把采收批次回写汇单（独立事务；失败不影响采收记录本身）
            try:
                patrol_domain.bind_harvest(
                    values.get("关联巡田验收汇单"),
                    values.get("关联地块"),
                    str(entry.get("登记编号") or entry.get("id")),
                    operator=str(values.get("负责人") or "采收人员"))
                entry["巡田汇单已回写"] = True
            except PatrolRuleError as exc:
                entry["巡田汇单回写警告"] = exc.message
        return entry, missing

    def _validate_action(self, entry: dict[str, Any], action: str,
                          remark: str | None = None) -> str | None:
        if action in ("登记采收", "提交确认"):
            plot_id = entry.get("关联地块")
            if plot_id:
                plot = store.find_by_field("plot", "登记编号", plot_id)
                if plot and plot.get("status") != "已确认":
                    return f"地块 {plot_id} 状态为 {plot.get('status')}，无法{action}"
            # 已关联汇单的采收记录，确认动作前再次校验回执仍然有效
            sheet_ref = entry.get("关联巡田验收汇单")
            if sheet_ref:
                errors = patrol_domain.validate_harvest_registration({
                    "关联巡田验收汇单": sheet_ref, "关联地块": plot_id})
                if errors:
                    return errors[0]
            else:
                # 纳入巡田管理的地块，确认采收时也必须带汇单关联
                patrol_plot = patrol_domain.resolve_plot(plot_id) if plot_id else None
                if patrol_plot is not None and patrol_plot.get("_来自主地块台账") is None:
                    return (f"地块 {patrol_plot.get('地块名称') or plot_id} 已纳入巡田验收管理，"
                            "采收记录需关联本轮巡田验收汇单且地块已取得核对回执后才能登记采收")
        return None
