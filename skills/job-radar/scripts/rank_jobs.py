#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""岗位雷达打分器。

读取 jobs.json（岗位 + 人工打分），校验必填字段，按固定权重算 0-100 适配度，
排序后生成 Markdown 报告；也可以 --json 输出结构化结果。

    python scripts/rank_jobs.py --input jobs.json --out 岗位清单.md
    python scripts/rank_jobs.py --input jobs.json --json
    python scripts/rank_jobs.py --check --input jobs.json   # 只做校验

只依赖标准库。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

DIMENSIONS = [
    ("hard", "硬性门槛", 30),
    ("content", "岗位内容", 25),
    ("skills", "技能匹配", 20),
    ("platform", "平台与发展", 8),
    ("access", "竞争与可得性", 5),
    ("location", "地域与通勤", 5),
    ("timing", "时间可行性", 7),
]
WEIGHT = {key: weight for key, _, weight in DIMENSIONS}
LABEL = {key: label for key, label, _ in DIMENSIONS}
HARD_RATING = {"pass": 5, "unknown": 3, "fail": 0}
BANDS = [(80, "强烈建议"), (65, "建议投递"), (50, "可冲，需补强"), (40, "备选"), (0, "不建议")]
MANUAL_DIMENSIONS = ("content", "skills", "platform", "access", "location")
REQUIRED_FIELDS = ("title", "org", "apply_url", "apply_method", "deadline")


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def parse_date(value):
    """把 2026-12-20 / 2026/12/20 / 2026.12.20 / 带时间的形式转成 date。"""
    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("/", "-").replace(".", "-").replace("年", "-").replace("月", "-").replace("日", "")
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def clamp_rating(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return max(0, min(5, int(round(number))))


def timing_rating(days_left):
    """剩余天数 -> 时间可行性分。None 表示截止日期未知。"""
    if days_left is None:
        return 2
    if days_left < 0:
        return 0
    if days_left >= 7:
        return 5
    if days_left >= 4:
        return 4
    if days_left >= 2:
        return 3
    if days_left == 1:
        return 2
    return 1


def verdict_for(score, expired, hard_gate):
    if expired:
        return "已截止"
    if hard_gate == "fail":
        return "不建议（硬性不符）"
    for floor, label in BANDS:
        if score >= floor:
            return label
    return "不建议"


def evaluate(job, as_of):
    """算一个岗位的分数与结论，同时返回该岗位的校验警告。"""
    warnings = []
    name = job.get("title") or job.get("id") or "未命名岗位"
    for field in REQUIRED_FIELDS:
        if not str(job.get(field, "")).strip():
            warnings.append("%s：缺少字段 %s" % (name, field))

    url = str(job.get("apply_url", "")).strip()
    if url and not url.startswith(("http://", "https://")):
        warnings.append("%s：报名地址不是 http(s) 链接" % name)

    deadline = parse_date(job.get("deadline"))
    if job.get("deadline") and deadline is None:
        warnings.append("%s：截止日期无法解析（%s）" % (name, job.get("deadline")))
    days_left = (deadline - as_of).days if deadline else None
    expired = days_left is not None and days_left < 0

    hard_gate = str(job.get("hard_gate", "unknown")).strip().lower()
    if hard_gate not in HARD_RATING:
        warnings.append("%s：hard_gate 应为 pass/unknown/fail，收到 %r" % (name, job.get("hard_gate")))
        hard_gate = "unknown"

    ratings = {"hard": HARD_RATING[hard_gate]}
    raw_ratings = job.get("ratings") or {}
    for key in MANUAL_DIMENSIONS:
        value = clamp_rating(raw_ratings.get(key))
        if value is None:
            warnings.append("%s：缺少评分 ratings.%s，按 3 分处理" % (name, key))
            value = 3
        ratings[key] = value
    ratings["timing"] = timing_rating(days_left)

    score = int(round(sum(WEIGHT[key] * ratings[key] / 5 for key in WEIGHT)))
    if hard_gate == "fail":
        score = min(score, 40)

    return {
        "job": job,
        "score": score,
        "ratings": ratings,
        "hard_gate": hard_gate,
        "days_left": days_left,
        "deadline": deadline,
        "expired": expired,
        "verdict": verdict_for(score, expired, hard_gate),
        "warnings": warnings,
    }


def truncate(text, limit=30):
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def cell(text, limit=None):
    value = truncate(text, limit) if limit else " ".join(str(text).split())
    return value.replace("|", "\\|")


def md_link(url):
    url = str(url or "").strip()
    if not url:
        return "待核实"
    if not url.startswith(("http://", "https://")):
        return cell(url)
    return "[公告](%s)" % url


def render_table(results):
    lines = [
        "| 排名 | 岗位名称 | 单位 | 地点 | 岗位内容 | 岗位要求 | 适配度 | 结论 | 报名截止 | 剩余 | 报名地址 | 报名方式 |",
        "|---:|---|---|---|---|---|---:|---|---|---:|---|---|",
    ]
    for index, result in enumerate(results, start=1):
        job = result["job"]
        deadline = job.get("deadline") or "待核实"
        days = result["days_left"]
        remain = "%d 天" % days if days is not None else "—"
        lines.append(
            "| %d | %s | %s | %s | %s | %s | %d | %s | %s | %s | %s | %s |"
            % (
                index,
                cell(job.get("title", ""), 24),
                cell(job.get("org", ""), 20),
                cell(job.get("location", ""), 12),
                cell(job.get("content", ""), 30),
                cell("；".join(as_list(job.get("requirements"))), 30),
                result["score"],
                cell(result["verdict"]),
                cell(deadline, 12),
                remain,
                md_link(job.get("apply_url")),
                cell(job.get("apply_method", ""), 18),
            )
        )
    return lines


def render_card(index, result):
    job = result["job"]
    ratings = result["ratings"]
    lines = ["### #%d %s · %s（适配度 %d · %s）" % (index, job.get("title", ""), job.get("org", ""), result["score"], result["verdict"]), ""]
    if job.get("location"):
        lines.append("- 地点：%s" % job["location"])
    if job.get("content"):
        lines.append("- 岗位内容：%s" % job["content"])
    requirements = as_list(job.get("requirements"))
    if requirements:
        lines.append("- 岗位要求：%s" % "；".join(requirements))

    detail = " · ".join("%s %d/5" % (LABEL[key].split("（")[0], ratings[key]) for key, _, _ in DIMENSIONS)
    lines.append("- 分项：%s" % detail)

    evidence = job.get("evidence") or {}
    if isinstance(evidence, dict):
        for key, text in evidence.items():
            text = " ".join(str(text).split())
            if text:
                lines.append("- 依据·%s：%s" % (LABEL.get(key, key), text))

    for label, field in (("匹配点", "highlights"), ("缺口", "gaps"), ("风险", "risks")):
        values = as_list(job.get(field))
        if values:
            lines.append("- %s：%s" % (label, "；".join(values)))

    days = result["days_left"]
    remain = "剩余 %d 天" % days if days is not None else "截止日期待核实"
    lines.append(
        "- 报名：%s · 截止 %s（%s）· %s"
        % (job.get("apply_method", "待核实"), job.get("deadline") or "待核实", remain, job.get("apply_url") or "待核实")
    )
    if job.get("notes"):
        lines.append("- 备注：%s" % job["notes"])
    lines.append("")
    return lines


def render_report(data, active, expired, skipped, warnings):
    profile = data.get("profile") or {}
    as_of = data.get("as_of") or date.today().isoformat()
    total = len(active) + len(expired) + len(skipped)
    lines = [
        "# 岗位雷达 · 岗位清单",
        "",
        "- 需求：%s" % (profile.get("summary") or "（未填写）"),
        "- 检索日期：%s" % as_of,
        "- 候选：%d 个（可报 %d / 已截止 %d / 未核实 %d）" % (total, len(active), len(expired), len(skipped)),
        "- 说明：适配度是按岗位要求与个人条件加权算出的排序参考，不等于录取概率。",
        "",
    ]

    constraints = as_list(profile.get("constraints"))
    preferences = as_list(profile.get("preferences"))
    if constraints or preferences:
        if constraints:
            lines.append("- 硬约束：%s" % "；".join(constraints))
        if preferences:
            lines.append("- 偏好：%s" % "；".join(preferences))
        lines.append("")

    sections = []
    if active:
        sections.append(("岗位总表", render_table(active) if active else ["> 没有仍在报名期内的岗位。"]))
        cards = []
        for index, result in enumerate(active, start=1):
            cards += render_card(index, result)
        sections.append(("逐岗适配度分析", cards))
    else:
        sections.append(("岗位总表", ["> 本次没有仍在报名期内的岗位。"]))

    if skipped:
        body = ["以下岗位只看到转载页或搜索摘要，没有打开公告原文，不参与排名，仅供你自行复核。", ""]
        for result in skipped:
            job = result["job"]
            body.append(
                "- %s · %s（截止 %s）· %s"
                % (job.get("title", ""), job.get("org", ""), job.get("deadline") or "待核实", job.get("apply_url") or "无链接")
            )
            if job.get("notes"):
                body.append("  - %s" % " ".join(str(job["notes"]).split()))
        sections.append(("未核实参考", body))

    if expired:
        body = ["以下岗位报名期已过，只保留作行情参考。", ""]
        for result in expired:
            job = result["job"]
            body.append(
                "- %s · %s（截止 %s）"
                % (job.get("title", ""), job.get("org", ""), job.get("deadline", ""))
            )
        sections.append(("已截止参考", body))

    if warnings:
        sections.append(("数据校验", ["- ⚠ %s" % warning for warning in warnings]))
    else:
        sections.append(("数据校验", ["- 必填字段、链接格式、截止日期均通过校验。"]))

    numerals = "一二三四五六七八九十"
    for index, (title, body) in enumerate(sections):
        lines.append("## %s、%s" % (numerals[index], title))
        lines.append("")
        lines += body
        lines.append("")
    return "\n".join(lines)


def summarize(active, expired):
    def pack(result):
        job = result["job"]
        return {
            "rank": None,
            "id": job.get("id"),
            "title": job.get("title"),
            "org": job.get("org"),
            "score": result["score"],
            "verdict": result["verdict"],
            "deadline": job.get("deadline"),
            "days_left": result["days_left"],
            "apply_url": job.get("apply_url"),
            "apply_method": job.get("apply_method"),
            "ratings": result["ratings"],
            "hard_gate": result["hard_gate"],
        }

    ranked = []
    for index, result in enumerate(active, start=1):
        item = pack(result)
        item["rank"] = index
        ranked.append(item)
    return {"ranked": ranked, "expired": [pack(result) for result in expired]}


def load(path):
    raw = Path(path).read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("jobs.json 顶层必须是对象")
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("jobs.json 缺少非空的 jobs 数组")
    return data


def run(args):
    data = load(args.input)
    as_of_text = args.today or data.get("as_of")
    as_of = parse_date(as_of_text) or date.today()
    data["as_of"] = as_of.isoformat()

    results = [evaluate(job, as_of) for job in data["jobs"]]
    warnings = []
    for result in results:
        warnings.extend(result["warnings"])

    active = [r for r in results if not r["expired"] and str(r["job"].get("verification", "")).strip() != "未核实"]
    skipped = [r for r in results if not r["expired"] and str(r["job"].get("verification", "")).strip() == "未核实"]
    expired = [r for r in results if r["expired"]]
    if skipped:
        warnings.append("未核实并已排除出主榜：%s" % "、".join(str(r["job"].get("title", "")) for r in skipped))

    active.sort(key=lambda r: (-r["score"], r["days_left"] if r["days_left"] is not None else 9999))
    expired.sort(key=lambda r: (r["deadline"] or date.min), reverse=True)

    summary = summarize(active, expired)
    summary.update({"as_of": data["as_of"], "warnings": warnings, "excluded_unverified": [r["job"].get("title") for r in skipped]})

    if args.json:
        output = json.dumps(summary, ensure_ascii=False, indent=2)
    elif args.check:
        output = "\n".join(warnings) if warnings else "OK：字段与日期校验通过（%d 个岗位）" % len(results)
    else:
        output = render_report(data, active, expired, skipped, warnings)
        if args.out:
            Path(args.out).write_text(output + "\n", encoding="utf-8")

    if args.check:
        print(output)
    elif args.json:
        print(output)
    else:
        if not args.out:
            print(output)
        else:
            print("已生成：%s（可报 %d 个，已截止 %d 个，警告 %d 条）" % (args.out, len(active), len(expired), len(warnings)))
    return 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="岗位雷达打分器：校验、打分、排序、生成 Markdown 报告")
    parser.add_argument("--input", required=True, help="jobs.json 路径")
    parser.add_argument("--out", help="Markdown 报告输出路径")
    parser.add_argument("--json", action="store_true", help="输出结构化排名 JSON")
    parser.add_argument("--check", action="store_true", help="只输出校验警告")
    parser.add_argument("--today", help="覆盖 as_of（YYYY-MM-DD），用于复算历史报告")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print("rank_jobs: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
