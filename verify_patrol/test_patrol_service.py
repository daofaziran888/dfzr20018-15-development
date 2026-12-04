"""巡田验收汇单核心规则的服务层测试（直接驱动 PatrolDomain，含真实 SQLite 并发）。

运行：/workspace/backend/.venv/bin/pytest /workspace/verify_patrol -q
"""
from __future__ import annotations

import threading

import pytest

from app.services.patrol import PatrolRuleError, patrol_domain as d


def _build_group(tag: str, *, east_pass: bool = True):
    """构造一组完整的东/南/西场景并返回 (sheet_no, codes)。"""
    round_no = f"PTR-TEST-{tag}"
    d.create_round({"轮次编号": round_no, "巡田日期": "2026-12-04", "轮次名称": f"测试轮{tag}"})
    codes = {}
    for key, name in [("E", f"东地{tag}"), ("S", f"南地{tag}"), ("W", f"西地{tag}")]:
        code = f"PTL-T-{tag}-{key}"
        codes[key] = code
        d.create_plot({"地块编号": code, "地块名称": name, "负责人": "测试员"})
    d.create_observation({"观测编号": f"OBS-{tag}-E1", "轮次编号": round_no,
                          "观测日期": "2026-12-04", "地块编号": codes["E"],
                          "测量序号": 1, "株高厘米": "52" if east_pass else "30", "叶片数": "25"})
    d.create_observation({"观测编号": f"OBS-{tag}-E2", "轮次编号": round_no,
                          "观测日期": "2026-12-04", "地块编号": codes["E"],
                          "测量序号": 2, "株高厘米": "54", "叶片数": "27"})
    d.create_observation({"观测编号": f"OBS-{tag}-S1", "轮次编号": round_no,
                          "观测日期": "2026-12-04", "地块编号": codes["S"],
                          "测量序号": 1, "株高厘米": "60", "叶片数": "33"})
    d.create_observation({"观测编号": f"OBS-{tag}-W1", "轮次编号": round_no,
                          "观测日期": "2026-12-04", "地块编号": codes["W"],
                          "测量序号": 1, "株高厘米": "48", "叶片数": "22"})
    d.create_approval({"批准编号": f"APV-TEST-{tag}", "生效轮次编号": round_no,
                       "批准地块编号列表": [codes["E"], codes["S"]], "批准人": "负责人"})
    sheet = d.create_sheet({"汇单编号": f"PAS-TEST-{tag}", "巡田日期": "2026-12-04",
                            "轮次编号": round_no,
                            "地块编号列表": [codes["E"], codes["S"], codes["W"]],
                            "批准范围编号": f"APV-TEST-{tag}"})
    return sheet["汇单编号"], codes, round_no


def test_seed_story_present():
    ov = d.overview()
    assert ov["汇单总数"] >= 2
    assert ov["争议更正中"] >= 1
    sheet = d.get_sheet("PAS-20261204-R1")
    assert sheet is not None
    east = next(i for i in sheet["items"] if i["地块编号"] == "PTL-PLOT-DONG")
    assert east["观测编号列表"] == ["GROW-DONG-20261204-R1-S1", "GROW-DONG-20261204-R1-S2"]
    old = d.get_observation("GROW-DONG-20261127-R1")
    assert old["轮次编号"] == "PTR-20261127-R1"


def test_round_mismatch_blocks_last_week_substitution():
    sheet_no, codes, _ = _build_group("RND")
    result = d.confirm_item(sheet_no, codes["E"], operator="核对员")
    assert result["ok"] is True
    # 南地尚未核对，却传入上周（PTR-20261127-R1）的测量 → 轮次不符，拒绝顶替
    bad = d.confirm_item(sheet_no, codes["S"], operator="核对员",
                         observation_nos=["GROW-DONG-20261127-R1"])
    assert bad["ok"] is False and bad["code"] == "ROUND_MISMATCH"
    # 本周本轮的合法测量可以正常核对
    ok_s = d.confirm_item(sheet_no, codes["S"], operator="核对员",
                          idempotency_key="rnd-s-1")
    assert ok_s["ok"] is True


