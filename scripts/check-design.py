#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设计文档的确定性判定器（feature-pipeline 阶段 2 门禁）

用法：python scripts/check-design.py <03-design.md>

退出码：
  0  PASS    —— 可进入阶段 3 开发
  1  INVALID —— 设计不合格（缺候选 / 缺选定理由 / 缺数据形状 / 跳过没写理由）
  2  ERROR   —— 文件不存在或为空，无法判定

判定规则：
  - 任意一行以 "architect skipped:" 开头且冒号后有实质理由 -> PASS（跳过必须留痕）
  - 否则要求：
      * "## 数据形状" 段有实质内容（开发要按类型写，不是按散文写）
      * "## 候选" 至少 2 个；确实只有一个就写
        "single-candidate because: <理由>" 换 1 个候选
      * "## 选定" 段有实质内容和理由
      * 候选 >= 2 时 "## 否掉的" 段必须说清另一个为什么没选

设计成脚本而不是靠提示词，是因为"我想了两个方案"无法自证：
候选数量是字符串里数得出来的，理由是数不出来的，那就只卡能数的部分。
"""
import re
import sys
from pathlib import Path

HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def die(msg: str) -> int:
    print(f"ERROR: {msg}")
    return 2


def bad(problems: list) -> int:
    print("INVALID: 设计不合格")
    for p in problems:
        print(f"  - {p}")
    return 1


def meaningful(body: str) -> bool:
    """段落是否有实质内容：字母数字够多，且不是占位符。"""
    if not body:
        return False
    text = re.sub(r"[`*_>#\-|\[\]()（）。，、；：！？\s]", "", body)
    return len(text) >= 5


def split_sections(text: str) -> dict:
    sections = {}
    matches = list(HEADING.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.setdefault(m.group(1).strip(), text[m.end():end].strip())
    return sections


def main() -> int:
    if len(sys.argv) < 2:
        return die("缺少参数，用法：check-design.py <03-design.md>")

    path = Path(sys.argv[1])
    if not path.is_file():
        return die(f"设计文件不存在：{path}（先做阶段 2，或写一行 architect skipped: <理由>）")

    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        return die("设计文件为空")

    # 显式跳过：允许，但理由不能空
    skip = re.search(r"^\s*architect skipped\s*:\s*(.*)$", text, re.IGNORECASE | re.MULTILINE)
    if skip:
        reason = skip.group(1).strip()
        if not meaningful(reason):
            return bad(["architect skipped: 后面没写理由（跳过得说明为什么这次不需要设计）"])
        print(f"SKIP: 设计已显式跳过 —— {reason}")
        return 0

    sections = split_sections(text)
    candidates = re.findall(r"^##\s*候选", text, re.MULTILINE)
    single = re.search(r"single-candidate because\s*:\s*(.*)$", text, re.IGNORECASE | re.MULTILINE)

    problems = []

    if not meaningful(sections.get("数据形状", "")):
        problems.append("缺 ## 数据形状（写清新增/改动的类型、字段、谁持有、活多久）")

    if len(candidates) < 2:
        if single and meaningful(single.group(1)):
            if len(candidates) < 1:
                problems.append("写了 single-candidate because: 但没有任何 ## 候选 段")
        else:
            problems.append(
                f"只有 {len(candidates)} 个候选：至少要 2 个结构不同的候选；"
                "真的只有一个方案就写 single-candidate because: <理由>"
            )

    chosen = sections.get("选定", "")
    if not meaningful(chosen):
        problems.append("缺 ## 选定（选哪个 + 为什么）")
    elif len(re.sub(r"\s", "", chosen)) < 12:
        problems.append("## 选定 太短，看不出取舍理由")

    if len(candidates) >= 2 and not meaningful(sections.get("否掉的", "")):
        problems.append("有 2 个候选但缺 ## 否掉的（说清另一个为什么没选，否则等于没比较）")

    if problems:
        return bad(problems)

    print(f"PASS: 设计可交付（候选 {len(candidates)} 个，选定已写理由）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
