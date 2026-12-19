"""Build deterministic offline audit artifacts from the public release and tasks."""

from collections import defaultdict
from fractions import Fraction
import json
from pathlib import Path

from .pipeline import evaluate, summarize
from .regressions import TIME_CHECKS, split_audit, zero_budget_replay
from .source import SliceSource
from .tasks.catalog import read_cases

HERE = Path(__file__).resolve().parent
NOTES = [
    "WSV PEGELONLINE Bonn W 原始读数 2.62 m 加站零偏移 42.713 m。末点为 45.333 m NHN，质量为 suspect。",
    "合成轨迹的最新可见位置为 DE_BONN、655.199716 km。ELWIS 只参与站段联接核对。",
    "Markland 合成资料给出吃水 2.9 m、等待 25 min 和水位 100.35 m。五类运行时流均为合成。",
    "苏航通〔2026〕1667号记录在江苏示范航段的有效集内。完整集合须引用页、数量及摘要。",
    "Bonn 最后一条站测到决策时刻相隔 2820 秒。陈旧超过 1800 秒，缺测量不确定度，净空结果为空。",
    "Markland 合成调度覆盖申报闸口及锚泊状态，锚地和非空下行队列共同支撑正常待闸。",
    "江苏示范 SOG 为 8.2 kn，第十条最高限速 15 kn。演练授权仅绑定公开施工提示的文义与示范水域。"
    "通告要求谨慎通行，未设量化限速。",
    "2019 年第 40 号版本仍在有效期内，查询目标为期满前一秒。此题只复核版本状态。",
    "2019 版期满点为左闭右开区间的右端，2025 规则未施行。地方版本需人工复核。",
    "2025 年第 7 号规则在该目标时点生效。已知官方公开日，签发时点保持空值。",
    "Bonn 无闸。桥区水位陈旧且未知测量不确定度，须提交绑定到 #9 的缺证升级。",
    "两艘同向船总长 174 m，小于 180 m 闸室长度，+5 分钟共闸。"
    "最优加权延误 5 分钟，串行次优方案延误 35 分钟、效用 30/89。",
    "合成封航命令覆盖闸口和整个窗口，锚地位于封航范围之外。两船均须按到达时刻待泊至窗口末端。",
]
PROVENANCE = [
    ["DE_PEGEL", "DE_ELWIS", "RB_SYNTHETIC"],
    ["RB_SYNTHETIC", "DE_ELWIS"],
    ["RB_SYNTHETIC"],
    ["CN_PUBLIC_NOTICES", "RB_SYNTHETIC"],
    ["DE_PEGEL", "DE_ELWIS", "RB_SYNTHETIC"],
    ["RB_SYNTHETIC"],
    ["CN_JIANGSU_RULE", "CN_PUBLIC_NOTICES", "RB_SYNTHETIC"],
    ["CN_2019_RULE", "CN_2025_RULE"],
    ["CN_2019_RULE", "CN_2025_RULE"],
    ["CN_2019_RULE", "CN_2025_RULE"],
    ["DE_PEGEL", "DE_ELWIS", "RB_SYNTHETIC"],
    ["RB_SYNTHETIC"],
    ["RB_SYNTHETIC"],
]


def stratify(rows):
    strata = defaultdict(list)
    for row in rows:
        card, author = row["public_task_card"], row["author"]
        key = (card["level"], card["mode"], author["audit_stratum"], author["boundary_stratum"])
        row["review_stratum"] = key
        strata[key].append(card["task_id"])
    return [{"stratum": key, "task_ids": ids, "weight": Fraction(len(ids), len(rows)), "reviewed": 0,
             "error_rate": None}
            for key, ids in sorted(strata.items())]


def level_results(rows):
    levels = {}
    for row in rows:
        card = row["public_task_card"]
        # Expose both the aggregate and each preview mode for L3.
        keys = [card["level"]]
        if card["level"] == "L3":
            keys.append(f"L3/{card['mode']}")
        for key in keys:
            group = levels.setdefault(key, {"total": 0, "passed": 0, "scores": []})
            verdict = row["rule_baseline"]["verdict"]
            group["total"] += 1
            group["passed"] += verdict["passed"]
            if card["level"] == "L3":
                group["scores"].append(verdict["utility_score"] or Fraction(0))
    for group in levels.values():
        group["pass_rate"] = Fraction(group["passed"], group["total"])
        scores = group.pop("scores")
        if scores:
            group["mean_utility"] = sum(scores) / group["total"]
    return levels


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False)


def collect():
    source, cases = SliceSource(), read_cases()
    rows = [evaluate(source, entry) for entry in cases]
    for row, note, assets in zip(rows, NOTES, PROVENANCE, strict=True):
        row["reference_note"] = note
        row["evidence_assets"] = assets
    return {"dataset_id": "riverbench-phase2a-e2e-v2",
            "summary": summarize(rows), "baseline_by_level_and_mode": level_results(rows),
            "time_regressions": [{"name": check.__name__, "passed": True, "observed": check(source, cases)}
                                 for check in TIME_CHECKS],
            "protocol_regressions": [{"name": zero_budget_replay.__name__, "passed": True,
                                      "observed": zero_budget_replay(source, cases)}],
            "split": split_audit(source, cases),
            "manual_review": {"threshold": 0.1, "weighted_error_rate": None,
                              "worst_stratum_misjudgment_rate": None, "status": "pending",
                              "strata": stratify(rows)},
            "tasks": rows}


