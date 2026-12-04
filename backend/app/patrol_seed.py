"""巡田验收汇单功能的场景种子数据。

完整还原任务场景：
  2026-12-04 同一轮巡田（PTR-20261204-R1）登记了东地、南地、西地三块相邻地的观测；
  东地已选定申请开工。西地提出样片归属更正：先前登记在西地名下的样片 SMP-20261204-XI-01
  可能实际来自东地，更正仍在途中。东地本轮有同一天的两次测量（上午/下午），
  而东地上周（2026-11-27 轮次）的测量已有一份旧回执——不能拿上周确认顶替今天草稿。
  采收开工批准范围 APV-HARV-20261204-01 只覆盖东地、南地，西地/北地不在范围内。

所有文档存放在 store 的 `patrol_acceptance` 模块列表中，以 kind 区分：
  patrol_plot / patrol_round / patrol_observation / patrol_credential /
  patrol_sample / patrol_correction / patrol_approval / patrol_sheet /
  patrol_receipt / patrol_lock / patrol_work_start / patrol_data_correction /
  patrol_batch / patrol_event
"""
from __future__ import annotations

from typing import Any

ROUND_LAST_WEEK = "PTR-20261127-R1"
ROUND_TODAY = "PTR-20261204-R1"

PLOT_EAST = "PTL-PLOT-DONG"   # 东地
PLOT_SOUTH = "PTL-PLOT-NAN"   # 南地
PLOT_WEST = "PTL-PLOT-XI"     # 西地
PLOT_NORTH = "PTL-PLOT-BEI"   # 北地（不在批准范围，用于越界放行校验）

SHEET_LAST_WEEK = "PAS-20261127-R1"
SHEET_TODAY = "PAS-20261204-R1"

CRED_EAST = "CRED-DONG-QUAL-20261204"
CRED_SOUTH = "CRED-NAN-QUAL-20261204"
CRED_WEST = "CRED-XI-QUAL-20261204"

SAMPLE_DISPUTED = "SMP-20261204-XI-01"  # 先前登记在西地、可能来自东地的样片
SAMPLE_EAST_OK = "SMP-20261204-DONG-01"  # 东地无争议样片
CORRECTION_ATTR = "ATTR-CORR-20261204-01"
APPROVAL_SCOPE = "APV-HARV-20261204-01"
RECEIPT_LAST_WEEK_EAST = "RCP-20261127-DONG-01"

OBS_EAST_OLD = "GROW-DONG-20261127-R1"          # 上周已确认的测量
OBS_EAST_AM = "GROW-DONG-20261204-R1-S1"        # 今天东地第一次测量（上午）
OBS_EAST_PM = "GROW-DONG-20261204-R1-S2"        # 今天东地第二次测量（下午复测）
OBS_SOUTH = "GROW-NAN-20261204-R1-S1"
OBS_WEST = "GROW-XI-20261204-R1-S1"


def _event(doc_id: int, at: str, kind: str, message: str, operator: str = "系统") -> dict[str, Any]:
    return {
        "id": doc_id,
        "kind": "patrol_event",
        "时间": at,
        "事件类型": kind,
        "内容": message,
        "操作人": operator,
    }


