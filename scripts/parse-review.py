#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审查结论的确定性判定器

用法：python scripts/parse-review.py <review.json>
      cat x.json | python scripts/parse-review.py -     # 从 stdin 读，供审查员不落盘自检

退出码：
  0  PASS   —— 可进入编译阶段
  1  BLOCK  —— 打回开发阶段
  2  INVALID —— 结论不可用（文件缺失/JSON 非法/字段缺失），编排器必须重跑审查

判定规则（刻意覆盖模型自述的 verdict）：
  - blocking 数组非空            -> BLOCK（模型常心软给 PASS，一律不认）
  - scope_drift 非空              -> BLOCK（擅自扩大改动范围）
  - 缺字段、verdict 值非法         -> INVALID
  - blocking 条目缺 repro / expected_failure -> INVALID
    （拿不出复现证据的"问题"降级到 warnings，不许凑数当阻断）

warnings 的 bucket（consider / noted / dismissed）只统计、不参与判定：
分桶是纪律不是格式，缺了不影响退出码，但会让"一堆没人管的提示"重新出现。
"""
import json
import sys
from pathlib import Path


def die(msg: str) -> int:
    print(f"INVALID: {msg}")
    return 2


def main() -> int:
    if len(sys.argv) < 2:
        return die("缺少参数，用法：parse-review.py <review.json>")

    path = sys.argv[1]
    if path == "-":
        raw = sys.stdin.read().strip()
        label = "<stdin>"
    else:
        p = Path(path)
        if not p.is_file():
            return die(f"审查结论文件不存在：{p}")
        raw = p.read_text(encoding="utf-8", errors="replace").strip()
        label = str(p)

    if not raw:
        return die(f"审查结论为空：{label}")

    # 容错：模型有时会包一层 ```json
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
        if raw.rstrip().endswith("```"):
            raw = raw.rstrip()[:-3]
        raw = raw.strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return die(f"JSON 解析失败：{exc}")

    if not isinstance(data, dict):
        return die("顶层不是对象")

    verdict = data.get("verdict")
    if verdict not in ("PASS", "BLOCK"):
        return die(f"verdict 字段缺失或非法：{verdict!r}")

    blocking = data.get("blocking")
    warnings = data.get("warnings") or []
    drift = data.get("scope_drift")

    if not isinstance(blocking, list):
        return die("blocking 必须是数组")
    if not isinstance(warnings, list):
        return die("warnings 必须是数组")
    if drift is None:
        drift = ""

    # 分桶统计（不影响退出码）
    buckets = {"consider": 0, "noted": 0, "dismissed": 0, "": 0}
    for item in warnings:
        if not isinstance(item, dict):
            buckets[""] += 1
            continue
        key = str(item.get("bucket", "")).strip().lower()
        buckets[key if key in ("consider", "noted", "dismissed") else ""] += 1

    def bucket_line() -> str:
        return (
            f"提示分桶：consider={buckets['consider']} noted={buckets['noted']} "
            f"dismissed={buckets['dismissed']} 未标={buckets['']}"
        )

    # 每条 blocking 必须可定位、可复现
    for i, item in enumerate(blocking):
        if not isinstance(item, dict):
            return die(f"blocking[{i}] 不是对象")
        for key in ("file", "issue", "why_blocking", "repro", "expected_failure"):
            if not str(item.get(key, "")).strip():
                return die(
                    f"blocking[{i}] 缺少 {key}"
                    + ("（拿不出复现证据的问题应降级到 warnings）" if key in ("repro", "expected_failure") else "")
                )

    reasons = []
    if blocking:
        reasons.append(f"{len(blocking)} 条阻断问题")
    if str(drift).strip():
        reasons.append("存在越界改动")

    if reasons:
        print("BLOCK: " + "；".join(reasons))
        for item in blocking:
            loc = f"{item['file']}:{item.get('line', '?')}"
            print(f"  - [{loc}] {item['issue']}")
            print(f"    后果：{item['why_blocking']}")
            print(f"    复现：{item['repro']}")
            print(f"    应见：{item['expected_failure']}")
        if str(drift).strip():
            print(f"  越界改动：{drift}")
        print(bucket_line())
        return 1

    print(f"PASS: 无阻断问题（{len(warnings)} 条提示）")
    for item in warnings:
        if isinstance(item, dict):
            tag = str(item.get("bucket", "")).strip().lower()
            tag = f"[{tag}] " if tag in ("consider", "noted", "dismissed") else ""
            print(f"  · {tag}[{item.get('file', '?')}] {item.get('issue', '')}")
        else:
            print(f"  · {item}")
    print(bucket_line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
