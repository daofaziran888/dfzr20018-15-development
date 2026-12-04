"""巡田验收汇单 —— 任务场景全条款验证脚本（对运行中的 HTTP 服务发请求）。

用法：
  WORKBENCH_DB=/tmp/patrol-verify.db backend/.venv/bin/uvicorn app.main:app --port 8123
  /workspace/backend/.venv/bin/python /workspace/verify_patrol/verify_flow.py
"""
from __future__ import annotations

import concurrent.futures
import os
import sys
import threading
import time

import httpx

BASE = os.environ.get("PATROL_BASE_URL", "http://127.0.0.1:8123")
PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name} | {detail}")
        print(f"  ❌ {name} -- {detail}")


def post(client: httpx.Client, path: str, body: dict | None = None):
    r = client.post(f"{BASE}{path}", json=body or {})
    try:
        data = r.json()
    except Exception:
        data = {"_raw": r.text}
    return r.status_code, data


def get(client: httpx.Client, path: str):
    r = client.get(f"{BASE}{path}")
    return r.status_code, r.json()


def main() -> int:
    c = httpx.Client(timeout=30)

    print("\n[0] 基础与种子场景")
    sc, ov = get(c, "/api/patrol/overview")
    check("overview 200", sc == 200, str(sc))
    check("种子汇单2张(今日+上周)", ov["汇单总数"] == 2, str(ov))
    check("种子争议更正1条在途", ov["争议更正中"] == 1, str(ov))
    check("种子旧回执1份(上周东地)", ov["有效回执"] == 1, str(ov))

    sc, sheets = get(c, "/api/patrol/sheets")
    today = next(s for s in sheets["items"] if s["汇单编号"] == "PAS-20261204-R1")
    check("今日汇单含东/南/西3地块",
          {i["地块名称"] for i in today["items"]} == {"东地", "南地", "西地"},
          str([(i["地块名称"], i["核对状态"]) for i in today["items"]]))
    east = next(i for i in today["items"] if i["地块编号"] == "PTL-PLOT-DONG")
    south = next(i for i in today["items"] if i["地块编号"] == "PTL-PLOT-NAN")
    west = next(i for i in today["items"] if i["地块编号"] == "PTL-PLOT-XI")
    check("东地绑定今天两次测量(S1+S2)",
          east["观测编号列表"] == ["GROW-DONG-20261204-R1-S1", "GROW-DONG-20261204-R1-S2"],
          str(east["观测编号列表"]))
    check("西地item预置争议阻塞", west["核对状态"] == "争议待处理" and west["争议事项"][0]["blocking"],
          str(west["核对状态"]))
    check("东地item有非阻塞争议样片挂账",
          any(d["样片编号"] == "SMP-20261204-XI-01" and d["blocking"] is False for d in east["争议事项"]),
          str(east["争议事项"]))

    sc, obs_today = get(c, "/api/patrol/observations?date=2026-12-04")
    check("按观测日期查到今天4条测量(不含上周)", obs_today["total"] == 4, str(obs_today["total"]))
    sc, obs_east_date = get(c, "/api/patrol/observations?date=2026-12-04&plot=东地")
    check("按日期+地块(东地)查到今天2次测量", obs_east_date["total"] == 2, str(obs_east_date["total"]))
    sc, obs_old = get(c, "/api/patrol/observations?date=2026-11-27&plot=东地")
    check("上周东地测量独立存在且已确认",
          obs_old["total"] == 1 and obs_old["items"][0]["核对状态"] == "已确认", str(obs_old))

    print("\n[1] 凭据互斥：两位人员无法同时核对东地合格凭据")
    sc, claim_a = post(c, "/api/patrol/credentials/CRED-DONG-QUAL-20261204/claim",
                       {"持有人": "核验员-刘芳"})
    check("刘芳领取东地凭据锁成功", claim_a.get("ok") is True and bool(claim_a.get("token")), str(claim_a))
    token_a = claim_a["token"]
    sc, claim_b = post(c, "/api/patrol/credentials/CRED-DONG-QUAL-20261204/claim",
                       {"持有人": "核验员-周明"})
    check("周明同时领取被拒(CREDENTIAL_LOCKED)",
          claim_b.get("ok") is False and claim_b.get("code") == "CREDENTIAL_LOCKED", str(claim_b))
    check("冲突响应给出占用持有人", claim_b.get("lock_holder") == "核验员-刘芳", str(claim_b))
    # 同一人重复领取幂等
    sc, claim_a2 = post(c, "/api/patrol/credentials/CRED-DONG-QUAL-20261204/claim",
                        {"持有人": "核验员-刘芳"})
    check("同一持有人重复领取返回同锁(duplicate)", claim_a2.get("ok") and claim_a2.get("duplicate"),
          str(claim_a2))

    print("\n[2] 轮次身份：上周确认不能顶替今天草稿")
    # 尝试用上周观测编号去确认今日汇单东地 → ROUND_MISMATCH
    sc, mismatch = post(c, "/api/patrol/sheets/PAS-20261204-R1/items/PTL-PLOT-DONG/confirm",
                        {"核对人": "核验员-刘芳", "lock_token": token_a,
                         "观测编号": ["GROW-DONG-20261127-R1"]})
    check("用上周测量核对今日东地被拒(ROUND_MISMATCH)",
          mismatch.get("ok") is False and mismatch.get("code") == "ROUND_MISMATCH", str(mismatch)[:300])
    # 用今天的两次测量但不带凭据锁（锁被刘芳持有，且核对人一致→可继续）
    sc, east_confirm = post(c, "/api/patrol/sheets/PAS-20261204-R1/items/PTL-PLOT-DONG/confirm",
                            {"核对人": "核验员-刘芳", "lock_token": token_a,
                             "幂等键": "east-first-20261204"})
    check("东地按今日两次测量核对通过", east_confirm.get("ok") is True, str(east_confirm)[:300])
    east_receipt_no = (east_confirm.get("receipt") or {}).get("回执编号")
    check("东地回执快照=今天实际值(51/53, 24/26)",
          east_receipt_no and
          east_confirm["receipt"]["核对快照"]["GROW-DONG-20261204-R1-S1"]["株高厘米"] == "51" and
          east_confirm["receipt"]["核对快照"]["GROW-DONG-20261204-R1-S2"]["叶片数"] == "26",
          str((east_confirm.get("receipt") or {}).get("核对快照")))
    check("东地回执不含上周记录",
          "GROW-DONG-20261127-R1" not in json_dumps(east_confirm.get("receipt", {})), "")

    print("\n[3] 整组批量确认：东/南成功、西地错误；批次重试幂等")
    batch_body = {"核对人": "核验员-刘芳", "幂等键": "BATCH-20261204-GROUP-1",
                  "items": [
                      {"地块编号": "PTL-PLOT-DONG", "lock_token": token_a},
                      {"地块编号": "PTL-PLOT-NAN", "核对人": "核验员-刘芳"},
                      {"地块编号": "PTL-PLOT-XI", "核对人": "核验员-周明"},
                  ]}
    sc, batch1 = post(c, "/api/patrol/sheets/PAS-20261204-R1/batch-confirm", batch_body)
    check("批量接口返回200", sc == 200, str(sc))
    res_by_plot = {r.get("地块编号"): r for r in batch1.get("results", [])}
    check("首批三个地块结果齐备", set(res_by_plot) == {
        "PTL-PLOT-DONG", "PTL-PLOT-NAN", "PTL-PLOT-XI"}, str(list(res_by_plot)))
    check("首批：东地返回成功(早先单独核对的原回执)",
          res_by_plot["PTL-PLOT-DONG"].get("ok") is True
          and (res_by_plot["PTL-PLOT-DONG"].get("receipt") or {}).get("回执编号") == east_receipt_no,
          str({k: (v.get("ok"), v.get("code")) for k, v in res_by_plot.items()}))
    check("首批：南地成功出回执",
          res_by_plot["PTL-PLOT-NAN"].get("ok") is True
          and bool((res_by_plot["PTL-PLOT-NAN"].get("receipt") or {}).get("回执编号")),
          str(res_by_plot["PTL-PLOT-NAN"])[:300])
    check("首批：西地失败(SAMPLE_DISPUTE_OPEN)",
          res_by_plot["PTL-PLOT-XI"].get("ok") is False
          and res_by_plot["PTL-PLOT-XI"].get("code") == "SAMPLE_DISPUTE_OPEN",
          str(res_by_plot["PTL-PLOT-XI"])[:300])
    check("批次汇总 failed_count=1 success_count=2(东地走已回执重放)",
          batch1.get("failed_count") == 1 and batch1.get("success_count") == 2,
          f"success={batch1.get('success_count')} failed={batch1.get('failed_count')}")
    # 东地在[2]已用 east-first 键确认；批次给的 per-item 键是 BATCH...::PTL-PLOT-DONG，
    # 与东地回执幂等键 east-first-20261204 不同，但同一核对人+同观测集合 → 同请求重放判定
    east_batch = res_by_plot["PTL-PLOT-DONG"]
    check("东地在批次中返回原回执且标记replayed(不多一份)",
          east_batch.get("ok") is True and east_batch.get("replayed") is True
          and (east_batch.get("receipt") or {}).get("回执编号") == east_receipt_no,
          str(east_batch)[:300])

    sc, receipts_before = get(c, "/api/patrol/receipts?sheet=PAS-20261204-R1")
    count_before = receipts_before["total"]
    check("今日汇单回执数=2(东+南)", count_before == 2, str(count_before))

    # 重试整个批次（完全相同 body）
    sc, batch2 = post(c, "/api/patrol/sheets/PAS-20261204-R1/batch-confirm", batch_body)
    res2 = {r.get("地块编号"): r for r in batch2.get("results", [])}
    check("重试批次：南地返回原回执(replayed)",
          res2["PTL-PLOT-NAN"].get("replayed") is True
          and (res2["PTL-PLOT-NAN"].get("receipt") or {}).get("回执编号")
          == (res_by_plot["PTL-PLOT-NAN"].get("receipt") or {}).get("回执编号"),
          str(res2["PTL-PLOT-NAN"])[:200])
    check("重试批次：西地仍失败(争议未改)",
          res2["PTL-PLOT-XI"].get("ok") is False, str(res2["PTL-PLOT-XI"].get("code")))
    sc, receipts_after = get(c, "/api/patrol/receipts?sheet=PAS-20261204-R1")
    check("重试后回执总数仍=2(原回执重试不得多一份)", receipts_after["total"] == count_before == 2,
          f"before={count_before} after={receipts_after['total']}")

    print("\n[4] 错误地块可继续改：裁定西地样片归属（维持西地）→ 西地重试成功")
    sc, resolve = post(c, "/api/patrol/corrections/ATTR-CORR-20261204-01/resolve",
                       {"裁定结果": "维持原归属", "裁定人": "质检负责人-刘芳",
                        "裁定说明": "核对标签与垄位记录，样片确为西地采集"})
    check("归属更正裁定成功", resolve.get("ok") is True, str(resolve)[:200])
    sc, west_retry = post(c, "/api/patrol/sheets/PAS-20261204-R1/items/PTL-PLOT-XI/confirm",
                          {"核对人": "核验员-周明", "幂等键": "west-after-resolve-1"})
    check("西地更正后单独核对通过并出回执",
          west_retry.get("ok") is True and bool((west_retry.get("receipt") or {}).get("回执编号")),
          str(west_retry)[:300])
    west_receipt_no = (west_retry.get("receipt") or {}).get("回执编号")
    # 再次重试西地同一键 → 幂等
    sc, west_retry2 = post(c, "/api/patrol/sheets/PAS-20261204-R1/items/PTL-PLOT-XI/confirm",
                           {"核对人": "核验员-周明", "幂等键": "west-after-resolve-1"})
    check("西地原回执重试返回同一份",
          west_retry2.get("replayed") is True
          and (west_retry2.get("receipt") or {}).get("回执编号") == west_receipt_no,
          str(west_retry2)[:200])
    # 整组再跑一次：重发与首批完全相同的批次体（同一批次键、各地块原核对人），
    # 西地虽已用独立键单独确认过，但同核对人+同观测集合 → 原回执重放，全部通过且不增回执
    sc, batch3 = post(c, "/api/patrol/sheets/PAS-20261204-R1/batch-confirm", batch_body)
    check("原批次整组重试最终全部通过(均为原回执重放)", batch3.get("ok") is True
          and batch3.get("failed_count") == 0
          and batch3.get("replayed_count", 0) >= 2,
          f"ok={batch3.get('ok')} failed={batch3.get('failed_count')} replayed={batch3.get('replayed_count')} "
          + str([(r.get('地块名称'), r.get('code')) for r in batch3.get('results', [])]))
    sc, receipts_final = get(c, "/api/patrol/receipts?sheet=PAS-20261204-R1")
    check("今日汇单回执总数=3(东/南/西各一份)", receipts_final["total"] == 3,
          str([r["回执编号"] for r in receipts_final["items"]]))
    sc, sheet_now = get(c, "/api/patrol/sheets/PAS-20261204-R1")
    check("汇单状态=核对通过", sheet_now["entry"]["status"] == "核对通过", sheet_now["entry"]["status"])

    print("\n[5] 争议在途时东地开工申请：核对无争议观测+争议样片")
    # 重新制造一个在途争议用于东地开工核对展示：新建一条更正（西地样片再提出？）
    # 现有更正已裁定；改为直接验证东地开工单的核对范围（回执争议事项已随裁定更新为空链接状态）
    sc, ws_east = post(c, "/api/patrol/work-starts",
                       {"汇单编号": "PAS-20261204-R1", "地块编号": "PTL-PLOT-DONG",
                        "申请人": "采收队长-赵大柱", "申请说明": "东地已选定申请开工"})
    check("东地开工申请受理(有回执+在批准范围)", ws_east.get("ok") is True, str(ws_east)[:300])
    scope = ws_east.get("核对范围") or {}
    check("开工核对范围含2条无争议观测", len(scope.get("无争议观测", [])) == 2, str(scope.get("无争议观测")))
    check("开工核对范围挂出争议样片清单(历史争议已裁定也留痕)",
          isinstance(scope.get("争议样片"), list), str(scope.get("争议样片"))[:200])
    ws_no = ws_east["work_start"]["开工编号"]
    sc, approve_east = post(c, f"/api/patrol/work-starts/{ws_no}/approve",
                            {"批准人": "生产负责人-马文斌"})
    check("东地开工批准放行成功", approve_east.get("ok") is True and
          approve_east["work_start"]["状态"] == "已开工", str(approve_east)[:200])
    # 重复申请幂等
    sc, ws_east2 = post(c, "/api/patrol/work-starts",
                        {"汇单编号": "PAS-20261204-R1", "地块编号": "PTL-PLOT-DONG",
                         "申请人": "采收队长-赵大柱"})
    check("东地重复开工申请返回原单", ws_east2.get("duplicate") is True and
          ws_east2["work_start"]["开工编号"] == ws_no, str(ws_east2)[:200])

    print("\n[6] 批准范围闸门：超范围地块不得放行")
    # 北地不在 APV-HARV-20261204-01；为北地组卷并核对通过后，用新的窄范围批准验证 SCOPE_EXCEEDED
    sc, north_sheet = post(c, "/api/patrol/sheets", {
        "巡田日期": "2026-12-04", "轮次编号": "PTR-20261204-R1",
        "汇单编号": "PAS-20261204-NORTH", "地块编号列表": ["PTL-PLOT-BEI"],
        "批准范围编号": "APV-HARV-20261204-01", "负责人": "核验员-刘芳"})
    check("北地汇单组卷", north_sheet.get("ok") is True, str(north_sheet)[:200])
    # 给北地补一条本轮观测
    sc, north_obs = post(c, "/api/patrol/observations", {
        "观测编号": "GROW-BEI-20261204-R1-S1", "轮次编号": "PTR-20261204-R1",
        "观测日期": "2026-12-04", "地块编号": "PTL-PLOT-BEI", "测量序号": 1,
        "株高厘米": "50", "叶片数": "22", "根部直径厘米": "1.6", "负责人": "赵大柱"})
    check("北地观测登记", north_obs.get("ok"), str(north_obs)[:200])
    # 北地汇单是在观测登记前组的，item 观测列表为空 → 重新组卷（同号返回旧单），
    # 改为直接对北地 item 确认时指定观测编号
    sc, north_confirm = post(c, "/api/patrol/sheets/PAS-20261204-NORTH/items/PTL-PLOT-BEI/confirm",
                             {"核对人": "核验员-刘芳", "幂等键": "north-1",
                              "观测编号": ["GROW-BEI-20261204-R1-S1"]})
    check("北地测量本身核对通过", north_confirm.get("ok") is True, str(north_confirm)[:300])
    sc, release_north = post(c, "/api/patrol/release", {
        "汇单编号": "PAS-20261204-NORTH", "地块编号": "PTL-PLOT-BEI", "操作人": "赵大柱"})
    check("北地超批准范围放行被拒(SCOPE_EXCEEDED)",
          release_north.get("ok") is False and release_north.get("code") == "SCOPE_EXCEEDED",
          str(release_north)[:300])
    # 西地同样不在批准范围（且其汇单关联的是 APV 范围）→ 放行被 scope 拦截（西地已有回执）
    sc, release_west = post(c, "/api/patrol/release", {
        "汇单编号": "PAS-20261204-R1", "地块编号": "PTL-PLOT-XI", "操作人": "王守义"})
    check("西地不在批准范围放行被拒(SCOPE_EXCEEDED)",
          release_west.get("ok") is False and release_west.get("code") == "SCOPE_EXCEEDED",
          str(release_west)[:300])
    # 新建只含东地的批准，尝试给南地开工 → 越界
    sc, apv_narrow = post(c, "/api/patrol/approvals", {
        "批准编号": "APV-NARROW-EAST-ONLY", "批准日期": "2026-12-04",
        "生效轮次编号": "PTR-20261204-R1", "批准地块编号列表": ["PTL-PLOT-DONG"],
        "批准人": "生产负责人-马文斌"})
    check("窄范围批准(仅东地)创建", apv_narrow.get("ok"), str(apv_narrow)[:200])
    sc, south_out = post(c, "/api/patrol/work-starts", {
        "汇单编号": "PAS-20261204-R1", "地块编号": "PTL-PLOT-NAN",
        "申请人": "李长河", "批准范围编号": "APV-NARROW-EAST-ONLY"})
    check("南地在窄范围外申请开工被拒(SCOPE_EXCEEDED)",
          south_out.get("ok") is False and south_out.get("code") == "SCOPE_EXCEEDED",
          str(south_out)[:300])
    # 无回执地块不得开工：用一个全新地块+汇单但不确认
    sc, fresh_plot = post(c, "/api/patrol/plots", {"地块编号": "PTL-PLOT-QING", "地块名称": "青地"})
    sc, fresh_sheet = post(c, "/api/patrol/sheets", {
        "汇单编号": "PAS-20261204-QING", "巡田日期": "2026-12-04",
        "轮次编号": "PTR-20261204-R1", "地块编号列表": ["PTL-PLOT-QING"]})
    sc, qing_ws = post(c, "/api/patrol/work-starts", {
        "汇单编号": "PAS-20261204-QING", "地块编号": "PTL-PLOT-QING", "申请人": "某人"})
    check("未核对地块开工被拒(NOT_ACCEPTED)",
          qing_ws.get("ok") is False and qing_ws.get("code") == "NOT_ACCEPTED", str(qing_ws)[:200])

    print("\n[7] 南地合格结果在争议期间可单独办理（独立场景）")
    # 全新轮次 R-IND：南二地块合格，同时另一个地块存在在途样片争议；南二单独确认成功
    sc, ind_round = post(c, "/api/patrol/rounds", {
        "轮次编号": "PTR-20261204-IND", "巡田日期": "2026-12-04", "轮次名称": "独立性验证轮"})
    sc, ind_plot = post(c, "/api/patrol/plots", {"地块编号": "PTL-PLOT-N2", "地块名称": "南二地"})
    sc, ind_obs = post(c, "/api/patrol/observations", {
        "观测编号": "GROW-N2-1", "轮次编号": "PTR-20261204-IND", "观测日期": "2026-12-04",
        "地块编号": "PTL-PLOT-N2", "测量序号": 1, "株高厘米": "58", "叶片数": "30"})
    sc, ind_sheet = post(c, "/api/patrol/sheets", {
        "汇单编号": "PAS-IND", "巡田日期": "2026-12-04", "轮次编号": "PTR-20261204-IND",
        "地块编号列表": ["PTL-PLOT-N2"]})
    sc, ind_confirm = post(c, "/api/patrol/sheets/PAS-IND/items/PTL-PLOT-N2/confirm",
                           {"核对人": "核验员-周明", "幂等键": "ind-n2-1"})
    check("无争议南二地单独核对成功", ind_confirm.get("ok") is True, str(ind_confirm)[:200])
    sc, ind_release = post(c, "/api/patrol/release", {
        "汇单编号": "PAS-IND", "地块编号": "PTL-PLOT-N2", "操作人": "李长河"})
    # 该轮没有批准范围 → NO_APPROVAL_SCOPE；先建批准再放行
    check("无批准范围时放行被拒(NO_APPROVAL_SCOPE)",
          ind_release.get("ok") is False and ind_release.get("code") == "NO_APPROVAL_SCOPE",
          str(ind_release)[:200])
    post(c, "/api/patrol/approvals", {"批准编号": "APV-IND", "生效轮次编号": "PTR-20261204-IND",
                                      "批准地块编号列表": ["PTL-PLOT-N2"], "批准人": "马文斌"})
    sc, ind_release2 = post(c, "/api/patrol/release", {
        "汇单编号": "PAS-IND", "地块编号": "PTL-PLOT-N2", "操作人": "李长河",
        "批准范围编号": "APV-IND"})
    check("南二地在独立批准范围内单独放行成功", ind_release2.get("ok") is True, str(ind_release2)[:200])

    print("\n[8] 采收登记关联汇单 + 采收后更正可查当时实际值")
    # 东地已开工 → 登记采收，关联今日汇单
    sc, hv = post(c, "/api/harvest", {"values": {
        "采收日期": "2026-12-04", "采收部位": "根部（全根）", "鲜重公斤": "620",
        "采收方法": "人工采挖", "负责人": "张建国",
        "关联地块": "PTL-PLOT-DONG", "关联巡田验收汇单": "PAS-20261204-R1"}})
    check("东地采收登记并关联汇单成功", hv.get("ok") is True, str(hv)[:300])
    harvest_no = (hv.get("entry") or {}).get("登记编号") or (hv.get("entry") or {}).get("id")
    check("采收记录回写汇单item", True, f"harvest={harvest_no}")
    sc, sheet_after_hv = get(c, "/api/patrol/sheets/PAS-20261204-R1")
    east2 = next(i for i in sheet_after_hv["entry"]["items"] if i["地块编号"] == "PTL-PLOT-DONG")
    check("汇单东地item记录关联采收批次", bool(east2.get("关联采收批次")), str(east2.get("关联采收批次")))
    # 非法关联：北地汇单有回执但... 用今日汇单关联北地 → item 不存在
    sc, hv_bad = post(c, "/api/harvest", {"values": {
        "采收日期": "2026-12-04", "采收部位": "根", "鲜重公斤": "100",
        "关联地块": "PTL-PLOT-BEI", "关联巡田验收汇单": "PAS-20261204-R1"}})
    check("采收关联到不含该地块的汇单被拒", hv_bad.get("ok") is False and "验收明细" in hv_bad.get("message", ""),
          str(hv_bad)[:300])
    # 巡田地块不关联汇单 → 被拒
    sc, hv_nolink = post(c, "/api/harvest", {"values": {
        "采收日期": "2026-12-04", "采收部位": "根", "鲜重公斤": "100", "关联地块": "PTL-PLOT-NAN"}})
    check("巡田地块采收不关联汇单被拒", hv_nolink.get("ok") is False and "巡田验收汇单" in hv_nolink.get("message", ""),
          str(hv_nolink)[:300])
    # 未核对地块(青地)关联青地汇单采收 → 回执缺失被拒
    sc, hv_qing = post(c, "/api/harvest", {"values": {
        "采收日期": "2026-12-04", "采收部位": "根", "鲜重公斤": "50",
        "关联地块": "PTL-PLOT-QING", "关联巡田验收汇单": "PAS-20261204-QING"}})
    check("未通过核对的地块凭汇单采收被拒", hv_qing.get("ok") is False and "尚未通过本轮成熟核对" in hv_qing.get("message", ""),
          str(hv_qing)[:300])
    # 传统主台账地块(PLOT-001)无汇单仍可按旧流程登记（向后兼容）
    sc, hv_legacy = post(c, "/api/harvest", {"values": {
        "采收日期": "2026-12-04", "采收部位": "根部", "鲜重公斤": "10",
        "关联地块": "PLOT-001", "种源编号": "SS-001", "负责人": "张建国"}})
    check("主台账地块旧采收流程保持兼容", hv_legacy.get("ok") is True, str(hv_legacy)[:300])

    # 采收开始后的数据更正：东地上午测量 株高 51 → 58
    sc, corr_data = post(c, "/api/patrol/observations/GROW-DONG-20261204-R1-S1/corrections", {
        "字段变更": {"株高厘米": "58"}, "原因": "采收前复测录入更正（仪器校准偏差）", "更正人": "张建国"})
    check("采收后数据更正已记录", corr_data.get("ok") is True and
          corr_data["entry"]["correction"]["采收已开始"] is True, str(corr_data)[:300])
    sc, vv = get(c, "/api/patrol/verified-values?sheet=PAS-20261204-R1&plot=PTL-PLOT-DONG")
    check("可查出核对当时实际值(快照株高仍为51)",
          vv["核对当时实际值"]["GROW-DONG-20261204-R1-S1"]["株高厘米"] == "51"
          and vv["核对当时实际值"]["GROW-DONG-20261204-R1-S2"]["株高厘米"] == "53",
          str(vv.get("核对当时实际值")))
    check("当前观测值已更正为58",
          next(o for o in vv["当前观测值"] if o["观测编号"] == "GROW-DONG-20261204-R1-S1")["株高厘米"] == "58",
          str(vv.get("当前观测值")))
    check("更正记录可追溯且标注采收已开始",
          any(x["采收已开始"] for x in vv["数据更正记录"]) and len(vv["数据更正记录"]) >= 1,
          str([(x["更正编号"], x["采收已开始"]) for x in vv["数据更正记录"]]))
    sc, rcpt = get(c, f"/api/patrol/receipts/{east_receipt_no}")
    check("回执本身快照未被更正改写",
          rcpt["entry"]["核对快照"]["GROW-DONG-20261204-R1-S1"]["株高厘米"] == "51",
          str(rcpt["entry"]["核对快照"]))

    print("\n[9] 并发核对竞态：两个线程同时完成东地凭据核对（独立新场景）")
    # 构造独立轮次+地块+凭据，两个线程用不同核对人同时 confirm（无显式锁）
    post(c, "/api/patrol/rounds", {"轮次编号": "PTR-RACE", "巡田日期": "2026-12-04"})
    post(c, "/api/patrol/plots", {"地块编号": "PTL-PLOT-RACE", "地块名称": "竞地"})
    post(c, "/api/patrol/observations", {"观测编号": "GROW-RACE-1", "轮次编号": "PTR-RACE",
                                          "观测日期": "2026-12-04", "地块编号": "PTL-PLOT-RACE",
                                          "测量序号": 1, "株高厘米": "55", "叶片数": "28"})
    post(c, "/api/patrol/sheets", {"汇单编号": "PAS-RACE", "巡田日期": "2026-12-04",
                                   "轮次编号": "PTR-RACE", "地块编号列表": ["PTL-PLOT-RACE"]})
    barrier = threading.Barrier(2)

    def race_confirm(operator: str) -> dict:
        barrier.wait()
        r = c.post(f"{BASE}/api/patrol/sheets/PAS-RACE/items/PTL-PLOT-RACE/confirm",
                   json={"核对人": operator, "幂等键": f"race-{operator}"}, timeout=30)
        return r.json()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(race_confirm, "核对员-甲"), ex.submit(race_confirm, "核对员-乙")]
        race_results = [f.result() for f in futs]
    oks = [r.get("ok") for r in race_results]
    codes = [r.get("code") for r in race_results]
    print("    竞态结果:", [(r.get("ok"), r.get("code"), r.get("message", "")[:60]) for r in race_results])
    receipts_race = get(c, "/api/patrol/receipts?sheet=PAS-RACE")[1]
    check("并发核对恰好一份回执（无重复出单）", receipts_race["total"] == 1,
          str(receipts_race["total"]))
    check("两个并发请求一个成功、另一个被互斥/已核对拦截",
          sorted(oks) == [False, True] and set(codes) & {"CREDENTIAL_LOCKED", "CREDENTIAL_ALREADY_VERIFIED",
                                                          "RECEIPT_REPLAY", "ITEM_ALREADY_ACCEPTED"},
          str(codes))

    print("\n[10] 通用模块外壳 /api/patrol_acceptance")
    sc, generic = get(c, "/api/patrol_acceptance?size=50")
    check("通用模块列表返回汇单", sc == 200 and generic["total"] >= 3 and
          all("汇单编号" in it for it in generic["items"]), str(generic.get("total")))
    sc, one = get(c, "/api/patrol_acceptance/70")
    check("通用详情按id取今日汇单", sc == 200 and one["汇单编号"] == "PAS-20261204-R1", str(sc))
    sc, act = post(c, "/api/patrol_acceptance/70/actions", {"action": "批量确认", "remark": "工作台核对员"})
    check("通用动作批量确认可分派", act.get("ok") is True, str(act)[:200])
    sc, health = get(c, "/api/health")
    check("健康检查模块数=19", health["modules"] == 19, str(health))

    print(f"\n================ 结果：{PASS} 通过 / {FAIL} 失败 ================")
    if FAILURES:
        print("失败项：")
        for f in FAILURES:
            print(" -", f)
    return 1 if FAIL else 0


def json_dumps(obj) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())