PATROL_ACCEPTANCE_SEED: list[dict[str, Any]] = [
    # ── 巡田地块 ────────────────────────────────────────────────────────────
    {"id": 1, "kind": "patrol_plot", "status": "已确认", "pending": False, "abnormal": False,
     "登记编号": PLOT_EAST, "地块编号": PLOT_EAST, "地块名称": "东地", "方位": "东",
     "别名": ["PLOT-DONG", "东", "东地地块"], "面积亩数": "6.0", "土壤类型": "黄绵土",
     "负责人": "张建国", "备注": "东南西三块相邻地之一，本轮已选定申请开工"},
    {"id": 2, "kind": "patrol_plot", "status": "已确认", "pending": False, "abnormal": False,
     "登记编号": PLOT_SOUTH, "地块编号": PLOT_SOUTH, "地块名称": "南地", "方位": "南",
     "别名": ["PLOT-NAN", "南", "南地地块"], "面积亩数": "8.0", "土壤类型": "黑钙土",
     "负责人": "李长河", "备注": "东南西三块相邻地之一，成熟结果合格，可单独办理"},
    {"id": 3, "kind": "patrol_plot", "status": "待核对", "pending": True, "abnormal": True,
     "登记编号": PLOT_WEST, "地块编号": PLOT_WEST, "地块名称": "西地", "方位": "西",
     "别名": ["PLOT-XI", "西", "西地地块"], "面积亩数": "5.0", "土壤类型": "沙壤土",
     "负责人": "王守义", "备注": "东南西三块相邻地之一；其登记样片触发归属更正"},
    {"id": 4, "kind": "patrol_plot", "status": "已确认", "pending": False, "abnormal": False,
     "登记编号": PLOT_NORTH, "地块编号": PLOT_NORTH, "地块名称": "北地", "方位": "北",
     "别名": ["PLOT-BEI", "北", "北地地块"], "面积亩数": "4.0", "土壤类型": "沙壤土",
     "负责人": "赵大柱", "备注": "相邻地块，不在本次采收开工批准范围"},

    # ── 巡田轮次 ───────────────────────────────────────────────────────────
    {"id": 10, "kind": "patrol_round", "status": "已关闭", "pending": False, "abnormal": False,
     "登记编号": ROUND_LAST_WEEK, "轮次编号": ROUND_LAST_WEEK, "巡田日期": "2026-11-27",
     "观测日期": "2026-11-27", "轮次序号": 1, "轮次名称": "2026-11-27 上周巡田轮次",
     "是否当前轮次": False, "负责人": "张建国", "备注": "上周轮次，东地测量已确认并出具回执"},
    {"id": 11, "kind": "patrol_round", "status": "进行中", "pending": True, "abnormal": False,
     "登记编号": ROUND_TODAY, "轮次编号": ROUND_TODAY, "巡田日期": "2026-12-04",
     "观测日期": "2026-12-04", "轮次序号": 1, "轮次名称": "2026-12-04 第一轮巡田（东南西组）",
     "是否当前轮次": True, "负责人": "核验员-刘芳", "备注": "同一轮巡田覆盖东、南、西三块相邻地"},

    # ── 本轮/上周测量（生长观测的轮次化记录） ───────────────────────────────
    {"id": 20, "kind": "patrol_observation", "status": "已确认", "pending": False, "abnormal": False,
     "登记编号": OBS_EAST_OLD, "观测编号": OBS_EAST_OLD, "轮次编号": ROUND_LAST_WEEK,
     "观测日期": "2026-11-27", "地块编号": PLOT_EAST, "地块名称": "东地",
     "测量序号": 1, "测量时段": "上午", "株高厘米": "42", "叶片数": "17",
     "根部直径厘米": "1.2", "病虫害": "无", "负责人": "张建国",
     "数据版本": "V1.0-上周", "核对状态": "已确认",
     "备注说明": "上周轮次已确认的测量，不得顶替 12-04 今天的草稿"},
    {"id": 21, "kind": "patrol_observation", "status": "待确认", "pending": True, "abnormal": False,
     "登记编号": OBS_EAST_AM, "观测编号": OBS_EAST_AM, "轮次编号": ROUND_TODAY,
     "观测日期": "2026-12-04", "地块编号": PLOT_EAST, "地块名称": "东地",
     "测量序号": 1, "测量时段": "上午", "株高厘米": "51", "叶片数": "24",
     "根部直径厘米": "1.6", "病虫害": "无", "负责人": "张建国",
     "数据版本": "V1.0-今日上午", "核对状态": "草稿",
     "备注说明": "今天东地第一次测量（草稿）"},
    {"id": 22, "kind": "patrol_observation", "status": "待确认", "pending": True, "abnormal": False,
     "登记编号": OBS_EAST_PM, "观测编号": OBS_EAST_PM, "轮次编号": ROUND_TODAY,
     "观测日期": "2026-12-04", "地块编号": PLOT_EAST, "地块名称": "东地",
     "测量序号": 2, "测量时段": "下午复测", "株高厘米": "53", "叶片数": "26",
     "根部直径厘米": "1.7", "病虫害": "无", "负责人": "张建国",
     "数据版本": "V1.0-今日下午复测", "核对状态": "草稿",
     "备注说明": "同一地块同一天的第二次测量，须与上午测量同属本轮一并核对"},
    {"id": 23, "kind": "patrol_observation", "status": "待确认", "pending": True, "abnormal": False,
     "登记编号": OBS_SOUTH, "观测编号": OBS_SOUTH, "轮次编号": ROUND_TODAY,
     "观测日期": "2026-12-04", "地块编号": PLOT_SOUTH, "地块名称": "南地",
     "测量序号": 1, "测量时段": "上午", "株高厘米": "62", "叶片数": "34",
     "根部直径厘米": "2.1", "病虫害": "无", "负责人": "李长河",
     "数据版本": "V1.0", "核对状态": "草稿",
     "备注说明": "南地本轮测量指标全部达到成熟核对标准"},
    {"id": 24, "kind": "patrol_observation", "status": "待确认", "pending": True, "abnormal": True,
     "登记编号": OBS_WEST, "观测编号": OBS_WEST, "轮次编号": ROUND_TODAY,
     "观测日期": "2026-12-04", "地块编号": PLOT_WEST, "地块名称": "西地",
     "测量序号": 1, "测量时段": "上午", "株高厘米": "47", "叶片数": "21",
     "根部直径厘米": "1.5", "病虫害": "轻微叶斑", "负责人": "王守义",
     "数据版本": "V1.0", "核对状态": "草稿",
     "备注说明": "随本轮登记根样片 SMP-20261204-XI-01，样片归属随后被西地自己更正"},

    # ── 成熟合格凭据（同一凭据被两位人员持有时的互斥核对对象） ──────────────
    {"id": 30, "kind": "patrol_credential", "status": "待核对", "pending": True, "abnormal": False,
     "登记编号": CRED_EAST, "凭据编号": CRED_EAST, "凭据名称": "东地本轮成熟合格凭据",
     "地块编号": PLOT_EAST, "地块名称": "东地", "轮次编号": ROUND_TODAY,
     "合格结论": "成熟核对合格（待系统核对核销）", "凭据状态": "有效待核对",
     "持有人": ["核验员-刘芳", "核验员-周明"], "核对人": None, "回执编号": None,
     "锁持有人": None, "锁令牌": None, "锁状态": "未占用",
     "备注": "两位核对人员手中各有一份东地合格凭据，同一凭据同一轮次只能完成一次核对"},
    {"id": 31, "kind": "patrol_credential", "status": "待核对", "pending": True, "abnormal": False,
     "登记编号": CRED_SOUTH, "凭据编号": CRED_SOUTH, "凭据名称": "南地本轮成熟合格凭据",
     "地块编号": PLOT_SOUTH, "地块名称": "南地", "轮次编号": ROUND_TODAY,
     "合格结论": "成熟核对合格（待系统核对核销）", "凭据状态": "有效待核对",
     "持有人": ["核验员-刘芳"], "核对人": None, "回执编号": None,
     "锁持有人": None, "锁令牌": None, "锁状态": "未占用",
     "备注": "南地合格结果可不受东地样片争议影响单独办理"},
    {"id": 32, "kind": "patrol_credential", "status": "待核对", "pending": True, "abnormal": True,
     "登记编号": CRED_WEST, "凭据编号": CRED_WEST, "凭据名称": "西地本轮成熟合格凭据",
     "地块编号": PLOT_WEST, "地块名称": "西地", "轮次编号": ROUND_TODAY,
     "合格结论": "成熟核对合格（样片归属待裁定）", "凭据状态": "争议待核对",
     "持有人": ["核验员-周明"], "核对人": None, "回执编号": None,
     "锁持有人": None, "锁令牌": None, "锁状态": "未占用",
     "备注": "随样片归属更正挂起"},

    # ── 样片登记 ────────────────────────────────────────────────────────────
    {"id": 40, "kind": "patrol_sample", "status": "归属更正中", "pending": True, "abnormal": True,
     "登记编号": SAMPLE_DISPUTED, "样片编号": SAMPLE_DISPUTED, "样片名称": "西地1号根样片",
     "样片类型": "根部样片", "登记地块编号": PLOT_WEST, "登记地块名称": "西地",
     "原登记地块编号": PLOT_WEST, "当前归属地块编号": PLOT_WEST,
     "主张归属地块编号": PLOT_EAST, "关联观测编号": OBS_WEST,
     "采集日期": "2026-12-04", "采集位置": "西地东侧垄位（与东地西缘相邻）",
     "登记人": "王守义", "归属状态": "归属更正中", "补核状态": "待补核",
     "备注": "先前登记在西地；西地更正称标签与采集位置可能指向东地"},
    {"id": 41, "kind": "patrol_sample", "status": "已登记", "pending": False, "abnormal": False,
     "登记编号": SAMPLE_EAST_OK, "样片编号": SAMPLE_EAST_OK, "样片名称": "东地1号根样片",
     "样片类型": "根部样片", "登记地块编号": PLOT_EAST, "登记地块名称": "东地",
     "原登记地块编号": PLOT_EAST, "当前归属地块编号": PLOT_EAST,
     "主张归属地块编号": None, "关联观测编号": OBS_EAST_PM,
     "采集日期": "2026-12-04", "采集位置": "东地中部垄位",
     "登记人": "张建国", "归属状态": "无争议", "补核状态": "无需补核",
     "备注": "东地自有样片，归属无争议"},

    # ── 样片归属更正（西地提出，在途中） ────────────────────────────────────
    {"id": 50, "kind": "patrol_correction", "status": "更正中", "pending": True, "abnormal": True,
     "登记编号": CORRECTION_ATTR, "更正编号": CORRECTION_ATTR, "更正类型": "样片归属更正",
     "样片编号": SAMPLE_DISPUTED, "样片名称": "西地1号根样片",
     "更正方地块编号": PLOT_WEST, "更正方地块名称": "西地", "提出人": "王守义",
     "原归属地块编号": PLOT_WEST, "原归属地块名称": "西地",
     "主张归属地块编号": PLOT_EAST, "主张归属地块名称": "东地",
     "更正说明": "整组提交复核时发现：该样片采集垄位与东地西缘相邻，样片袋标签字迹与东地样片袋一致，"
                 "先前登记的样片可能来自东地，申请更正归属并重新补核。",
     "提出时间": "2026-12-04 09:30:00", "裁定人": None, "裁定结果": None,
     "裁定时间": None, "裁定说明": None, "状态": "更正中",
     "关联汇单编号": SHEET_TODAY, "关联轮次编号": ROUND_TODAY},

    # ── 采收开工批准范围（只批准东、南） ───────────────────────────────────
    {"id": 60, "kind": "patrol_approval", "status": "已批准", "pending": False, "abnormal": False,
     "登记编号": APPROVAL_SCOPE, "批准编号": APPROVAL_SCOPE, "批准名称": "2026-12-04 巡田轮次采收开工批准范围",
     "批准类型": "采收开工范围", "批准日期": "2026-12-04", "生效轮次编号": ROUND_TODAY,
     "批准地块编号列表": [PLOT_EAST, PLOT_SOUTH],
     "批准地块名称列表": ["东地", "南地"], "批准面积亩数": "14.0",
     "批准人": "生产负责人-马文斌", "状态": "已批准",
     "备注": "仅批准东地、南地本轮已通过成熟核对的地块开工采收；西地因样片归属争议暂不列入；北地不在本次范围"},

    # ── 本周/今日汇单：上周已验收汇单（旧回执来源） ────────────────────────
    {"id": 71, "kind": "patrol_sheet", "status": "已关闭", "pending": False, "abnormal": False,
     "登记编号": SHEET_LAST_WEEK, "汇单编号": SHEET_LAST_WEEK, "汇单名称": "2026-11-27 巡田验收汇单（东地）",
     "巡田日期": "2026-11-27", "观测日期": "2026-11-27", "轮次编号": ROUND_LAST_WEEK,
     "组名": "东地单块巡田组", "负责人": "核验员-刘芳", "批准范围编号": None,
     "状态": "已验收", "整组提交状态": "已批量确认", "创建时间": "2026-11-27 16:00:00",
     "确认时间": "2026-11-27 16:20:00",
     "items": [
         {"item_key": f"{SHEET_LAST_WEEK}::{PLOT_EAST}", "地块编号": PLOT_EAST, "地块名称": "东地",
          "轮次编号": ROUND_LAST_WEEK, "观测编号列表": [OBS_EAST_OLD],
          "凭据编号": "CRED-DONG-QUAL-20261127", "样片编号列表": [], "争议事项": [],
          "核对状态": "核对通过", "成熟结论": "合格", "错误": [],
          "回执编号": RECEIPT_LAST_WEEK_EAST, "幂等键": f"{SHEET_LAST_WEEK}|{PLOT_EAST}|{ROUND_LAST_WEEK}",
          "核对人": "核验员-刘芳", "核对时间": "2026-11-27 16:18:00",
          "核对快照": {OBS_EAST_OLD: {"观测日期": "2026-11-27", "株高厘米": "42", "叶片数": "17",
                                  "根部直径厘米": "1.2"}},
          "开工状态": "未申请", "关联采收批次": None},
     ]},

    # ── 今日汇单：东南西整组，待批量确认（核心场景） ───────────────────────
    {"id": 70, "kind": "patrol_sheet", "status": "待核对", "pending": True, "abnormal": True,
     "登记编号": SHEET_TODAY, "汇单编号": SHEET_TODAY,
     "汇单名称": "2026-12-04 第一轮巡田验收汇单（东·南·西相邻地组）",
     "巡田日期": "2026-12-04", "观测日期": "2026-12-04", "轮次编号": ROUND_TODAY,
     "组名": "东南西相邻地块巡田组", "负责人": "核验员-刘芳",
     "批准范围编号": APPROVAL_SCOPE, "状态": "待核对", "整组提交状态": "已组卷，待整组批量确认",
     "创建时间": "2026-12-04 08:50:00", "确认时间": None,
     "items": [
         {"item_key": f"{SHEET_TODAY}::{PLOT_EAST}", "地块编号": PLOT_EAST, "地块名称": "东地",
          "轮次编号": ROUND_TODAY, "观测编号列表": [OBS_EAST_AM, OBS_EAST_PM],
          "凭据编号": CRED_EAST, "样片编号列表": [SAMPLE_EAST_OK],
          "争议事项": [
              {"更正编号": CORRECTION_ATTR, "样片编号": SAMPLE_DISPUTED,
               "方向": "西地主张该样片可能来自东地（东地为被主张归属方）", "blocking": False,
               "状态": "更正中", "说明": "争议样片随东地开工申请一并核对，不影响东地自有无争议观测的成熟结论；如需补核另行办理"}],
          "核对状态": "待核对", "成熟结论": None, "错误": [],
          "回执编号": None, "幂等键": None, "核对人": None, "核对时间": None,
          "核对快照": None, "开工状态": "已选定申请开工", "关联采收批次": None},
         {"item_key": f"{SHEET_TODAY}::{PLOT_SOUTH}", "地块编号": PLOT_SOUTH, "地块名称": "南地",
          "轮次编号": ROUND_TODAY, "观测编号列表": [OBS_SOUTH],
          "凭据编号": CRED_SOUTH, "样片编号列表": [], "争议事项": [],
          "核对状态": "待核对", "成熟结论": None, "错误": [],
          "回执编号": None, "幂等键": None, "核对人": None, "核对时间": None,
          "核对快照": None, "开工状态": "未申请", "关联采收批次": None},
         {"item_key": f"{SHEET_TODAY}::{PLOT_WEST}", "地块编号": PLOT_WEST, "地块名称": "西地",
          "轮次编号": ROUND_TODAY, "观测编号列表": [OBS_WEST],
          "凭据编号": CRED_WEST, "样片编号列表": [SAMPLE_DISPUTED],
          "争议事项": [
              {"更正编号": CORRECTION_ATTR, "样片编号": SAMPLE_DISPUTED,
               "方向": "西地登记的样片归属被本更正质疑", "blocking": True,
               "状态": "更正中", "说明": "本块作为成熟核对依据的样片归属尚未裁定，批量确认时该地块记为错误，可更正后重试"}],
          "核对状态": "争议待处理", "成熟结论": None,
          "错误": ["样片 SMP-20261204-XI-01 归属更正（ATTR-CORR-20261204-01）仍在途中，裁定前不能完成西地本轮验收"],
          "回执编号": None, "幂等键": None, "核对人": None, "核对时间": None,
          "核对快照": None, "开工状态": "未申请", "关联采收批次": None},
     ]},

    # ── 上周旧回执（证明旧确认存在，但不得顶替今天草稿） ────────────────────
    {"id": 80, "kind": "patrol_receipt", "status": "有效", "pending": False, "abnormal": False,
     "登记编号": RECEIPT_LAST_WEEK_EAST, "回执编号": RECEIPT_LAST_WEEK_EAST,
     "汇单编号": SHEET_LAST_WEEK, "汇单id": 71, "轮次编号": ROUND_LAST_WEEK,
     "地块编号": PLOT_EAST, "地块名称": "东地",
     "观测编号列表": [OBS_EAST_OLD], "凭据编号": "CRED-DONG-QUAL-20261127",
     "核对人": "核验员-刘芳", "核对时间": "2026-11-27 16:18:00",
     "幂等键": f"{SHEET_LAST_WEEK}|{PLOT_EAST}|{ROUND_LAST_WEEK}",
     "数值指纹": "seed-last-week", "成熟结论": "合格", "争议事项": [],
     "核对快照": {OBS_EAST_OLD: {"观测日期": "2026-11-27", "株高厘米": "42", "叶片数": "17",
                              "根部直径厘米": "1.2"}},
     "重放次数": 0, "备注": "上周轮次回执，仅对 PTR-20261127-R1 有效"},

    # ── 审计事件 ──────────────────────────────────────────────────────────
    _event(90, "2026-12-04 08:50:00", "汇单组卷", "按观测日期 2026-12-04 与轮次 PTR-20261204-R1 组卷，纳入东地、南地、西地共5条测量", "核验员-刘芳"),
    _event(91, "2026-12-04 09:30:00", "样片归属更正", "西地提交 ATTR-CORR-20261204-01：样片 SMP-20261204-XI-01 可能来自东地", "王守义"),
    _event(92, "2026-12-04 09:35:00", "批准范围发布", "APV-HARV-20261204-01 批准东地、南地本轮开工采收", "生产负责人-马文斌"),
]
