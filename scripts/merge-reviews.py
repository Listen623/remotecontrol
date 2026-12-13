#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并多份审查结论（feature-pipeline 阶段 4 多模型审查）

用法：python scripts/merge-reviews.py <a.json> [b.json ...] -o <out.json>
      （只有一份输入时直接规范化后输出，不比较）

合并规则（保守，宁可漏合也不乱合）：
  同一问题的判定：file 相同，且满足其一
    - line 相同且非 0
    - issue 归一化后前缀相同，或一方包含另一方（长度需 ≥6）
  只有一份输入              -> 不比较，blocking 原样保留（单模型审查不该因"没人附和"降级）
  两份及以上输入：
    多份都命中              -> 进 blocking（不同模型独立命中 = 最高信号）
    只有一份命中            -> 降 warnings，bucket=consider，issue 加 [单模型] 前缀
  warnings 合并              -> 保留各桶，两边都提的升级为 consider
  scope_drift                -> 取并集
  verdict                    -> 由合并后的 blocking 决定，不采信输入里的 verdict

退出码：0 已生成 / 2 参数或输入有问题
"""
import json
import re
import sys
from pathlib import Path


def die(msg: str) -> int:
    print(f"ERROR: {msg}")
    return 2


def norm(text) -> str:
    return re.sub(r"[\s，。、；：,.()（）`'\"\[\]]", "", str(text or "")).lower()


def same_issue(a: dict, b: dict) -> bool:
    if str(a.get("file", "")) != str(b.get("file", "")):
        return False
    la, lb = int(a.get("line") or 0), int(b.get("line") or 0)
    if la and la == lb:
        return True
    x, y = norm(a.get("issue")), norm(b.get("issue"))
    if len(x) < 6 or len(y) < 6:
        return False
    if x in y or y in x:
        return True
    return x[:8] == y[:8]


def cluster(items: list) -> list:
    groups = []
    for item in items:
        for g in groups:
            if same_issue(g[0], item):
                g.append(item)
                break
        else:
            groups.append([item])
    return groups


def load(path: Path):
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rstrip()
        if raw.endswith("```"):
            raw = raw[:-3]
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path} 顶层不是对象")
    return data


def main() -> int:
    argv = sys.argv[1:]
    if "-o" not in argv:
        return die("缺少 -o <输出文件>")
    idx = argv.index("-o")
    if idx + 1 >= len(argv):
        return die("-o 后面没有路径")
    out_path = Path(argv[idx + 1])
    inputs = [Path(p) for p in argv[:idx] if p != "-o"]
    if not inputs:
        return die("没有输入文件")

    reviews = []
    for p in inputs:
        if not p.is_file():
            return die(f"输入不存在：{p}")
        try:
            reviews.append((p.stem, load(p)))
        except Exception as exc:  # noqa: BLE001
            return die(f"{p} 无法解析：{exc}")

    all_blocking = []
    all_warnings = []
    drift = []
    for name, data in reviews:
        for item in data.get("blocking") or []:
            if isinstance(item, dict):
                all_blocking.append(dict(item, _src=name))
        for item in data.get("warnings") or []:
            if isinstance(item, dict):
                all_warnings.append(dict(item, _src=name))
        d = str(data.get("scope_drift") or "").strip()
        if d:
            drift.append(f"[{name}] {d}")

    out_blocking = []
    out_warnings = []
    consensus = len(reviews) >= 2
    for group in cluster(all_blocking):
        sources = {i["_src"] for i in group}
        if (not consensus) or len(sources) >= 2:
            best = max(group, key=lambda i: len(str(i.get("repro", ""))) + len(str(i.get("expected_failure", ""))))
            item = {k: v for k, v in best.items() if not k.startswith("_")}
            if consensus:
                item["issue"] = f"{item.get('issue', '')}（{len(sources)} 个模型独立命中）"
            out_blocking.append(item)
        else:
            item = {k: v for k, v in group[0].items() if not k.startswith("_")}
            item["issue"] = f"[单模型] {item.get('issue', '')}"
            item["bucket"] = "consider"
            out_warnings.append(item)

    seen_warn = []
    for group in cluster(all_warnings):
        sources = {i["_src"] for i in group}
        base = {k: v for k, v in group[0].items() if not k.startswith("_")}
        bucket = str(base.get("bucket") or "").strip().lower()
        if len(sources) >= 2:
            base["bucket"] = "consider"
            base["issue"] = f"{base.get('issue', '')}（{len(sources)} 个模型都提）"
        elif bucket not in ("consider", "noted", "dismissed"):
            base["bucket"] = "noted"
        seen_warn.append(base)
    out_warnings.extend(seen_warn)

    result = {
        "verdict": "BLOCK" if out_blocking else "PASS",
        "blocking": out_blocking,
        "warnings": out_warnings,
        "scope_drift": " | ".join(drift),
        "merged_from": [name for name, _ in reviews],
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"合并 {len(reviews)} 份结论：blocking={len(out_blocking)} warnings={len(out_warnings)}")
    if not out_blocking:
        print("无跨模型共识的阻断项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