def test_maturity_failure_persists_error_and_can_retry_after_fix():
    sheet_no, codes, _ = _build_group("MAT", east_pass=False)
    bad = d.confirm_item(sheet_no, codes["E"], operator="核对员",
                         idempotency_key="mat-e-1")
    assert bad["ok"] is False and bad["code"] == "MATURITY_NOT_MET"
    # 更正测量值后重试成功
    d.correct_observation("OBS-MAT-E1",
                          {"字段变更": {"株高厘米": "52"}, "原因": "复测更正", "更正人": "员"})
    ok = d.confirm_item(sheet_no, codes["E"], operator="核对员",
                        idempotency_key="mat-e-2")
    assert ok["ok"] is True and ok["receipt"]["回执编号"]


def test_credential_lock_mutual_exclusion():
    sheet_no, codes, _ = _build_group("LCK")
    sheet = d.get_sheet(sheet_no)
    east_item = next(i for i in sheet["items"] if i["地块编号"] == codes["E"])
    cred_no = east_item["凭据编号"]
    a = d.claim_credential(cred_no, "人员甲")
    assert a["ok"] and a["token"]
    b = d.claim_credential(cred_no, "人员乙")
    assert b["ok"] is False and b["code"] == "CREDENTIAL_LOCKED"
    # 持锁人带令牌可以完成核对
    done = d.confirm_item(sheet_no, codes["E"], operator="人员甲", lock_token=a["token"])
    assert done["ok"] is True
    # 另一人再核对同一地块 → 已回执冲突，不产生第二份
    other = d.confirm_item(sheet_no, codes["E"], operator="人员乙")
    assert other["ok"] is False and other["code"] == "ITEM_ALREADY_ACCEPTED"
    receipts = [r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                if r.get("汇单编号") == sheet_no and r.get("地块编号") == codes["E"]]
    assert len(receipts) == 1


def test_concurrent_confirm_exactly_one_receipt():
    sheet_no, codes, _ = _build_group("RACE")
    barrier = threading.Barrier(2)
    outcomes: list[dict] = []

    def worker(operator: str) -> None:
        barrier.wait()
        outcomes.append(d.confirm_item(sheet_no, codes["E"], operator=operator,
                                       idempotency_key=f"race-{operator}"))

    t1 = threading.Thread(target=worker, args=("竞甲",))
    t2 = threading.Thread(target=worker, args=("竞乙",))
    t1.start(); t2.start(); t1.join(); t2.join()
    assert sorted(o["ok"] for o in outcomes) == [False, True]
    receipts = [r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                if r.get("汇单编号") == sheet_no and r.get("地块编号") == codes["E"]]
    assert len(receipts) == 1


def test_batch_partial_failure_and_retry_idempotency():
    sheet_no, codes, _ = _build_group("BAT")
    # 给西地样片挂一个在途归属更正（阻塞西地）
    sample = d.create_sample({"样片编号": "SMP-BAT-W", "登记地块编号": codes["W"],
                              "关联观测编号": "OBS-BAT-W1"})
    target = d.create_plot({"地块编号": f"PTL-T-BAT-X", "地块名称": "异地BAT"})
    corr = d.create_attribution_correction({
        "样片编号": sample["样片编号"], "提出人": "西地员",
        "原归属地块编号": codes["W"], "主张归属地块编号": target["地块编号"],
        "更正说明": "样片可能来自异地"})
    body = {"核对人": "批量员", "幂等键": "BATCH-BAT-1"}
    batch1 = d.batch_confirm(sheet_no, body)
    by_plot = {r["地块编号"]: r for r in batch1["results"]}
    assert by_plot[codes["E"]]["ok"] and by_plot[codes["S"]]["ok"]
    assert by_plot[codes["W"]]["ok"] is False
    assert by_plot[codes["W"]]["code"] == "SAMPLE_DISPUTE_OPEN"
    assert batch1["failed_count"] == 1 and batch1["success_count"] == 2
    receipt_count_1 = len([r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                           if r.get("汇单编号") == sheet_no])
    # 原批次重试：成功地块全部重放，回执不增加；西地仍失败
    batch2 = d.batch_confirm(sheet_no, body)
    by_plot2 = {r["地块编号"]: r for r in batch2["results"]}
    assert all(r.get("replayed") for r in batch2["results"] if r["ok"]
               and r["地块编号"] != codes["W"])
    receipt_count_2 = len([r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                           if r.get("汇单编号") == sheet_no])
    assert receipt_count_1 == receipt_count_2 == 2
    # 裁定维持西地 → 西地可继续改并成功；再重试原批次全部重放
    d.resolve_attribution_correction(corr["更正编号"],
                                      {"裁定结果": "维持原归属", "裁定人": "负责人"})
    batch3 = d.batch_confirm(sheet_no, body)
    assert batch3["failed_count"] == 0
    receipt_count_3 = len([r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                           if r.get("汇单编号") == sheet_no])
    assert receipt_count_3 == 3


