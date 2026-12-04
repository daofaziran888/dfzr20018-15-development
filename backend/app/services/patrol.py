"""巡田验收汇单领域服务。

把「按观测日期 + 地块 + 巡田轮次批量确认成熟核对」落成一个聚合工作流：

* 汇单（patrol_sheet）按轮次组卷，每个地块一个 item，item 精确绑定本轮测量记录；
* 批量确认逐地块给出结果：成功即出具唯一验收回执（patrol_receipt），
  同批次/同逻辑键重试只返回原回执，绝不重复出单；
* 东地合格凭据用凭据锁（patrol_lock）保证两位核对人员无法同时完成核对；
* 同一地块同一天的两次测量按「实际轮次 + 测量序号」核对，其他轮次（含上周已确认）
  的记录一律拒绝顶替；
* 样片归属更正（patrol_correction）在途中时，争议样片对被主张地块是非阻塞附件，
  对登记地块是阻塞项；南地等无争议地块可单独确认；
* 开工/放行校验批准范围（patrol_approval），超范围地块一律拒绝；
* 核对通过时把当时测量值写入回执快照；之后的数据更正（patrol_data_correction）
  只改当前观测并留痕，快照永不被覆盖，可随时查出当时核对的实际值；
* 采收登记通过「关联巡田验收汇单」字段回链本汇单，服务端校验该地块本轮已回执。

所有巡田文档存放在 store 的 ``patrol_acceptance`` 模块列表中，以 ``kind`` 区分；
每个工作流动作在单个 ``store.edit("patrol_acceptance")`` 事务内完成，
SQLite ``BEGIN IMMEDIATE`` 保证并发核对时锁与回执的原子性。
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime
from typing import Any, Callable

from app.services.base import BaseModuleService
from app.store import store

PATROL_MODULE = "patrol_acceptance"

# 成熟核对标准：本轮测量必须同时达到（数值可解析时）。
# 上周旧记录 42cm/17 叶即使状态为已确认，也不满足本轮标准且轮次不同，不能顶替。
MATURE_RULES: list[dict[str, Any]] = [
    {"字段": "株高厘米", "最小值": 45.0, "标签": "株高≥45厘米"},
    {"字段": "叶片数", "最小值": 20.0, "标签": "叶片数≥20"},
]


class PatrolRuleError(Exception):
    """业务规则失败；code 为稳定机器码，message 为可读说明。"""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra


class PatrolNotFound(PatrolRuleError):
    def __init__(self, kind: str, ref: Any) -> None:
        super().__init__("NOT_FOUND", f"{kind} {ref} 不存在")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_compact() -> str:
    return datetime.now().strftime("%Y%m%d")


def _code(prefix: str, docs: list[dict[str, Any]], field: str = "登记编号",
          date_part: str | None = None) -> str:
    """生成 ``PREFIX-YYYYMMDD-NN`` 形式的业务编号，NN 在当日同前缀内递增。"""
    day = (date_part or datetime.now().strftime("%Y-%m-%d")).replace("-", "")
    head = f"{prefix}-{day}-"
    seq = 0
    for doc in docs:
        value = str(doc.get(field) or doc.get("回执编号") or doc.get("批准编号") or "")
        if value.startswith(head):
            try:
                seq = max(seq, int(value.rsplit("-", 1)[-1]))
            except ValueError:
                continue
    return f"{head}{seq + 1:02d}"


def _fingerprint(obs_snapshot: dict[str, dict[str, Any]]) -> str:
    raw = json_dumps(obs_snapshot)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def json_dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


class PatrolDomain:
    """巡田验收汇单领域操作；路由层与通用模块服务共用同一实例。"""

    MODULE = PATROL_MODULE

    # ── 基础存取 ──────────────────────────────────────────────────────────
    def _docs(self) -> list[dict[str, Any]]:
        return store.rows(self.MODULE)

    def _mutate(self, fn: Callable[[list[dict[str, Any]]], Any]) -> Any:
        """在单个 patrol_acceptance 写事务内执行 fn(docs)，返回 fn 的结果。"""
        with store.edit(self.MODULE):
            docs = store.rows(self.MODULE)
            return fn(docs)

    @staticmethod
    def _next_id(docs: list[dict[str, Any]]) -> int:
        return max((int(doc.get("id", 0) or 0) for doc in docs), default=0) + 1

    @staticmethod
    def _kind_docs(docs: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
        return [doc for doc in docs if doc.get("kind") == kind]

    def _find_doc(self, docs: list[dict[str, Any]], kind: str, ref: Any,
                  code_fields: tuple[str, ...] = ("登记编号",)) -> dict[str, Any] | None:
        if ref is None:
            return None
        text = str(ref).strip()
        if text.isdigit():
            for doc in self._kind_docs(docs, kind):
                if int(doc.get("id", -1)) == int(text):
                    return doc
        for doc in self._kind_docs(docs, kind):
            for field in code_fields:
                if str(doc.get(field, "")) == text:
                    return doc
        # 宽松匹配：编号后缀 / 名称
        for doc in self._kind_docs(docs, kind):
            for field in code_fields + ("地块名称", "样片名称", "汇单名称", "凭据名称", "批准名称"):
                value = str(doc.get(field, "") or "")
                if value and (value == text or value.endswith(text) or text.endswith(value)
                             and len(text) >= 2):
                    return doc
        return None

    # ── 概览与基础档案 ─────────────────────────────────────────────────────
    def overview(self) -> dict[str, Any]:
        docs = self._docs()
        sheets = self._kind_docs(docs, "patrol_sheet")
        items = [item for sheet in sheets for item in sheet.get("items", [])]
        receipts = self._kind_docs(docs, "patrol_receipt")
        corrections = self._kind_docs(docs, "patrol_correction")
        locks = [d for d in self._kind_docs(docs, "patrol_lock") if d.get("状态") == "held"]
        work_starts = self._kind_docs(docs, "patrol_work_start")
        return {
            "ok": True,
            "汇单总数": len(sheets),
            "汇单状态": {
                status: sum(1 for s in sheets if s.get("status") == status)
                for status in ["待核对", "部分通过", "核对通过", "已关闭"]
            },
            "地块明细总数": len(items),
            "已回执地块": sum(1 for i in items if i.get("回执编号")),
            "待核对地块": sum(1 for i in items if i.get("核对状态") in ("待核对", "争议待处理")),
            "争议更正中": sum(1 for c in corrections if c.get("状态") == "更正中"),
            "有效回执": len(receipts),
            "凭据占用中": len(locks),
            "开工申请": len(work_starts),
            "已开工": sum(1 for w in work_starts
                          if (w.get("状态") or w.get("status")) == "已开工"),
            "文档总数": len(docs),
        }

    def list_plots(self) -> list[dict[str, Any]]:
        return self._kind_docs(self._docs(), "patrol_plot")

    def resolve_plot(self, ref: Any) -> dict[str, Any] | None:
        """按编号/名称/别名解析巡田地块；也兼容平台 plot 模块的登记编号。"""
        if ref is None or str(ref).strip() == "":
            return None
        text = str(ref).strip()
        docs = self._docs()
        plot = self._find_doc(docs, "patrol_plot", text,
                              ("登记编号", "地块编号"))
        if plot:
            return plot
        for doc in self._kind_docs(docs, "patrol_plot"):
            aliases = doc.get("别名") or []
            if text in aliases or text == doc.get("地块名称") or text == f"{doc.get('方位')}地":
                return doc
        # 兼容主地块台账：若关联地块用的是 PLOT-001 之类，映射到同名/同负责人不做强行映射，
        # 但只要主台账存在即可被采收服务识别为合法地块。
        main_plot = store.find_by_field("plot", "登记编号", text)
        if main_plot:
            return {"登记编号": text, "地块编号": text, "地块名称": main_plot.get("地块编号", text),
                    "别名": [], "_来自主地块台账": True}
        return None

    def create_plot(self, values: dict[str, Any]) -> dict[str, Any]:
        code = str(values.get("地块编号") or values.get("登记编号") or "").strip()
        name = str(values.get("地块名称") or "").strip()
        if not code:
            raise PatrolRuleError("MISSING_FIELD", "缺少地块编号")
        if not name:
            raise PatrolRuleError("MISSING_FIELD", "缺少地块名称")

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            if self._find_doc(docs, "patrol_plot", code, ("登记编号", "地块编号")):
                raise PatrolRuleError("PLOT_EXISTS", f"巡田地块 {code} 已存在")
            doc = {
                "id": self._next_id(docs), "kind": "patrol_plot",
                "status": "已确认", "pending": False, "abnormal": False,
                "登记编号": code, "地块编号": code, "地块名称": name,
                "方位": values.get("方位", ""),
                "别名": values.get("别名") or [],
                "面积亩数": str(values.get("面积亩数", "")),
                "土壤类型": values.get("土壤类型", ""),
                "负责人": values.get("负责人", ""),
                "备注": values.get("备注说明", values.get("备注", "")),
            }
            docs.append(doc)
            self._append_event(docs, "地块登记", f"登记巡田地块 {name}（{code}）",
                               values.get("负责人", "系统"))
            return doc

        return self._mutate(work)

    def list_rounds(self) -> list[dict[str, Any]]:
        return self._kind_docs(self._docs(), "patrol_round")

    def get_round(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_round", ref, ("轮次编号", "登记编号"))

    def create_round(self, values: dict[str, Any]) -> dict[str, Any]:
        round_no = str(values.get("轮次编号") or "").strip()
        date = str(values.get("巡田日期") or values.get("观测日期") or _now()[:10]).strip()
        if not round_no:
            compact = date.replace("-", "")
            round_no = f"PTR-{compact}-R{int(values.get('轮次序号') or 1)}"

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            existing = self._find_doc(docs, "patrol_round", round_no, ("轮次编号", "登记编号"))
            if existing:
                return existing
            doc = {
                "id": self._next_id(docs), "kind": "patrol_round",
                "status": values.get("状态", "进行中"), "pending": True, "abnormal": False,
                "登记编号": round_no, "轮次编号": round_no,
                "巡田日期": date, "观测日期": values.get("观测日期", date),
                "轮次序号": int(values.get("轮次序号") or 1),
                "轮次名称": values.get("轮次名称", f"{date} 巡田轮次"),
                "是否当前轮次": bool(values.get("是否当前轮次", True)),
                "负责人": values.get("负责人", ""), "备注": values.get("备注", ""),
            }
            docs.append(doc)
            return doc

        return self._mutate(work)

    # ── 观测测量 ───────────────────────────────────────────────────────────
    def list_observations(self, *, plot: str | None = None, date: str | None = None,
                          round_no: str | None = None) -> list[dict[str, Any]]:
        rows = self._kind_docs(self._docs(), "patrol_observation")
        if plot:
            plot_doc = self.resolve_plot(plot)
            code = (plot_doc or {}).get("地块编号", plot)
            rows = [r for r in rows if r.get("地块编号") == code
                    or r.get("地块名称") == plot
                    or str(plot) in (r.get("地块编号", ""), r.get("地块名称", ""))]
        if date:
            rows = [r for r in rows if str(r.get("观测日期", "")) == str(date)]
        if round_no:
            rows = [r for r in rows if r.get("轮次编号") == round_no]
        return sorted(rows, key=lambda r: (str(r.get("观测日期")), int(r.get("测量序号") or 0), r.get("id", 0)))

    def get_observation(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_observation", ref,
                              ("观测编号", "登记编号"))

    def create_observation(self, values: dict[str, Any]) -> dict[str, Any]:
        round_no = str(values.get("轮次编号") or "").strip()
        plot_ref = str(values.get("地块编号") or values.get("关联地块") or "").strip()
        date = str(values.get("观测日期") or _now()[:10]).strip()
        if not round_no:
            round_no = f"PTR-{date.replace('-', '')}-R1"
        plot_doc = self.resolve_plot(plot_ref) if plot_ref else None
        plot_code = (plot_doc or {}).get("地块编号", plot_ref)
        plot_name = (plot_doc or {}).get("地块名称", values.get("地块名称", plot_ref))
        obs_no = str(values.get("观测编号") or values.get("登记编号") or "").strip()
        if not obs_no:
            seq = int(values.get("测量序号") or 1)
            obs_no = f"GROW-{plot_code.replace('PTL-PLOT-', '')}-{date.replace('-', '')}-R1-S{seq}"

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            if self._find_doc(docs, "patrol_observation", obs_no, ("观测编号", "登记编号")):
                raise PatrolRuleError("OBS_EXISTS", f"观测记录 {obs_no} 已存在")
            doc = {
                "id": self._next_id(docs), "kind": "patrol_observation",
                "status": values.get("status", "待确认"), "pending": True, "abnormal": False,
                "登记编号": obs_no, "观测编号": obs_no,
                "轮次编号": round_no, "观测日期": date,
                "地块编号": plot_code, "地块名称": plot_name,
                "测量序号": int(values.get("测量序号") or 1),
                "测量时段": values.get("测量时段", ""),
                "株高厘米": str(values.get("株高厘米", "")),
                "叶片数": str(values.get("叶片数", "")),
                "根部直径厘米": str(values.get("根部直径厘米", "")),
                "病虫害": values.get("病虫害", "无"),
                "负责人": values.get("负责人", ""),
                "数据版本": values.get("数据版本", "V1.0"),
                "核对状态": values.get("核对状态", "草稿"),
                "备注说明": values.get("备注说明", values.get("备注", "")),
            }
            docs.append(doc)
            return doc

        return self._mutate(work)

    # ── 样片与归属更正 ─────────────────────────────────────────────────────
    def list_samples(self) -> list[dict[str, Any]]:
        return self._kind_docs(self._docs(), "patrol_sample")

    def get_sample(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_sample", ref, ("样片编号", "登记编号"))

    def create_sample(self, values: dict[str, Any]) -> dict[str, Any]:
        sample_no = str(values.get("样片编号") or values.get("登记编号") or "").strip()
        if not sample_no:
            sample_no = _code("SMP", self._docs(), "样片编号")
        plot_ref = values.get("登记地块编号") or values.get("地块编号")
        plot_doc = self.resolve_plot(plot_ref) if plot_ref else None
        plot_code = (plot_doc or {}).get("地块编号", str(plot_ref or ""))
        plot_name = (plot_doc or {}).get("地块名称", str(values.get("登记地块名称") or plot_ref or ""))

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            if self._find_doc(docs, "patrol_sample", sample_no, ("样片编号", "登记编号")):
                raise PatrolRuleError("SAMPLE_EXISTS", f"样片 {sample_no} 已登记")
            doc = {
                "id": self._next_id(docs), "kind": "patrol_sample",
                "status": "已登记", "pending": False, "abnormal": False,
                "登记编号": sample_no, "样片编号": sample_no,
                "样片名称": values.get("样片名称", f"{plot_name}样片"),
                "样片类型": values.get("样片类型", "根部样片"),
                "登记地块编号": plot_code, "登记地块名称": plot_name,
                "原登记地块编号": plot_code, "当前归属地块编号": plot_code,
                "主张归属地块编号": None,
                "关联观测编号": values.get("关联观测编号", ""),
                "采集日期": values.get("采集日期", _now()[:10]),
                "采集位置": values.get("采集位置", ""),
                "登记人": values.get("登记人", values.get("负责人", "")),
                "归属状态": "无争议", "补核状态": "无需补核",
                "备注": values.get("备注", values.get("备注说明", "")),
            }
            docs.append(doc)
            self._append_event(docs, "样片登记", f"登记样片 {sample_no}，归属 {plot_name}",
                               doc["登记人"])
            return doc

        return self._mutate(work)

    def list_corrections(self, *, correction_type: str | None = None) -> list[dict[str, Any]]:
        rows = self._kind_docs(self._docs(), "patrol_correction")
        if correction_type:
            rows = [r for r in rows if r.get("更正类型") == correction_type]
        return sorted(rows, key=lambda d: d.get("id", 0))

    def get_correction(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_correction", ref, ("更正编号", "登记编号"))

    def create_attribution_correction(self, values: dict[str, Any]) -> dict[str, Any]:
        sample = self.get_sample(values.get("样片编号"))
        if sample is None:
            raise PatrolNotFound("样片", values.get("样片编号"))
        target_ref = values.get("主张归属地块编号") or values.get("主张地块")
        target = self.resolve_plot(target_ref) if target_ref else None
        if target is None:
            raise PatrolRuleError("PLOT_NOT_FOUND", f"主张归属地块 {target_ref} 不存在")
        filer_ref = values.get("更正方地块编号") or sample.get("登记地块编号")
        filer = self.resolve_plot(filer_ref) or self.resolve_plot(sample.get("登记地块编号"))
        original_code = sample.get("原登记地块编号") or sample.get("登记地块编号")
        original = self.resolve_plot(original_code) or {"地块编号": original_code,
                                                        "地块名称": sample.get("登记地块名称", original_code)}
        round_no = values.get("关联轮次编号") or ""
        obs = self.get_observation(sample.get("关联观测编号")) if sample.get("关联观测编号") else None
        if not round_no and obs:
            round_no = obs.get("轮次编号", "")
        corr_no = str(values.get("更正编号") or "").strip() or _code("ATTR-CORR", self._docs(), "更正编号")

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            if self._find_doc(docs, "patrol_correction", corr_no, ("更正编号", "登记编号")):
                raise PatrolRuleError("CORRECTION_EXISTS", f"更正单 {corr_no} 已存在")
            now = _now()
            corr = {
                "id": self._next_id(docs), "kind": "patrol_correction",
                "status": "更正中", "pending": True, "abnormal": True,
                "登记编号": corr_no, "更正编号": corr_no, "更正类型": "样片归属更正",
                "样片编号": sample["样片编号"], "样片名称": sample.get("样片名称", ""),
                "更正方地块编号": (filer or {}).get("地块编号", filer_ref),
                "更正方地块名称": (filer or {}).get("地块名称", ""),
                "提出人": values.get("提出人", values.get("更正人", "")),
                "原归属地块编号": original.get("地块编号"),
                "原归属地块名称": original.get("地块名称"),
                "主张归属地块编号": target.get("地块编号"),
                "主张归属地块名称": target.get("地块名称"),
                "更正说明": values.get("更正说明", values.get("原因", "")),
                "提出时间": now, "裁定人": None, "裁定结果": None,
                "裁定时间": None, "裁定说明": None, "状态": "更正中",
                "关联汇单编号": values.get("关联汇单编号", ""),
                "关联轮次编号": round_no,
            }
            docs.append(corr)
            # 样片进入归属更正中
            sample_doc = self._find_doc(docs, "patrol_sample", sample["样片编号"], ("样片编号",))
            if sample_doc is not None:
                sample_doc["归属状态"] = "归属更正中"
                sample_doc["status"] = "归属更正中"
                sample_doc["abnormal"] = True
                sample_doc["主张归属地块编号"] = target.get("地块编号")
                sample_doc["补核状态"] = "待补核"
            self._refresh_sheet_disputes(docs, corr)
            self._append_event(docs, "样片归属更正",
                               f"{corr_no}：样片 {sample['样片编号']} 可能由 {original.get('地块名称')} "
                               f"改归 {target.get('地块名称')}，更正在途", corr["提出人"])
            return corr

        return self._mutate(work)

    def resolve_attribution_correction(self, corr_ref: Any, values: dict[str, Any]) -> dict[str, Any]:
        corr = self.get_correction(corr_ref)
        if corr is None:
            raise PatrolNotFound("归属更正单", corr_ref)
        decision_text = str(values.get("裁定结果") or values.get("决定") or "维持原归属")
        move = ("改归" in decision_text) or decision_text.lower() in ("move", "reassign") \
            or str(values.get("是否改归", "")).lower() in ("true", "1", "是")
        operator = values.get("裁定人", "核验负责人")

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            doc = self._find_doc(docs, "patrol_correction", corr["更正编号"], ("更正编号",))
            assert doc is not None
            now = _now()
            doc["status"] = "已裁定"
            doc["状态"] = "已裁定"
            doc["pending"] = False
            doc["abnormal"] = False
            doc["裁定人"] = operator
            doc["裁定时间"] = now
            doc["裁定结果"] = "改归主张地块" if move else "维持原登记归属"
            doc["裁定说明"] = values.get("裁定说明", values.get("说明", ""))
            sample_doc = self._find_doc(docs, "patrol_sample", doc["样片编号"], ("样片编号",))
            if sample_doc is not None:
                if move:
                    sample_doc["当前归属地块编号"] = doc["主张归属地块编号"]
                    sample_doc["当前归属地块名称"] = doc["主张归属地块名称"]
                    sample_doc["归属状态"] = "已改归属，待补核"
                    sample_doc["补核状态"] = "待补核"
                    sample_doc["status"] = "已改归属"
                else:
                    sample_doc["当前归属地块编号"] = doc["原归属地块编号"]
                    sample_doc["当前归属地块名称"] = doc["原归属地块名称"]
                    sample_doc["归属状态"] = "已裁定维持原归属"
                    sample_doc["补核状态"] = "无需补核"
                    sample_doc["status"] = "已登记"
                sample_doc["abnormal"] = False
            self._refresh_sheet_disputes(docs, doc, resolved=True)
            self._append_event(docs, "样片归属裁定",
                               f"{doc['更正编号']} 裁定：{doc['裁定结果']}（{operator}）", operator)
            return doc

        return self._mutate(work)

    def recheck_sample(self, sample_ref: Any, values: dict[str, Any]) -> dict[str, Any]:
        sample = self.get_sample(sample_ref)
        if sample is None:
            raise PatrolNotFound("样片", sample_ref)

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            doc = self._find_doc(docs, "patrol_sample", sample["样片编号"], ("样片编号",))
            assert doc is not None
            doc["补核状态"] = "已补核"
            doc["补核结论"] = values.get("补核结论", "补核合格")
            doc["补核人"] = values.get("核对人", values.get("补核人", "质检员"))
            doc["补核时间"] = _now()
            self._append_event(docs, "样片补核",
                               f"样片 {doc['样片编号']} 完成补核：{doc['补核结论']}", doc["补核人"])
            return doc

        return self._mutate(work)

    def _refresh_sheet_disputes(self, docs: list[dict[str, Any]], corr: dict[str, Any],
                                resolved: bool = False) -> None:
        """把归属更正同步到相关汇单 item 的争议事项（登记地块=阻塞，主张地块=非阻塞）。"""
        round_no = corr.get("关联轮次编号") or ""
        for sheet in self._kind_docs(docs, "patrol_sheet"):
            if round_no and sheet.get("轮次编号") != round_no:
                continue
            if corr.get("关联汇单编号") and sheet.get("汇单编号") != corr["关联汇单编号"]:
                continue
            for item in sheet.get("items", []):
                links = item.setdefault("争议事项", [])
                links[:] = [link for link in links if link.get("更正编号") != corr["更正编号"]]
                common = {
                    "更正编号": corr["更正编号"], "样片编号": corr["样片编号"],
                    "状态": "已裁定" if resolved else "更正中",
                    "裁定结果": corr.get("裁定结果"),
                }
                if item.get("地块编号") == corr.get("原归属地块编号"):
                    links.append({**common, "blocking": not resolved,
                                  "方向": f"本块登记样片 {corr['样片编号']} 归属被质疑"
                                          if not resolved else "归属争议已裁定"})
                    if not resolved and item.get("核对状态") == "待核对":
                        item["核对状态"] = "争议待处理"
                        item["错误"] = [
                            f"样片 {corr['样片编号']} 归属更正（{corr['更正编号']}）仍在途中，"
                            "裁定或补核前不能完成本块本轮验收"]
                    if resolved:
                        item["核对状态"] = "待核对"
                        item["错误"] = []
                if item.get("地块编号") == corr.get("主张归属地块编号"):
                    links.append({**common, "blocking": False,
                                  "方向": f"更正主张样片 {corr['样片编号']} 可能来自本块（被主张归属方）"})

    # ── 批准范围 ──────────────────────────────────────────────────────────
    def list_approvals(self) -> list[dict[str, Any]]:
        return self._kind_docs(self._docs(), "patrol_approval")

    def get_approval(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_approval", ref, ("批准编号", "登记编号"))

    def approval_for_round(self, round_no: str, approval_ref: str | None = None) -> dict[str, Any] | None:
        if approval_ref:
            approval = self.get_approval(approval_ref)
            if approval:
                return approval
        approvals = [a for a in self.list_approvals() if a.get("status") == "已批准"]
        if round_no:
            matched = [a for a in approvals if a.get("生效轮次编号") == round_no]
            if matched:
                return matched[-1]
            return None
        return approvals[-1] if approvals else None

    def create_approval(self, values: dict[str, Any]) -> dict[str, Any]:
        code = str(values.get("批准编号") or values.get("登记编号") or "").strip() \
            or _code("APV-HARV", self._docs(), "批准编号")
        plot_refs = values.get("批准地块编号列表") or values.get("批准地块") or []
        if isinstance(plot_refs, str):
            plot_refs = [p.strip() for p in plot_refs.split(",") if p.strip()]
        codes, names = [], []
        for ref in plot_refs:
            plot = self.resolve_plot(ref)
            codes.append((plot or {}).get("地块编号", str(ref)))
            names.append((plot or {}).get("地块名称", str(ref)))

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            if self._find_doc(docs, "patrol_approval", code, ("批准编号", "登记编号")):
                raise PatrolRuleError("APPROVAL_EXISTS", f"批准范围 {code} 已存在")
            doc = {
                "id": self._next_id(docs), "kind": "patrol_approval",
                "status": "已批准", "pending": False, "abnormal": False,
                "登记编号": code, "批准编号": code,
                "批准名称": values.get("批准名称", f"{values.get('批准日期', _now()[:10])} 采收开工批准范围"),
                "批准类型": values.get("批准类型", "采收开工范围"),
                "批准日期": values.get("批准日期", _now()[:10]),
                "生效轮次编号": values.get("生效轮次编号", values.get("轮次编号", "")),
                "批准地块编号列表": codes, "批准地块名称列表": names,
                "批准面积亩数": str(values.get("批准面积亩数", "")),
                "批准人": values.get("批准人", ""),
                "备注": values.get("备注", ""),
            }
            docs.append(doc)
            self._append_event(docs, "批准范围发布",
                               f"{code} 批准地块：{'、'.join(names) or '（空）'}", doc["批准人"])
            return doc

        return self._mutate(work)

    def assert_in_scope(self, approval: dict[str, Any] | None, plot_code: str,
                         plot_name: str = "") -> None:
        if approval is None:
            raise PatrolRuleError("NO_APPROVAL_SCOPE",
                                  "本轮没有已批准的采收开工范围，所有地块均不得放行")
        allowed = set(approval.get("批准地块编号列表") or [])
        plot = self.resolve_plot(plot_code)
        code = (plot or {}).get("地块编号", plot_code)
        aliases = set((plot or {}).get("别名") or [])
        if code in allowed or plot_code in allowed or (aliases & allowed):
            return
        raise PatrolRuleError(
            "SCOPE_EXCEEDED",
            f"地块 {plot_name or code} 不在批准范围 {approval.get('批准编号')} "
            f"（批准地块：{'、'.join(approval.get('批准地块名称列表') or approval.get('批准地块编号列表') or [])}）内，"
            "超过批准范围的地块不得放行",
            approval=approval, plot=code)

    # ── 汇单组卷 ────────────────────────────────────────────────────────────
    def list_sheets(self) -> list[dict[str, Any]]:
        return sorted(self._kind_docs(self._docs(), "patrol_sheet"), key=lambda d: d.get("id", 0))

    def get_sheet(self, ref: Any) -> dict[str, Any] | None:
        return self._find_doc(self._docs(), "patrol_sheet", ref, ("汇单编号", "登记编号"))

    def find_sheet_for_round(self, round_no: str) -> dict[str, Any] | None:
        sheets = [s for s in self.list_sheets() if s.get("轮次编号") == round_no
                  and s.get("status") != "已关闭"]
        return sheets[-1] if sheets else None

    def create_sheet(self, values: dict[str, Any]) -> dict[str, Any]:
        date = str(values.get("巡田日期") or values.get("观测日期") or _now()[:10]).strip()
        round_no = str(values.get("轮次编号") or "").strip()
        if not round_no:
            rounds = [r for r in self.list_rounds()
                      if r.get("巡田日期") == date or r.get("观测日期") == date]
            current = [r for r in rounds if r.get("是否当前轮次")]
            if current:
                round_no = current[0]["轮次编号"]
            elif rounds:
                round_no = rounds[-1]["轮次编号"]
            else:
                round_no = f"PTR-{date.replace('-', '')}-R1"
        round_doc = self.get_round(round_no) or {"轮次编号": round_no, "巡田日期": date}
        sheet_no = str(values.get("汇单编号") or values.get("登记编号") or "").strip()
        if sheet_no and self.get_sheet(sheet_no):
            existing = self.get_sheet(sheet_no)
            existing["_reused"] = True  # type: ignore[index]
            return existing  # type: ignore[return-value]

        plot_refs = values.get("地块编号列表") or values.get("地块列表") or []
        if isinstance(plot_refs, str):
            plot_refs = [p.strip() for p in plot_refs.split(",") if p.strip()]
        if not plot_refs:
            obs_rows = self.list_observations(date=date, round_no=round_no)
            plot_refs = list(dict.fromkeys(o.get("地块编号") for o in obs_rows if o.get("地块编号")))

        approval = self.approval_for_round(round_no, values.get("批准范围编号"))

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            nonlocal sheet_no
            if not sheet_no:
                sheet_no = _code("PAS", docs, "汇单编号", date_part=date)
            items: list[dict[str, Any]] = []
            for plot_ref in plot_refs:
                plot = self.resolve_plot(plot_ref)
                plot_code = (plot or {}).get("地块编号", str(plot_ref))
                plot_name = (plot or {}).get("地块名称", str(plot_ref))
                obs_rows = [o for o in self._kind_docs(docs, "patrol_observation")
                            if o.get("轮次编号") == round_no and o.get("地块编号") == plot_code]
                obs_rows.sort(key=lambda o: int(o.get("测量序号") or 0))
                obs_nos = [o["观测编号"] for o in obs_rows]
                samples = [s["样片编号"] for s in self._kind_docs(docs, "patrol_sample")
                           if s.get("当前归属地块编号") == plot_code
                           or (s.get("登记地块编号") == plot_code
                               and (not s.get("主张归属地块编号") or s.get("归属状态") != "已改归属"))]
                cred = next((c for c in self._kind_docs(docs, "patrol_credential")
                             if c.get("地块编号") == plot_code and c.get("轮次编号") == round_no), None)
                if cred is None:
                    cred_no = f"CRED-{plot_code.replace('PTL-PLOT-', '')}-QUAL-{date.replace('-', '')}"
                    cred = {"id": self._next_id(docs), "kind": "patrol_credential",
                            "status": "待核对", "pending": True, "abnormal": False,
                            "登记编号": cred_no, "凭据编号": cred_no,
                            "凭据名称": f"{plot_name}本轮成熟合格凭据",
                            "地块编号": plot_code, "地块名称": plot_name, "轮次编号": round_no,
                            "合格结论": "成熟核对合格（待系统核对核销）", "凭据状态": "有效待核对",
                            "持有人": [values.get("负责人", "核验员")], "核对人": None,
                            "回执编号": None, "锁持有人": None, "锁令牌": None,
                            "锁状态": "未占用", "备注": "组卷时自动建立凭据"}
                    docs.append(cred)
                disputes: list[dict[str, Any]] = []
                for corr in self._kind_docs(docs, "patrol_correction"):
                    if corr.get("状态") != "更正中":
                        continue
                    if corr.get("原归属地块编号") == plot_code:
                        disputes.append({"更正编号": corr["更正编号"], "样片编号": corr["样片编号"],
                                         "方向": "本块登记样片归属被质疑", "blocking": True,
                                         "状态": "更正中",
                                         "说明": corr.get("更正说明", "")})
                    if corr.get("主张归属地块编号") == plot_code:
                        disputes.append({"更正编号": corr["更正编号"], "样片编号": corr["样片编号"],
                                         "方向": "更正主张样片可能来自本块（被主张归属方）",
                                         "blocking": False, "状态": "更正中",
                                         "说明": corr.get("更正说明", "")})
                item = {
                    "item_key": f"{sheet_no}::{plot_code}", "地块编号": plot_code,
                    "地块名称": plot_name, "轮次编号": round_no,
                    "观测编号列表": obs_nos, "凭据编号": cred["凭据编号"],
                    "样片编号列表": samples, "争议事项": disputes,
                    "核对状态": "争议待处理" if any(d["blocking"] for d in disputes) else "待核对",
                    "成熟结论": None,
                    "错误": [d["说明"] for d in disputes if d["blocking"]] if disputes else [],
                    "回执编号": None, "幂等键": None, "核对人": None, "核对时间": None,
                    "核对快照": None, "开工状态": "未申请", "关联采收批次": None,
                }
                items.append(item)
            sheet = {
                "id": self._next_id(docs), "kind": "patrol_sheet",
                "status": "待核对", "pending": True, "abnormal": bool(
                    any(i["核对状态"] == "争议待处理" for i in items)),
                "登记编号": sheet_no, "汇单编号": sheet_no,
                "汇单名称": values.get("汇单名称", f"{date} 巡田验收汇单（{round_no}）"),
                "巡田日期": date, "观测日期": values.get("观测日期", date),
                "轮次编号": round_no, "组名": values.get("组名", "巡田整组"),
                "负责人": values.get("负责人", "核验员-刘芳"),
                "批准范围编号": (approval or {}).get("批准编号"),
                "状态": "待核对", "整组提交状态": "已组卷，待批量确认",
                "创建时间": _now(), "确认时间": None, "items": items,
            }
            docs.append(sheet)
            self._append_event(docs, "汇单组卷",
                                f"按 {date} / {round_no} 组卷 {sheet_no}，纳入 {len(items)} 个地块",
                                sheet["负责人"])
            sheet["_reused"] = False
            return sheet

        return self._mutate(work)

    # ── 凭据锁（两人互斥核对） ─────────────────────────────────────────────
    def _find_credential(self, docs: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
        cred = self._find_doc(docs, "patrol_credential", key, ("凭据编号", "登记编号"))
        if cred:
            return cred
        # key 也可能是地块编号：取该地块的凭据（优先当前轮次由调用方再过滤）
        plot = self.resolve_plot(key)
        plot_code = (plot or {}).get("地块编号", key)
        creds = [c for c in self._kind_docs(docs, "patrol_credential")
                 if c.get("地块编号") == plot_code]
        return creds[-1] if creds else None

    def claim_credential(self, credential_key: str, holder: str) -> dict[str, Any]:
        holder = (holder or "").strip() or "未署名核对人"

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            cred = self._find_credential(docs, credential_key)
            if cred is None:
                raise PatrolNotFound("核对凭据", credential_key)
            active = next((l for l in self._kind_docs(docs, "patrol_lock")
                           if l.get("凭据编号") == cred["凭据编号"] and l.get("状态") == "held"), None)
            if active is not None and active.get("持有人") != holder:
                return {
                    "ok": False, "code": "CREDENTIAL_LOCKED",
                    "message": f"{cred.get('凭据名称', cred['凭据编号'])}正由 {active['持有人']} "
                               f"于 {active.get('占用时间')} 占用核对；两位人员无法同时完成同一凭据的核对",
                    "凭据编号": cred["凭据编号"], "lock": active,
                    "lock_holder": active["持有人"],
                }
            if active is not None and active.get("持有人") == holder:
                return {"ok": True, "duplicate": True, "token": active["令牌"],
                        "凭据编号": cred["凭据编号"], "lock": active,
                        "message": f"{holder} 已持有该凭据的核对锁，令牌仍有效"}
            token = secrets.token_hex(16)
            lock = {"id": self._next_id(docs), "kind": "patrol_lock",
                    "凭据编号": cred["凭据编号"], "地块编号": cred.get("地块编号"),
                    "轮次编号": cred.get("轮次编号"), "持有人": holder, "令牌": token,
                    "占用时间": _now(), "状态": "held"}
            docs.append(lock)
            cred["锁持有人"] = holder
            cred["锁令牌"] = token
            cred["锁状态"] = "占用中"
            self._append_event(docs, "凭据占用", f"{holder} 领取 {cred['凭据编号']} 核对权", holder)
            return {"ok": True, "token": token, "凭据编号": cred["凭据编号"],
                    "lock": lock, "message": f"{holder} 已取得 {cred['凭据编号']} 的独占核对权"}

        return self._mutate(work)

    def release_credential(self, credential_key: str, token: str, holder: str | None = None) -> dict[str, Any]:
        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            cred = self._find_credential(docs, credential_key)
            if cred is None:
                raise PatrolNotFound("核对凭据", credential_key)
            lock = next((l for l in self._kind_docs(docs, "patrol_lock")
                         if l.get("凭据编号") == cred["凭据编号"] and l.get("状态") == "held"), None)
            if lock is None:
                return {"ok": True, "message": "凭据当前没有占用中的锁"}
            if token and lock.get("令牌") != token:
                return {"ok": False, "code": "LOCK_TOKEN_MISMATCH",
                        "message": "释放令牌与占用锁不匹配"}
            lock["状态"] = "released"
            lock["释放时间"] = _now()
            cred["锁状态"] = "未占用"
            cred["锁令牌"] = None
            cred["锁持有人"] = None
            return {"ok": True, "message": f"{cred['凭据编号']} 核对锁已释放"}

        return self._mutate(work)

    # ── 成熟核对 + 批量确认 + 回执幂等 ─────────────────────────────────────
    def evaluate_maturity(self, obs_docs: list[dict[str, Any]]) -> tuple[str, list[str], dict[str, Any]]:
        """返回 (结论, 错误列表, 核对依据)。结论为 合格 / 不合格 / 数据不全。"""
        errors: list[str] = []
        basis: dict[str, Any] = {}
        for obs in obs_docs:
            row_basis: dict[str, Any] = {"观测编号": obs.get("观测编号"),
                                         "观测日期": obs.get("观测日期"),
                                         "测量序号": obs.get("测量序号")}
            for rule in MATURE_RULES:
                field = rule["字段"]
                value = _to_float(obs.get(field))
                row_basis[field] = obs.get(field)
                if value is None:
                    errors.append(f"观测 {obs.get('观测编号')} 缺少可数值化的「{field}」")
                elif value < rule["最小值"]:
                    errors.append(
                        f"观测 {obs.get('观测编号')}（{obs.get('观测日期')} 第{obs.get('测量序号')}次测量）"
                        f"「{field}」={obs.get(field)} 未达标准 {rule['标签']}")
            basis[obs.get("观测编号", "")] = row_basis
        if errors:
            return ("数据不全" if any("缺少" in e for e in errors) else "不合格"), errors, basis
        return "合格", [], basis

    def confirm_item(self, sheet_ref: Any, plot_ref: Any, *, operator: str,
                     lock_token: str | None = None, idempotency_key: str | None = None,
                     observation_nos: list[str] | None = None,
                     allow_dispute: bool = False) -> dict[str, Any]:
        """核对单个地块 item 并出具回执；任何业务失败都以结果 dict 返回（HTTP 200）。"""
        operator = (operator or "").strip() or "未署名核对人"

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            sheet = self._find_doc(docs, "patrol_sheet", sheet_ref, ("汇单编号", "登记编号"))
            if sheet is None:
                raise PatrolNotFound("巡田验收汇单", sheet_ref)
            item = self._find_item(sheet, plot_ref)
            if item is None:
                return {"ok": False, "code": "ITEM_NOT_FOUND",
                        "message": f"汇单 {sheet.get('汇单编号')} 中找不到地块 {plot_ref} 的验收明细",
                        "汇单编号": sheet.get("汇单编号")}

            plot_code = item["地块编号"]
            plot_name = item.get("地块名称", plot_code)
            sheet_no = sheet["汇单编号"]
            round_no = sheet["轮次编号"]

            # ① 幂等：已有回执时，原请求重试只返回原回执，绝不多一份
            existing_receipt = None
            if item.get("回执编号"):
                existing_receipt = self._find_doc(docs, "patrol_receipt", item["回执编号"],
                                                  ("回执编号", "登记编号"))
            if existing_receipt is not None:
                same_key = bool(idempotency_key and existing_receipt.get("幂等键") == idempotency_key)
                same_request = (
                    not observation_nos
                    and list(item.get("观测编号列表") or []) == list(existing_receipt.get("观测编号列表") or [])
                    and existing_receipt.get("核对人") == operator)
                if same_key or same_request:
                    existing_receipt["重放次数"] = int(existing_receipt.get("重放次数", 0)) + 1
                    self._append_event(docs, "回执重试",
                                       f"{plot_name} 原回执 {existing_receipt['回执编号']} 被重试，返回原回执（第"
                                       f"{existing_receipt['重放次数']}次重放），未新增回执", operator)
                    return {"ok": True, "duplicate": True, "replayed": True,
                            "code": "RECEIPT_REPLAY",
                            "message": f"地块 {plot_name} 的原回执 {existing_receipt['回执编号']} 已存在，"
                                       "重试按原回执返回，未重复出具",
                            "地块编号": plot_code, "地块名称": plot_name,
                            "receipt": self._public_receipt(existing_receipt),
                            "item": self._public_item(item), "汇单编号": sheet_no}
                return {"ok": False, "code": "ITEM_ALREADY_ACCEPTED",
                        "message": f"地块 {plot_name} 本轮已由 {existing_receipt.get('核对人')} 核对通过，"
                                   f"回执 {existing_receipt['回执编号']}；同一地块同一轮次不得重复出回执",
                        "receipt": self._public_receipt(existing_receipt)}

            # ② 轮次身份：精确绑定本轮测量；其他轮次（含上周确认）不得顶替
            wanted = observation_nos or list(item.get("观测编号列表") or [])
            obs_docs: list[dict[str, Any]] = []
            for obs_no in wanted:
                obs = self._find_doc(docs, "patrol_observation", obs_no, ("观测编号", "登记编号"))
                if obs is None:
                    return self._fail_item(item, f"观测记录 {obs_no} 不存在", "OBS_NOT_FOUND", docs,
                                           sheet, operator)
                if obs.get("轮次编号") != round_no:
                    return self._fail_item(
                        item,
                        f"观测 {obs_no} 属于轮次 {obs.get('轮次编号')}，与汇单轮次 {round_no} 不一致；"
                        "同一地块同一天的两次测量须按实际轮次核对，不能拿上周确认顶替今天草稿",
                        "ROUND_MISMATCH", docs, sheet, operator,
                        extra={"观测轮次": obs.get("轮次编号"), "汇单轮次": round_no})
                if obs.get("地块编号") != plot_code:
                    return self._fail_item(
                        item, f"观测 {obs_no} 属于地块 {obs.get('地块名称')}，不属于 {plot_name}",
                        "PLOT_MISMATCH", docs, sheet, operator)
                obs_docs.append(obs)
            obs_docs.sort(key=lambda o: int(o.get("测量序号") or 0))

            # ③ 成熟核对（按本轮实际测量值）
            conclusion, errors, basis = self.evaluate_maturity(obs_docs)
            if errors:
                return self._fail_item(item, "成熟核对未通过：" + "；".join(errors),
                                       "MATURITY_NOT_MET", docs, sheet, operator,
                                       extra={"成熟结论": conclusion, "核对依据": basis})

            # ④ 样片归属争议：登记地块上的阻塞更正未裁定则不能完成；被主张地块仅挂争议附件
            blocking_corrections = [c for c in self._kind_docs(docs, "patrol_correction")
                                    if (c.get("状态") or c.get("status")) == "更正中"
                                    and c.get("原归属地块编号") == plot_code
                                    and (not c.get("关联轮次编号") or c.get("关联轮次编号") == round_no)]
            dispute_links: list[dict[str, Any]] = []
            for corr in self._kind_docs(docs, "patrol_correction"):
                if (corr.get("状态") or corr.get("status")) != "更正中":
                    continue
                involves = (corr.get("原归属地块编号") == plot_code
                             or corr.get("主张归属地块编号") == plot_code
                             or corr.get("样片编号") in (item.get("样片编号列表") or []))
                if not involves:
                    continue
                blocking = corr.get("原归属地块编号") == plot_code
                dispute_links.append({"更正编号": corr["更正编号"], "样片编号": corr["样片编号"],
                                      "blocking": blocking, "状态": "更正中",
                                      "方向": ("本块登记样片归属被质疑" if blocking
                                              else f"更正主张样片可能来自本块（{corr.get('更正编号')}）")})
            if blocking_corrections and not allow_dispute:
                item["核对状态"] = "争议待处理"
                item["错误"] = [
                    f"样片 {c.get('样片编号')} 归属更正 {c['更正编号']} 仍在途中，"
                    "请先更正/裁定样片归属或完成补核后再重试本块批量确认"
                    for c in blocking_corrections]
                self._recompute_sheet_status(sheet)
                self._append_event(docs, "批量核对受阻",
                                   f"{plot_name} 因样片归属争议未完成核对：{item['错误'][0]}", operator)
                return {"ok": False, "code": "SAMPLE_DISPUTE_OPEN",
                        "message": "；".join(item["错误"]),
                        "地块编号": plot_code, "地块名称": plot_name,
                        "disputes": dispute_links, "item": self._public_item(item),
                        "汇单编号": sheet_no}

            # ⑤ 凭据互斥：同一合格凭据同一轮次只能被一位人员完成核对
            credential = None
            cred_ref = item.get("凭据编号")
            if cred_ref:
                credential = self._find_doc(docs, "patrol_credential", cred_ref,
                                             ("凭据编号", "登记编号"))
            if credential is None:
                credential = next((c for c in self._kind_docs(docs, "patrol_credential")
                                   if c.get("地块编号") == plot_code and c.get("轮次编号") == round_no), None)

            lock_doc = None
            token_used = lock_token
            if credential is not None:
                if credential.get("核对人") and credential.get("回执编号"):
                    return {"ok": False, "code": "CREDENTIAL_ALREADY_VERIFIED",
                            "message": f"凭据 {credential['凭据编号']} 已由 {credential.get('核对人')} "
                                       f"完成核对（回执 {credential.get('回执编号')}），不能再次核对",
                            "凭据编号": credential["凭据编号"],
                            "回执编号": credential.get("回执编号")}
                lock_doc = next((l for l in self._kind_docs(docs, "patrol_lock")
                                 if l.get("凭据编号") == credential["凭据编号"]
                                 and l.get("状态") == "held"), None)
                if lock_doc is not None:
                    if lock_doc.get("持有人") != operator and not (
                            lock_token and lock_doc.get("令牌") == lock_token):
                        self._append_event(docs, "核对冲突",
                                           f"{operator} 尝试核对 {plot_name} 凭据，"
                                           f"但锁由 {lock_doc['持有人']} 持有", operator)
                        return {"ok": False, "code": "CREDENTIAL_LOCKED",
                                "message": f"{credential.get('凭据名称', credential['凭据编号'])} 正由 "
                                           f"{lock_doc['持有人']} 占用核对；两位人员手中的东地合格凭据"
                                           "无法同时完成核对，请等待对方完成或释放后重试",
                                "凭据编号": credential["凭据编号"],
                                "lock_holder": lock_doc["持有人"], "lock": lock_doc,
                                "地块编号": plot_code}
                    if not lock_token:
                        token_used = lock_doc.get("令牌")
                else:
                    # 事务内自动领取锁：并发的另一个核对请求会在序列化后看到锁/已核对状态
                    token_used = secrets.token_hex(16)
                    lock_doc = {"id": self._next_id(docs), "kind": "patrol_lock",
                                "凭据编号": credential["凭据编号"], "地块编号": plot_code,
                                "轮次编号": round_no, "持有人": operator, "令牌": token_used,
                                "占用时间": _now(), "状态": "held"}
                    docs.append(lock_doc)
                    credential["锁持有人"] = operator
                    credential["锁令牌"] = token_used
                    credential["锁状态"] = "占用中"

            # ⑥ 落快照 + 出回执（快照只含本次核对的实际测量值，之后更正不改写）
            snapshot = {obs["观测编号"]: {
                "观测日期": obs.get("观测日期"), "轮次编号": obs.get("轮次编号"),
                "测量序号": obs.get("测量序号"), "测量时段": obs.get("测量时段", ""),
                "株高厘米": obs.get("株高厘米"), "叶片数": obs.get("叶片数"),
                "根部直径厘米": obs.get("根部直径厘米", ""), "病虫害": obs.get("病虫害", ""),
                "数据版本": obs.get("数据版本", ""),
            } for obs in obs_docs}
            logical_key = idempotency_key or f"{sheet_no}|{plot_code}|{round_no}|{_fingerprint(snapshot)}"
            receipt_no = self._receipt_no(docs, plot_code)
            receipt = {
                "id": self._next_id(docs), "kind": "patrol_receipt",
                "status": "有效", "pending": False, "abnormal": False,
                "登记编号": receipt_no, "回执编号": receipt_no,
                "汇单编号": sheet_no, "汇单id": sheet.get("id"), "轮次编号": round_no,
                "地块编号": plot_code, "地块名称": plot_name,
                "观测编号列表": [o["观测编号"] for o in obs_docs],
                "凭据编号": (credential or {}).get("凭据编号"),
                "核对人": operator, "核对时间": _now(),
                "幂等键": logical_key, "逻辑键": logical_key,
                "数值指纹": _fingerprint(snapshot),
                "成熟结论": conclusion, "核对依据": basis, "核对规则": MATURE_RULES,
                "争议事项": dispute_links, "核对快照": snapshot,
                "锁令牌": token_used, "重放次数": 0,
                "备注": "批量确认生成的本轮成熟核对回执；快照为核对当时实际值",
            }
            docs.append(receipt)

            item["核对状态"] = "核对通过"
            item["成熟结论"] = conclusion
            item["错误"] = []
            item["回执编号"] = receipt_no
            item["幂等键"] = logical_key
            item["核对人"] = operator
            item["核对时间"] = receipt["核对时间"]
            item["核对快照"] = snapshot
            item["争议事项"] = dispute_links
            self._recompute_sheet_status(sheet)

            if credential is not None:
                credential["status"] = "已核对"
                credential["核对状态"] = "已核对"
                credential["凭据状态"] = f"已核对，回执 {receipt_no}"
                credential["核对人"] = operator
                credential["回执编号"] = receipt_no
                credential["锁状态"] = "已完成"
                credential["锁令牌"] = None
                if lock_doc is not None:
                    lock_doc["状态"] = "completed"
                    lock_doc["完成时间"] = receipt["核对时间"]
                    lock_doc["回执编号"] = receipt_no

            self._append_event(docs, "成熟核对通过",
                               f"{plot_name} 本轮 {len(obs_docs)} 条测量核对合格，出具回执 {receipt_no}",
                               operator)
            return {"ok": True, "duplicate": False, "code": "ACCEPTED",
                    "message": f"地块 {plot_name} 本轮成熟核对通过，验收回执 {receipt_no} 已出具",
                    "地块编号": plot_code, "地块名称": plot_name,
                    "receipt": self._public_receipt(receipt),
                    "item": self._public_item(item), "汇单编号": sheet_no,
                    "maturity": conclusion, "disputes": dispute_links}

        return self._mutate(work)

    def _fail_item(self, item: dict[str, Any], message: str, code: str,
                   docs: list[dict[str, Any]], sheet: dict[str, Any], operator: str,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
        item["核对状态"] = "核对有误"
        item["错误"] = [message]
        self._recompute_sheet_status(sheet)
        self._append_event(docs, "批量核对有误", f"{item.get('地块名称')}：{message}", operator)
        result = {"ok": False, "code": code, "message": message,
                  "地块编号": item.get("地块编号"), "地块名称": item.get("地块名称"),
                  "item": self._public_item(item), "汇单编号": sheet.get("汇单编号")}
        if extra:
            result.update(extra)
        return result

    @staticmethod
    def _find_item(sheet: dict[str, Any], plot_ref: Any) -> dict[str, Any] | None:
        text = str(plot_ref or "").strip()
        for item in sheet.get("items", []):
            if text in (str(item.get("地块编号", "")), str(item.get("地块名称", "")),
                        str(item.get("item_key", ""))):
                return item
        # 别名/方位宽松匹配
        domain = PatrolDomain()
        plot = domain.resolve_plot(text)
        code = (plot or {}).get("地块编号")
        for item in sheet.get("items", []):
            if code and item.get("地块编号") == code:
                return item
        return None

    def _receipt_no(self, docs: list[dict[str, Any]], plot_code: str) -> str:
        suffix = plot_code.replace("PTL-PLOT-", "").replace("PLOT-", "") or "PLOT"
        day = _today_compact()
        head = f"RCP-{day}-{suffix}-"
        seq = 0
        for doc in self._kind_docs(docs, "patrol_receipt"):
            no = str(doc.get("回执编号") or "")
            if no.startswith(head):
                try:
                    seq = max(seq, int(no.rsplit("-", 1)[-1]))
                except ValueError:
                    continue
        return f"{head}{seq + 1:02d}"

    @staticmethod
    def _recompute_sheet_status(sheet: dict[str, Any]) -> None:
        items = sheet.get("items", [])
        if not items:
            return
        passed = sum(1 for i in items if i.get("核对状态") == "核对通过" and i.get("回执编号"))
        if passed == len(items):
            sheet["status"] = "核对通过"
            sheet["状态"] = "核对通过"
            sheet["pending"] = False
            sheet["abnormal"] = False
            sheet["整组提交状态"] = "全部地块已批量确认"
            if not sheet.get("确认时间"):
                sheet["确认时间"] = _now()
        elif passed > 0:
            sheet["status"] = "部分通过"
            sheet["状态"] = "部分通过"
            sheet["pending"] = True
            sheet["abnormal"] = any(i.get("核对状态") in ("核对有误", "争议待处理") for i in items)
            sheet["整组提交状态"] = f"已确认 {passed}/{len(items)}，错误地块可更正后重试"
        else:
            sheet["status"] = "待核对"
            sheet["状态"] = "待核对"

    @staticmethod
    def _public_receipt(receipt: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in receipt.items() if k != "_reused"}

    @staticmethod
    def _public_item(item: dict[str, Any]) -> dict[str, Any]:
        return dict(item)

    @staticmethod
    def _append_event(docs: list[dict[str, Any]], event_type: str, message: str,
                      operator: str = "系统") -> None:
        docs.append({"id": max((int(d.get("id", 0) or 0) for d in docs), default=0) + 1,
                     "kind": "patrol_event", "时间": _now(), "事件类型": event_type,
                     "内容": message, "操作人": operator})

    def list_events(self, sheet_ref: str | None = None) -> list[dict[str, Any]]:
        events = self._kind_docs(self._docs(), "patrol_event")
        if sheet_ref:
            sheet = self.get_sheet(sheet_ref)
            no = str((sheet or {}).get("汇单编号", sheet_ref))
            events = [e for e in events if no in str(e.get("内容", ""))]
        return sorted(events, key=lambda e: e.get("id", 0))

    # ── 批量确认（整组提交 + 部分失败 + 批次幂等） ─────────────────────────
    def batch_confirm(self, sheet_ref: Any, payload: dict[str, Any]) -> dict[str, Any]:
        sheet = self.get_sheet(sheet_ref)
        if sheet is None:
            raise PatrolNotFound("巡田验收汇单", sheet_ref)
        operator = str(payload.get("核对人") or payload.get("operator") or "批量核对员").strip()
        batch_key = str(payload.get("幂等键") or payload.get("batch_key") or "").strip()
        item_payloads = payload.get("items") or []
        selected_plots = payload.get("地块编号列表") or payload.get("plots") or []
        allow_dispute = bool(payload.get("允许带争议核对", False))

        targets: list[dict[str, Any]] = []
        if item_payloads:
            for entry in item_payloads:
                targets.append(entry if isinstance(entry, dict) else {"地块编号": entry})
        elif selected_plots:
            targets = [{"地块编号": p} for p in selected_plots]
        else:
            targets = [{"地块编号": i["地块编号"]} for i in sheet.get("items", [])]

        if not batch_key:
            fingerprint = _fingerprint({"targets": json_dumps(
                sorted(str(t.get("地块编号")) for t in targets))})
            batch_key = f"AUTO-{sheet['汇单编号']}-{fingerprint}"

        results: list[dict[str, Any]] = []
        for target in targets:
            plot_ref = target.get("地块编号") or target.get("plot")
            item_key = target.get("幂等键") or (f"{batch_key}::{plot_ref}" if payload.get("幂等键") else None)
            result = self.confirm_item(
                sheet["汇单编号"], plot_ref,
                operator=str(target.get("核对人") or operator),
                lock_token=target.get("lock_token") or target.get("锁令牌"),
                idempotency_key=item_key,
                observation_nos=target.get("观测编号") or target.get("观测编号列表"),
                allow_dispute=allow_dispute or bool(target.get("允许带争议核对", False)))
            results.append(result)

        success = [r for r in results if r.get("ok")]
        failed = [r for r in results if not r.get("ok")]
        replayed = [r for r in success if r.get("replayed")]

        def record_batch(docs: list[dict[str, Any]]) -> dict[str, Any]:
            existing = next((d for d in self._kind_docs(docs, "patrol_batch")
                             if d.get("批次键") == batch_key), None)
            summary = {"批次键": batch_key, "汇单编号": sheet["汇单编号"], "核对人": operator,
                       "时间": _now(), "目标": [str(t.get("地块编号")) for t in targets],
                       "成功地块": [r.get("地块编号") for r in success],
                       "失败地块": [r.get("地块编号") for r in failed],
                       "重放地块": [r.get("地块编号") for r in replayed],
                       "结果摘要": [{"地块": r.get("地块名称"), "ok": r.get("ok"),
                                  "code": r.get("code"), "message": r.get("message"),
                                  "回执": (r.get("receipt") or {}).get("回执编号")}
                                 for r in results]}
            if existing is not None:
                existing["重试次数"] = int(existing.get("重试次数", 0)) + 1
                existing.update(summary)
                existing["状态"] = "已重试"
                return {"batch": existing, "batch_replayed": True}
            doc = {"id": self._next_id(docs), "kind": "patrol_batch", "status": "已完成",
                   "pending": False, "abnormal": bool(failed), "登记编号": batch_key,
                   "重试次数": 0, **summary}
            docs.append(doc)
            return {"batch": doc, "batch_replayed": False}

        batch_info = self._mutate(record_batch)
        latest_sheet = self.get_sheet(sheet["汇单编号"])
        all_passed = not failed
        message = (f"整组批量确认完成：{len(success)} 个地块成功（其中 {len(replayed)} 个为原回执重试），"
                   f"{len(failed)} 个地块有误；错误地块更正后可直接重试，已成功地块重试不会多回执")
        if all_passed:
            message = f"整组 {len(success)} 个地块全部核对通过；" + (
                f"{len(replayed)} 个地块返回原回执（幂等重试）" if replayed else "回执均已出具")
        return {
            "ok": all_passed, "code": "BATCH_ALL_PASSED" if all_passed else "BATCH_PARTIAL_FAILED",
            "message": message, "汇单编号": sheet["汇单编号"],
            "batch_key": batch_key, "batch_replayed": batch_info["batch_replayed"],
            "success_count": len(success), "failed_count": len(failed),
            "replayed_count": len(replayed), "results": results,
            "sheet": latest_sheet,
        }

    def batch_confirm_by_date(self, values: dict[str, Any]) -> dict[str, Any]:
        date = str(values.get("观测日期") or values.get("巡田日期") or _now()[:10]).strip()
        round_no = values.get("轮次编号") or None
        sheet_ref = values.get("汇单编号") or values.get("sheet")
        sheet = None
        if sheet_ref:
            sheet = self.get_sheet(sheet_ref)
        if sheet is None and round_no:
            sheet = self.find_sheet_for_round(str(round_no))
        if sheet is None:
            candidates = [s for s in self.list_sheets()
                          if s.get("巡田日期") == date or s.get("观测日期") == date]
            open_sheets = [s for s in candidates if s.get("status") != "已关闭"]
            sheet = (open_sheets[-1] if open_sheets else candidates[-1] if candidates else None)
        if sheet is None:
            sheet = self.create_sheet({**values, "巡田日期": date, "轮次编号": round_no})
        return self.batch_confirm(sheet["汇单编号"], values)

    # ── 开工申请 / 放行（批准范围闸门） ────────────────────────────────────
    def _work_start_view(self, doc: dict[str, Any]) -> dict[str, Any]:
        return dict(doc)

    def apply_work_start(self, values: dict[str, Any]) -> dict[str, Any]:
        sheet_ref = values.get("汇单编号") or values.get("sheet_ref")
        plot_ref = values.get("地块编号") or values.get("关联地块")
        applicant = str(values.get("申请人") or values.get("操作人") or "采收负责人").strip()
        sheet = self.get_sheet(sheet_ref)
        if sheet is None:
            raise PatrolNotFound("巡田验收汇单", sheet_ref)
        item = self._find_item(sheet, plot_ref)
        if item is None:
            return {"ok": False, "code": "ITEM_NOT_FOUND",
                    "message": f"汇单 {sheet.get('汇单编号')} 中找不到地块 {plot_ref}"}
        plot_code = item["地块编号"]
        plot_name = item.get("地块名称", plot_code)
        approval = self.approval_for_round(sheet.get("轮次编号", ""),
                                           values.get("批准范围编号") or sheet.get("批准范围编号"))

        # 先校验本轮已验收（成熟核对通过且有回执）
        if not item.get("回执编号"):
            return {"ok": False, "code": "NOT_ACCEPTED",
                    "message": f"地块 {plot_name} 尚未通过本轮成熟核对"
                               f"（当前状态：{item.get('核对状态')}；{ '；'.join(item.get('错误') or []) or '待核对'}），"
                               "采收人员只能为本轮已经通过成熟核对的地块办理开工/采收",
                    "item": self._public_item(item)}
        # 再校验批准范围
        try:
            self.assert_in_scope(approval, plot_code, plot_name)
        except PatrolRuleError as exc:
            return {"ok": False, "code": exc.code, "message": exc.message, **exc.extra}

        receipt = self._find_doc(self._docs(), "patrol_receipt", item["回执编号"], ("回执编号",))
        # 核对范围：无争议观测 + 发生争议的样片（争议在途也如实列出，供开工核对）
        obs_nos = item.get("观测编号列表") or []
        undisputed_obs = [o for o in self.list_observations(round_no=sheet["轮次编号"])
                          if o.get("观测编号") in obs_nos]
        disputed_samples = []
        for link in item.get("争议事项", []):
            sample = self.get_sample(link.get("样片编号"))
            corr = self.get_correction(link.get("更正编号"))
            disputed_samples.append({
                "样片编号": link.get("样片编号"),
                "样片名称": (sample or {}).get("样片名称"),
                "归属状态": (sample or {}).get("归属状态"),
                "补核状态": (sample or {}).get("补核状态"),
                "更正编号": link.get("更正编号"),
                "更正状态": (corr or {}).get("状态", link.get("状态")),
                "方向": link.get("方向"),
                "是否阻塞": link.get("blocking", False),
                "主张归属地块": (corr or {}).get("主张归属地块名称"),
            })

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            existing = next((w for w in self._kind_docs(docs, "patrol_work_start")
                              if w.get("汇单编号") == sheet["汇单编号"]
                              and w.get("地块编号") == plot_code
                              and (w.get("状态") or w.get("status")) in ("已申请", "已开工")), None)
            if existing is not None:
                return {"ok": True, "duplicate": True, "code": "WORK_START_EXISTS",
                        "message": f"地块 {plot_name} 已有开工单 {existing['开工编号']}（{existing.get('状态') or existing.get('status')}）",
                        "work_start": self._work_start_view(existing),
                        "核对范围": existing.get("核对范围")}
            ws_no = _code("WS", docs, "开工编号")
            scope_view = {
                "合格回执": item.get("回执编号"),
                "核对人": item.get("核对人"),
                "核对时间": item.get("核对时间"),
                "无争议观测": [{"观测编号": o.get("观测编号"), "观测日期": o.get("观测日期"),
                            "测量序号": o.get("测量序号"), "株高厘米": o.get("株高厘米"),
                            "叶片数": o.get("叶片数"), "成熟结论": (receipt or {}).get("成熟结论")}
                           for o in undisputed_obs],
                "争议样片": disputed_samples,
                "备注": "样片归属更正在途中不阻塞东地基于无争议观测的开工申请；"
                        "争议样片单独挂账，如需补核按样片补核流程办理；"
                        "其他无争议地块（如南地）的合格结果仍可单独办理",
            }
            ws = {"id": self._next_id(docs), "kind": "patrol_work_start",
                  "status": "已申请", "状态": "已申请", "pending": True, "abnormal": False,
                  "登记编号": ws_no, "开工编号": ws_no,
                  "汇单编号": sheet["汇单编号"], "汇单id": sheet.get("id"),
                  "轮次编号": sheet["轮次编号"], "地块编号": plot_code, "地块名称": plot_name,
                  "批准范围编号": (approval or {}).get("批准编号"),
                  "申请人": applicant, "申请时间": _now(), "批准人": None, "批准时间": None,
                  "核对范围": scope_view, "申请说明": values.get("申请说明", "东地已选定申请开工"),
                  "关联采收批次": None}
            docs.append(ws)
            sheet_doc = self._find_doc(docs, "patrol_sheet", sheet["汇单编号"], ("汇单编号",))
            if sheet_doc is not None:
                it = self._find_item(sheet_doc, plot_code)
                if it is not None:
                    it["开工状态"] = "已申请"
            self._append_event(docs, "开工申请",
                               f"{applicant} 为 {plot_name} 提交开工申请 {ws_no}，"
                               f"回执 {item.get('回执编号')}，争议样片 {len(disputed_samples)} 件挂账",
                               applicant)
            return {"ok": True, "duplicate": False, "code": "WORK_START_APPLIED",
                    "message": f"{plot_name} 开工申请 {ws_no} 已受理：本轮成熟核对回执 {item.get('回执编号')} 有效，"
                               f"批准范围 {(approval or {}).get('批准编号')} 覆盖该地块；"
                               f"在途归属争议样片 {len(disputed_samples)} 件已随单核对挂账",
                    "work_start": self._work_start_view(ws), "核对范围": scope_view}

        return self._mutate(work)

    def approve_work_start(self, ws_ref: Any, values: dict[str, Any]) -> dict[str, Any]:
        ws = self._find_doc(self._docs(), "patrol_work_start", ws_ref, ("开工编号", "登记编号"))
        if ws is None:
            raise PatrolNotFound("开工申请单", ws_ref)
        approver = str(values.get("批准人") or values.get("操作人") or "生产负责人").strip()

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            doc = self._find_doc(docs, "patrol_work_start", ws["开工编号"], ("开工编号",))
            assert doc is not None
            sheet = self._find_doc(docs, "patrol_sheet", doc["汇单编号"], ("汇单编号",))
            approval = self.approval_for_round(doc.get("轮次编号", ""), doc.get("批准范围编号"))
            try:
                self.assert_in_scope(approval, doc["地块编号"], doc.get("地块名称", ""))
            except PatrolRuleError as exc:
                return {"ok": False, "code": exc.code, "message": exc.message, **exc.extra}
            doc["status"] = "已开工"
            doc["状态"] = "已开工"
            doc["pending"] = False
            doc["批准人"] = approver
            doc["批准时间"] = _now()
            sheet_doc = sheet
            if sheet_doc is not None:
                it = self._find_item(sheet_doc, doc["地块编号"])
                if it is not None:
                    it["开工状态"] = "已开工"
            self._append_event(docs, "开工放行",
                               f"{doc['地块名称']} 开工申请 {doc['开工编号']} 经 {approver} 批准放行", approver)
            return {"ok": True, "code": "WORK_START_APPROVED",
                    "message": f"{doc['地块名称']} 已批准开工（放行），开工单 {doc['开工编号']}",
                    "work_start": self._work_start_view(doc)}

        return self._mutate(work)

    def release_plot(self, values: dict[str, Any]) -> dict[str, Any]:
        """一步完成开工申请 + 批准放行（采收人员的「放行」动作）。"""
        applied = self.apply_work_start(values)
        if not applied.get("ok"):
            return applied
        ws_no = applied["work_start"]["开工编号"]
        if applied.get("work_start", {}).get("状态") == "已开工":
            return {**applied, "code": "ALREADY_RELEASED",
                    "message": f"{applied['work_start'].get('地块名称')} 此前已放行"}
        approved = self.approve_work_start(ws_no, values)
        return approved

    def list_work_starts(self) -> list[dict[str, Any]]:
        return self._kind_docs(self._docs(), "patrol_work_start")

    # ── 采收登记关联汇单 ───────────────────────────────────────────────────
    def validate_harvest_registration(self, values: dict[str, Any]) -> list[str]:
        """HarvestService 调用：返回错误列表（空=通过）。"""
        errors: list[str] = []
        sheet_ref = values.get("关联巡田验收汇单")
        plot_ref = values.get("关联地块")
        plot = self.resolve_plot(plot_ref) if plot_ref else None
        if not sheet_ref:
            # 纳入巡田管理的地块，采收必须回链汇单；普通主台账地块保持原流程
            if plot and plot.get("_来自主地块台账") is None:
                errors.append(
                    f"地块 {plot.get('地块名称') or plot_ref} 已纳入巡田验收管理，"
                    "采收记录登记时必须关联本轮「巡田验收汇单」，且只能为本轮已通过成熟核对的地块办理采收")
            return errors
        sheet = self.get_sheet(sheet_ref)
        if sheet is None:
            errors.append(f"关联巡田验收汇单 {sheet_ref} 不存在")
            return errors
        item = self._find_item(sheet, plot_ref) if plot_ref else None
        if item is None:
            errors.append(f"汇单 {sheet.get('汇单编号')} 中没有地块 {plot_ref} 的验收明细，无法关联采收记录")
            return errors
        if not item.get("回执编号"):
            reason = "；".join(item.get("错误") or []) or f"当前核对状态为 {item.get('核对状态')}"
            errors.append(
                f"汇单 {sheet['汇单编号']} 中地块 {item.get('地块名称')} 尚未通过本轮成熟核对"
                f"（{reason}），不能登记采收；请先在批量确认中完成核对并取得回执")
        return errors

    def bind_harvest(self, sheet_ref: Any, plot_ref: Any, harvest_no: str,
                     operator: str = "采收人员") -> dict[str, Any]:
        sheet = self.get_sheet(sheet_ref)
        if sheet is None:
            raise PatrolNotFound("巡田验收汇单", sheet_ref)
        item = self._find_item(sheet, plot_ref)
        if item is None:
            raise PatrolRuleError("ITEM_NOT_FOUND", f"汇单 {sheet_ref} 中找不到地块 {plot_ref}")

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            sheet_doc = self._find_doc(docs, "patrol_sheet", sheet["汇单编号"], ("汇单编号",))
            assert sheet_doc is not None
            it = self._find_item(sheet_doc, item["地块编号"])
            assert it is not None
            it["关联采收批次"] = harvest_no
            if it.get("开工状态") in (None, "未申请"):
                it["开工状态"] = "采收已登记"
            for ws in self._kind_docs(docs, "patrol_work_start"):
                if ws.get("汇单编号") == sheet_doc["汇单编号"] and ws.get("地块编号") == it["地块编号"]:
                    ws["关联采收批次"] = harvest_no
                    if (ws.get("状态") or ws.get("status")) == "已申请":
                        ws["状态"] = "已开工"
                        ws["status"] = "已开工"
            self._append_event(docs, "采收关联汇单",
                               f"采收批次 {harvest_no} 登记并关联汇单 {sheet_doc['汇单编号']} "
                               f"地块 {it.get('地块名称')}（回执 {it.get('回执编号')}）", operator)
            return {"ok": True, "汇单编号": sheet_doc["汇单编号"], "地块编号": it["地块编号"],
                    "关联采收批次": harvest_no, "回执编号": it.get("回执编号")}

        return self._mutate(work)

    # ── 采收后数据更正与核对快照追溯 ───────────────────────────────────────
    def correct_observation(self, obs_ref: Any, values: dict[str, Any]) -> dict[str, Any]:
        obs = self.get_observation(obs_ref)
        if obs is None:
            raise PatrolNotFound("观测记录", obs_ref)
        changes_in = values.get("字段变更") or {}
        if not changes_in:
            field = values.get("字段") or values.get("更正字段")
            if field:
                changes_in = {field: values.get("新值", values.get("更正后值"))}
        reason = values.get("原因") or values.get("更正说明") or "数据更正"
        operator = str(values.get("更正人") or values.get("操作人") or "数据员").strip()

        def work(docs: list[dict[str, Any]]) -> dict[str, Any]:
            doc = self._find_doc(docs, "patrol_observation", obs["观测编号"], ("观测编号",))
            assert doc is not None
            started = any(
                w.get("地块编号") == doc.get("地块编号")
                and (w.get("状态") or w.get("status")) == "已开工"
                for w in self._kind_docs(docs, "patrol_work_start")) or any(
                i.get("关联采收批次")
                for s in self._kind_docs(docs, "patrol_sheet")
                for i in s.get("items", []) if i.get("地块编号") == doc.get("地块编号"))
            changes = []
            for field, new_value in changes_in.items():
                old_value = doc.get(field, "")
                changes.append({"字段": field, "旧值": old_value, "新值": new_value})
                doc[field] = str(new_value) if new_value is not None else ""
                doc["数据版本"] = f"{doc.get('数据版本', 'V1.0')}+更正{_now()[:10]}"
            corr_no = _code("DCORR", docs, "更正编号")
            correction = {
                "id": self._next_id(docs), "kind": "patrol_data_correction",
                "status": "已记录", "pending": False, "abnormal": started,
                "登记编号": corr_no, "更正编号": corr_no,
                "观测编号": doc["观测编号"], "轮次编号": doc.get("轮次编号"),
                "地块编号": doc.get("地块编号"), "地块名称": doc.get("地块名称"),
                "字段变更": changes, "原因": reason, "更正人": operator,
                "更正时间": _now(), "采收已开始": bool(started),
                "说明": "更正只更新当前观测；验收回执中的核对快照保持核对当时实际值不变",
            }
            docs.append(correction)
            self._append_event(
                docs, "观测数据更正",
                f"{doc['观测编号']} 更正 {len(changes)} 个字段（{reason}）；"
                f"采收{'已' if started else '未'}开始，回执快照不受影响", operator)
            return {"ok": True, "correction": correction, "observation": doc,
                    "快照说明": "已出具回执的核对快照不会被本次更正改写，可通过 verified-values 追溯当时实际值"}

        return self._mutate(work)

    def list_data_corrections(self, obs_ref: str | None = None) -> list[dict[str, Any]]:
        rows = self._kind_docs(self._docs(), "patrol_data_correction")
        if obs_ref:
            rows = [r for r in rows if r.get("观测编号") == obs_ref]
        return sorted(rows, key=lambda d: d.get("id", 0))

    def verified_values(self, sheet_ref: Any, plot_ref: Any) -> dict[str, Any]:
        sheet = self.get_sheet(sheet_ref)
        if sheet is None:
            raise PatrolNotFound("巡田验收汇单", sheet_ref)
        item = self._find_item(sheet, plot_ref)
        if item is None:
            raise PatrolNotFound("地块验收明细", plot_ref)
        receipt = self._find_doc(self._docs(), "patrol_receipt", item.get("回执编号"),
                                 ("回执编号",)) if item.get("回执编号") else None
        current_obs = [self.get_observation(no) for no in (item.get("观测编号列表") or [])]
        current_obs = [o for o in current_obs if o is not None]
        corrections = [c for c in self.list_data_corrections()
                       if c.get("地块编号") == item.get("地块编号")
                       or c.get("观测编号") in (item.get("观测编号列表") or [])]
        return {
            "ok": True,
            "汇单编号": sheet.get("汇单编号"), "轮次编号": sheet.get("轮次编号"),
            "地块编号": item.get("地块编号"), "地块名称": item.get("地块名称"),
            "回执编号": item.get("回执编号"),
            "核对人": item.get("核对人"), "核对时间": item.get("核对时间"),
            "核对当时实际值": (receipt or {}).get("核对快照") or item.get("核对快照"),
            "核对规则": MATURE_RULES,
            "当前观测值": [{k: o.get(k) for k in ("观测编号", "观测日期", "测量序号", "株高厘米",
                                            "叶片数", "根部直径厘米", "数据版本")} for o in current_obs],
            "数据更正记录": corrections,
            "追溯说明": "「核对当时实际值」来自验收回执快照，是核对瞬间的测量值；"
                        "「当前观测值」反映后续更正；采收开始后的更正会在更正记录中标注 采收已开始=true",
        }


# 模块级单例，路由与 HarvestService 共用
patrol_domain = PatrolDomain()


class PatrolAcceptanceService(BaseModuleService):
    """把巡田验收汇单接入通用资源路由 /api/patrol_acceptance。

    富工作流（批量确认、锁、争议、开工等）走 ``app.routers.patrol`` 的专用路由；
    这里仅提供与其他 18 个模块一致的列表/详情/登记/动作外壳，供共享工作台与导出使用。
    """

    MODULE = PATROL_MODULE
    ENTITY = "巡田验收汇单"
    LIST_FIELDS = ["汇单编号", "巡田日期", "轮次编号", "组名", "负责人", "状态"]
    # 日期字段在领域服务内兼容「观测日期/巡田日期」别名并提供默认值，
    # 因此通用登记外壳不设硬性必填，避免别名调用被路由层误拦。
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待核对", "部分通过", "核对通过", "已关闭"]
    ACTION_RULES = {"批量确认": "核对通过", "提交汇单": "待核对", "撤回汇单": "已关闭"}
    NEGATIVE_ACTIONS = ["撤回汇单"]

    def list_entries(self, *, filters: dict[str, str] | None = None, keyword: str | None = None,
                     status: str | None = None, page: int = 1, size: int = 20):
        rows = patrol_domain.list_sheets()
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS and expected:
                rows = [r for r in rows if expected.casefold() in str(r.get(field, "")).casefold()]
        if keyword and self.LIST_FIELDS:
            kw = keyword.casefold()
            rows = [r for r in rows
                    if any(kw in str(r.get(f, "")).casefold() for f in self.LIST_FIELDS)]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        page_rows = rows[start:start + size]
        # 列表行附带地块/回执摘要，方便工作台表格展示
        for row in page_rows:
            row["地块数"] = len(row.get("items", []))
            row["已回执数"] = sum(1 for i in row.get("items", []) if i.get("回执编号"))
        return page_rows, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        if isinstance(entry_id, int):
            for sheet in patrol_domain.list_sheets():
                if int(sheet.get("id", -1)) == entry_id:
                    return sheet
        return patrol_domain.get_sheet(entry_id)  # type: ignore[arg-type]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        if missing:
            return None, missing
        try:
            sheet = patrol_domain.create_sheet(values)
            return sheet, []
        except PatrolRuleError as exc:
            return None, [exc.message]

    def run_action(self, entry_id: int, action: str, remark: str | None = None):  # type: ignore[override]
        if action == "批量确认":
            try:
                result = patrol_domain.batch_confirm(entry_id, {
                    "核对人": remark or "工作台核对员"})
                sheet = patrol_domain.get_sheet(entry_id)
                return sheet, result.get("message", "批量确认完成") if result.get("ok") \
                    else result.get("message", "批量确认存在错误地块")
            except PatrolNotFound as exc:
                return None, exc.message
        return super().run_action(entry_id, action)
