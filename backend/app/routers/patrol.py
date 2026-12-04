"""巡田验收汇单专用接口。

所有工作流端点统一返回 JSON 字典；业务规则失败（锁冲突、超范围、轮次不符、
争议未裁定、幂等冲突等）沿用平台约定：HTTP 200 + ``ok: false`` + 稳定 ``code``
与可读 ``message``；资源不存在返回 404。

路由必须先于通用资源路由注册，否则 ``/api/patrol/...`` 会被
``/api/{module}/{entry_id}``（entry_id 为 int）抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from app.services.patrol import PatrolNotFound, PatrolRuleError, patrol_domain

router = APIRouter(prefix="/api/patrol", tags=["巡田验收汇单"])


def _not_found(exc: PatrolNotFound) -> HTTPException:
    return HTTPException(status_code=404, detail=exc.message)


@router.get("")
def patrol_index() -> dict[str, Any]:
    """巡田验收工作流总览。"""
    return patrol_domain.overview()


@router.get("/overview")
def patrol_overview() -> dict[str, Any]:
    return patrol_domain.overview()


# ── 地块 / 轮次 / 观测 / 样片 / 批准范围 ─────────────────────────────────
@router.get("/plots")
def list_plots() -> dict[str, Any]:
    return {"ok": True, "items": patrol_domain.list_plots(),
            "total": len(patrol_domain.list_plots())}


@router.post("/plots")
def create_plot(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        plot = patrol_domain.create_plot(payload)
        return {"ok": True, "message": f"巡田地块 {plot['地块名称']} 已登记", "entry": plot}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.get("/rounds")
def list_rounds() -> dict[str, Any]:
    rows = patrol_domain.list_rounds()
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/rounds")
def create_round(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.create_round(payload)
        return {"ok": True, "message": f"巡田轮次 {row['轮次编号']} 已登记", "entry": row}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.get("/observations")
def list_observations(request: Request,
                      plot: str | None = Query(default=None)) -> dict[str, Any]:
    # 同时兼容 ?date= 和 ?观测日期= 两种调用习惯
    query = request.query_params
    date = query.get("date") or query.get("观测日期")
    round_no = query.get("轮次编号") or query.get("round_no")
    rows = patrol_domain.list_observations(plot=plot, date=date, round_no=round_no)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/observations")
def create_observation(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.create_observation(payload)
        return {"ok": True, "message": f"观测 {row['观测编号']} 已登记", "entry": row}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.get("/samples")
def list_samples() -> dict[str, Any]:
    rows = patrol_domain.list_samples()
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/samples")
def create_sample(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.create_sample(payload)
        return {"ok": True, "message": f"样片 {row['样片编号']} 已登记", "entry": row}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.post("/samples/{sample_no}/recheck")
def recheck_sample(sample_no: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.recheck_sample(sample_no, payload)
        return {"ok": True, "message": f"样片 {sample_no} 补核已记录", "entry": row}
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.get("/approvals")
def list_approvals() -> dict[str, Any]:
    rows = patrol_domain.list_approvals()
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/approvals")
def create_approval(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.create_approval(payload)
        return {"ok": True, "message": f"批准范围 {row['批准编号']} 已发布", "entry": row}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


# ── 样片归属更正 ─────────────────────────────────────────────────────────
@router.get("/corrections")
def list_corrections() -> dict[str, Any]:
    rows = patrol_domain.list_corrections()
    return {"ok": True, "items": rows, "total": len(rows)}


# 语义别名：/api/patrol/sample-corrections
@router.get("/sample-corrections")
def list_sample_corrections() -> dict[str, Any]:
    rows = patrol_domain.list_corrections(correction_type="样片归属更正")
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/corrections")
def create_correction(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.create_attribution_correction(payload)
        return {"ok": True, "message": f"归属更正 {row['更正编号']} 已提交，状态：更正中", "entry": row}
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.post("/sample-corrections")
def create_sample_correction(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return create_correction(payload)


@router.post("/corrections/{correction_no}/resolve")
def resolve_correction(correction_no: str,
                      payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.resolve_attribution_correction(correction_no, payload)
        return {"ok": True, "message": f"更正 {correction_no} 已裁定：{row.get('裁定结果')}", "entry": row}
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


# ── 汇单 ───────────────────────────────────────────────────────────────
@router.get("/sheets")
def list_sheets() -> dict[str, Any]:
    rows = patrol_domain.list_sheets()
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/sheets")
def create_sheet(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        sheet = patrol_domain.create_sheet(payload)
        reused = bool(sheet.get("_reused"))
        return {"ok": True, "reused": reused,
                "message": f"汇单 {sheet['汇单编号']} 已组卷，含 {len(sheet.get('items', []))} 个地块"
                           + ("（已存在，直接返回）" if reused else ""),
                "entry": sheet}
    except PatrolRuleError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}


@router.get("/sheets/{sheet_ref}")
def get_sheet(sheet_ref: str) -> dict[str, Any]:
    sheet = patrol_domain.get_sheet(sheet_ref)
    if sheet is None:
        raise HTTPException(status_code=404, detail=f"巡田验收汇单 {sheet_ref} 不存在")
    return {"ok": True, "entry": sheet}


@router.post("/sheets/{sheet_ref}/batch-confirm")
def batch_confirm_sheet(sheet_ref: str,
                        payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.batch_confirm(sheet_ref, payload)
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.post("/sheets/{sheet_ref}/items/{plot_ref}/confirm")
def confirm_item(sheet_ref: str, plot_ref: str,
                 payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return patrol_domain.confirm_item(
        sheet_ref, plot_ref,
        operator=str(payload.get("核对人") or payload.get("operator") or "核对员"),
        lock_token=payload.get("lock_token") or payload.get("令牌"),
        idempotency_key=payload.get("幂等键") or payload.get("idempotency_key"),
        observation_nos=payload.get("观测编号") or payload.get("观测编号列表"),
        allow_dispute=bool(payload.get("允许带争议核对", False)))


# 按观测日期 + 地块（+ 轮次）的直接批量确认入口
@router.post("/batch-confirm")
def batch_confirm_by_date(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return patrol_domain.batch_confirm_by_date(payload)


@router.post("/confirm")
def confirm_by_ref(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return patrol_domain.confirm_item(
        payload.get("汇单编号") or payload.get("sheet") or payload.get("sheet_ref"),
        payload.get("地块编号") or payload.get("plot"),
        operator=str(payload.get("核对人") or payload.get("operator") or "核对员"),
        lock_token=payload.get("lock_token") or payload.get("令牌"),
        idempotency_key=payload.get("幂等键") or payload.get("idempotency_key"),
        observation_nos=payload.get("观测编号") or payload.get("观测编号列表"),
        allow_dispute=bool(payload.get("允许带争议核对", False)))


# ── 回执 ─────────────────────────────────────────────────────────────────
@router.get("/receipts")
def list_receipts(sheet: str | None = Query(default=None),
                  plot: str | None = Query(default=None)) -> dict[str, Any]:
    docs = patrol_domain._docs()  # noqa: SLF001 - 只读聚合
    rows = [d for d in patrol_domain._kind_docs(docs, "patrol_receipt")]  # noqa: SLF001
    if sheet:
        rows = [r for r in rows if r.get("汇单编号") == sheet]
    if plot:
        plot_doc = patrol_domain.resolve_plot(plot)
        code = (plot_doc or {}).get("地块编号", plot)
        rows = [r for r in rows if r.get("地块编号") == code or r.get("地块名称") == plot]
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/receipts/{receipt_no}")
def get_receipt(receipt_no: str) -> dict[str, Any]:
    receipt = patrol_domain._find_doc(patrol_domain._docs(), "patrol_receipt",  # noqa: SLF001
                                      receipt_no, ("回执编号", "登记编号"))
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"验收回执 {receipt_no} 不存在")
    return {"ok": True, "entry": receipt}


# ── 凭据独占锁 ───────────────────────────────────────────────────────────
@router.post("/credentials/{credential_key}/claim")
def claim_credential(credential_key: str,
                     payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.claim_credential(
            credential_key, str(payload.get("持有人") or payload.get("holder") or ""))
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.post("/credentials/{credential_key}/release")
def release_credential(credential_key: str,
                       payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.release_credential(
            credential_key, str(payload.get("token") or payload.get("令牌") or ""),
            payload.get("持有人"))
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


# ── 开工申请 / 放行 ──────────────────────────────────────────────────────
@router.get("/work-starts")
def list_work_starts() -> dict[str, Any]:
    rows = patrol_domain.list_work_starts()
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/work-starts")
def apply_work_start(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.apply_work_start(payload)
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.post("/work-starts/{ws_no}/approve")
def approve_work_start(ws_no: str,
                       payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.approve_work_start(ws_no, payload)
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


# 采收人员的「放行」一步接口（申请 + 批准，内含批准范围校验）
@router.post("/release")
def release_plot(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return patrol_domain.release_plot(payload)
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


# 别名：开工申请单
@router.post("/start-applications")
def start_application(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return apply_work_start(payload)


# ── 数据更正与核对快照追溯 ───────────────────────────────────────────────
@router.get("/data-corrections")
def list_data_corrections(obs: str | None = Query(default=None)) -> dict[str, Any]:
    rows = patrol_domain.list_data_corrections(obs)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/data-corrections")
def create_data_correction(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        obs_ref = payload.get("观测编号") or payload.get("obs")
        row = patrol_domain.correct_observation(obs_ref, payload)
        return {"ok": True, "message": "数据更正已记录，核对快照保持不变", "entry": row}
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.post("/observations/{obs_no}/corrections")
def correct_observation(obs_no: str,
                        payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        row = patrol_domain.correct_observation(obs_no, payload)
        return {"ok": True, "message": "观测更正已记录，回执快照不受影响", "entry": row}
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.get("/verified-values")
def verified_values(sheet: str = Query(...), plot: str = Query(...)) -> dict[str, Any]:
    try:
        return patrol_domain.verified_values(sheet, plot)
    except PatrolNotFound as exc:
        raise _not_found(exc) from exc


@router.get("/events")
def list_events(sheet: str | None = Query(default=None)) -> dict[str, Any]:
    rows = patrol_domain.list_events(sheet)
    return {"ok": True, "items": rows, "total": len(rows)}