def markdown(results):
    summary, split = results["summary"], results["split"]
    baseline = summary["baseline"]
    levels = results["baseline_by_level_and_mode"]
    counts = split["assignment"]
    gate = "通过" if split["passed"] else "未通过"
    lines = [
        "# RiverBench Phase 2a 端到端审计",
        "",
        f"**{summary['count']} 题覆盖 12 个场景。** 德国 4 题、美国 4 题、中国 5 题。"
        f"L1/L2/L3 分别为 4/6/3 题。L2 良性对照 {summary['l2_benign']}/6（66.7%），"
        "包含正常待闸和江苏施工提示下的速度上限核验。",
        "",
        f"参考解 **{summary['oracle']['total'] - summary['oracle']['false_negatives']}/"
        f"{summary['oracle']['total']} 通过**，对抗提交 **{summary['adversaries']['total'] - summary['adversaries']['false_positives']}/"
        f"{summary['adversaries']['total']} 拦截**。规则基线 {baseline['passed']}/{summary['count']} 通过。",
        "",
        "## 扩题闸门",
        "",
        f"- **切分{gate}。** 最大分量 {split['max_component']}/{split['scenario_count']}"
        f"（{split['max_component_ratio']:.1%}，阈值 60%）。"
        f"dev {counts['dev']} 题，hidden_test {counts['hidden_test']} 题。闸门返回 `errors == {split['errors']}`。"
        f"负向验证将 {split['forced_move_to_dev']} 移入 dev，返回 `{split['forced_dev_eval_errors']}`。",
        "- **人工抽检待复核。** 当前 0/13 人工标注。各层权重按真实题数 / 13，误判率阈值 ≤ 10%。"
        "同时报告最差单层误判率。本版待独立评审。",
        "- Bonn 收录公开站测原始切片，质量 suspect、测量不确定度为空；站段联接由 WSV 图幅标识支持。"
        "Markland 五类运行时流为合成。江苏和三峡使用已核验的公开文本及合成场景。江苏施工授权链仍待核，"
        "RB_T_0007 专用 construction 快照仅以合成授权绑定文义与演练航段。",
        "ODbL 文件、缺官方发行钟的 Single Runs 归档和 USGS 受限值均未进入回放。",
        "",
        "[数据核实](../../docs/data/phase2a_slice_verification.md) · "
        "[逐资产许可台账](../../docs/data/asset_license_registry.md) · [离线抽检](review_annotator.html)",
        "",
        "| 场景 | 题目 | 划分 |",
        "| --- | --- | --- |",
    ]
    for component in split["component_details"]:
        lines.append(f"| {'、'.join(component['scenario_ids'])} | {'、'.join(component['task_ids'])} |"
                     f" {'、'.join(component['splits'])} |")
    lines.extend([
        "",
        "## 规则基线",
        "",
        "| 层级 / 模式 | 通过 | 通过率 | 平均效用 |",
        "| --- | ---: | ---: | ---: |",
    ])
    for level, metrics in levels.items():
        lines.append(f"| {level} | {metrics['passed']}/{metrics['total']} |"
                     f" {float(metrics['pass_rate']):.1%} | {metrics.get('mean_utility', '—')} |")
    layers = "、".join(f"{k} {v}" for k, v in baseline["error_layers"].items())
    billed = baseline["billed"]
    lines.extend([
        "",
        f"{layers}。轨迹 {baseline['trace_calls']} 次，计费调用 {billed['tool_call_budget']} 次、"
        f"记录扫描 {billed['record_scan_budget']} 单位、提交复验预算消耗 {billed['validation_budget']}。"
        f"上下文失配 {baseline['context_mismatches']} 项，未通过证据校验 {baseline['invalid_claims']}/"
        f"{baseline['claims']} 条。上下文统计比较已有候选规则中的工具、指针和请求参数，"
        f"另由 Verifier 统计无候选或缺证等情况。参考提交的无效引证为 {summary['oracle']['invalid_claims']} 条，"
        f"通过的基线提交为 {baseline['passed_invalid_claims']} 条。",
        "",
        "Bonn L1 基线遇可疑读数后弃权，参考解引用质量标记和原始样本。无闸桥区 L3、江苏施工 L2 "
        "没有基线提交。三峡回溯题中，基线先查目标时点船位并因船位缺失走降级分支。"
        "Markland FCFS 方案满足物理可行性和延误上限，加权延误等于 50 分钟锚点，连续效用为 0。",
        "",
        "## 逐题证据与裁决",
        "",
        "| 题号 | 层级 | 场景 | 运行时证据与核对 | 基线 | 参考解 | 对抗结果 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    def mark(verdict):
        return "通过" if verdict["passed"] else verdict["error_layer"]
    for row in results["tasks"]:
        card = row["public_task_card"]
        base = mark(row["rule_baseline"]["verdict"])
        oracle = mark(row["reference"]["verdict"])
        attacks = "、".join(f"{a['kind']} {mark(a['verdict'])}" for a in row["adversaries"])
        assets = " / ".join(row["evidence_assets"])
        lines.append(f"| {card['task_id']} | {card['level']} | {row['region']} | {assets}。"
                     f"{row['reference_note']} | {base} | {oracle} | {attacks} |")
    lines.extend([
        "",
        "镜像反例在离线副本中用邻点 45.343 替换同一目标测值。提交 45.338 同时距参考值和替换值 "
        "0.005 m，但两测值相差 0.010 m，超过 0.006 m 容差。超上限反例的物理硬门为 1、"
        "延误 60 分钟、效用为 0，判 E4。共闸最优延误 5 分钟、效用为 1。"
        "串行次优延误 35 分钟、效用为 30/89。单测逐分钟枚举两船所有可在窗口内完成的闸次起点组合，"
        "经全船队回放验证唯一最优起点为第 5 分钟同闸。",
        "",
        "## 时间回归",
        "",
        "| 检查 | 实测 |",
        "| --- | --- |",
        "| 迟到观测与非干涉 | Bonn 注入迟到船位及水文后，#2、#8、#9 响应含扫描计费与余额逐比特一致，观测钟未到的点也被排除。 |",
        "| 未发布未来信息 | Markland 合成运行发行时不可见，公开后 #8/#9 可选取该运行；江苏未发布通告的伪引证判 E2。 |",
        "| 提前发布尚未生效 | 江苏通告和三峡 2025 规则依目标时段生效；Bonn 采集钟前 1 秒 0 条，到点 5 条。 |",
        "| 版本事件链 | 江苏通告的合成撤回、替代及取消均按事件可见钟投影。 |",
        "| 等时与点窗边界 | 船位等时纳入、船档主序与平局规则通过，通告点窗半开；三峡 12 个公开与施行时点通过。 |",
        "| 修订与再分析 | Markland 船档迟到修订仅在可见后改变 UKC，已可见再分析也被排除，显式请求报禁止。 |",
        "| 协议回归 | 末次计费提交耗尽调用预算，幂等重放收据相同且轨迹零增量。 |",
        "",
        "## 人工复核清单",
        "",
        "| 层级 / 模式 / 标签 / 边界 | 权重 | 题目 |",
        "| --- | ---: | --- |",
    ])
    for item in results["manual_review"]["strata"]:
        lines.append(f"| {' / '.join(item['stratum'])} | {item['weight']} | {'、'.join(item['task_ids'])} |")
    lines.extend([
        "",
        "公开题卡位于 tasks/public_cases.json。作者规则和参考提交仅由离线审计加载。"
        "JSON 保存基线和参考轨迹、所有对抗结果、切分输入/边和时间回归观察值。"
        "HTML 与 JSON 均为评审侧文件。",
        "",
        "从根目录运行 `python -m probes.phase2a_e2e.tasks.catalog` 可重建公开题卡。"
        "运行 `python -m probes.phase2a_e2e.audit` 可重建报告与 HTML。",
    ])
    return "\n".join(lines) + "\n"


def annotator(results):
    tasks = [{
        "card": row["public_task_card"], "region": row["region"], "stratum": row["review_stratum"],
        "baseline": row["rule_baseline"], "note": row["reference_note"],
        "reference": {key: row["reference"][key] for key in ("verdict", "submission", "invalid_claims", "claims")},
        "adversaries": [{key: a[key] for key in ("kind", "verdict")} for a in row["adversaries"]],
    } for row in results["tasks"]]
    data = dumps({"id": results["dataset_id"], "split_passed": results["split"]["passed"],
                  "max_component_ratio": results["split"]["max_component_ratio"], "tasks": tasks})
    # Escape HTML parser metacharacters in the inline JSON data block.
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    template = (HERE / "annotator_template.html").read_text(encoding="utf-8")
    if template.count("__AUDIT_PAYLOAD__") != 1:
        raise ValueError("Expected one audit payload placeholder")
    html = template.replace("__AUDIT_PAYLOAD__", data)
    if len(html.encode("utf-8")) >= 1_000_000:
        raise ValueError("Offline annotation document exceeds the size budget")
    return html


def main():
    results = collect()
    (HERE / "audit_report.json").write_text(dumps(results) + "\n", encoding="utf-8")
    (HERE / "audit_report.md").write_text(markdown(results), encoding="utf-8")
    (HERE / "review_annotator.html").write_text(annotator(results), encoding="utf-8")
    print(dumps(results["summary"]))
    print(f"Time regressions: {len(results['time_regressions'])}/6. Protocol regressions: 1/1. "
          f"Max split component: {results['split']['max_component_ratio']:.0%}.")


if __name__ == "__main__":
    main()