def test_scope_gate_and_work_start_dispute_scope():
    sheet_no, codes, _ = _build_group("SCOPE")
    d.confirm_item(sheet_no, codes["E"], operator="员", idempotency_key="scope-e")
    d.confirm_item(sheet_no, codes["S"], operator="员", idempotency_key="scope-s")
    # E 在批准范围 → 开工成功，核对范围含观测
    ws = d.apply_work_start({"汇单编号": sheet_no, "地块编号": codes["E"], "申请人": "队长"})
    assert ws["ok"] and ws["核对范围"]["无争议观测"]
    # W 未核对且不在范围 → NOT_ACCEPTED 先拦
    ws_w = d.apply_work_start({"汇单编号": sheet_no, "地块编号": codes["W"], "申请人": "队长"})
    assert ws_w["ok"] is False
    # 用仅含 E 的窄批准，S 已回执但越界 → SCOPE_EXCEEDED
    d.create_approval({"批准编号": "APV-SCOPE-NARROW", "生效轮次编号": "PTR-TEST-SCOPE",
                        "批准地块编号列表": [codes["E"]], "批准人": "负责人"})
    ws_s = d.apply_work_start({"汇单编号": sheet_no, "地块编号": codes["S"], "申请人": "队长",
                               "批准范围编号": "APV-SCOPE-NARROW"})
    assert ws_s["ok"] is False and ws_s["code"] == "SCOPE_EXCEEDED"


def test_snapshot_immutable_after_post_harvest_correction():
    sheet_no, codes, _ = _build_group("SNAP")
    ok = d.confirm_item(sheet_no, codes["E"], operator="核对员", idempotency_key="snap-e")
    receipt_no = ok["receipt"]["回执编号"]
    d.apply_work_start({"汇单编号": sheet_no, "地块编号": codes["E"], "申请人": "队长"})
    d.approve_work_start(d.list_work_starts()[-1]["开工编号"], {"批准人": "负责人"})
    d.bind_harvest(sheet_no, codes["E"], "HARV-TEST-SNAP")
    d.correct_observation("OBS-SNAP-E1",
                          {"字段变更": {"株高厘米": "99"}, "原因": "采收后更正", "更正人": "员"})
    vv = d.verified_values(sheet_no, codes["E"])
    assert vv["核对当时实际值"]["OBS-SNAP-E1"]["株高厘米"] == "52"
    assert next(o for o in vv["当前观测值"] if o["观测编号"] == "OBS-SNAP-E1")["株高厘米"] == "99"
    assert vv["数据更正记录"][-1]["采收已开始"] is True
    stored = next(r for r in d._kind_docs(d._docs(), "patrol_receipt")  # noqa: SLF001
                  if r["回执编号"] == receipt_no)
    assert stored["核对快照"]["OBS-SNAP-E1"]["株高厘米"] == "52"


def test_harvest_validation_gate():
    sheet_no, codes, _ = _build_group("HARV")
    # 未核对地块关联汇单采收 → 错误
    errs = d.validate_harvest_registration(
        {"关联巡田验收汇单": sheet_no, "关联地块": codes["W"]})
    assert any("尚未通过本轮成熟核对" in e for e in errs)
    d.confirm_item(sheet_no, codes["E"], operator="员", idempotency_key="harv-e")
    assert d.validate_harvest_registration(
        {"关联巡田验收汇单": sheet_no, "关联地块": codes["E"]}) == []
    # 巡田地块不关联汇单 → 必须关联
    errs2 = d.validate_harvest_registration({"关联地块": codes["E"]})
    assert any("巡田验收汇单" in e for e in errs2)
    # 不存在的汇单
    errs3 = d.validate_harvest_registration(
        {"关联巡田验收汇单": "PAS-NOPE", "关联地块": codes["E"]})
    assert errs3 and "不存在" in errs3[0]
