#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把审查子代理的返回值落盘成 review-<slug>.json

用法：
  python3 scripts/save-review.py <raw.txt> -o <review-<slug>.json>
  cat raw.txt | python3 scripts/save-review.py -o <review-<slug>.json>

为什么需要它：
  审查子代理跑在 mode="plan" 下，写不了文件；结论只能放在返回内容里。
  手工从返回文本里抠 JSON 再粘贴，迟早会丢字段或改坏缩进 —— 这个脚本做三件事：
    1. 从返回文本里抽出第一个「含 blocking 字段」的 JSON 对象（容忍 ```json 围栏、前后夹着散文和 VERDICT 行）
    2. 规范化写出（indent=2, utf-8），覆盖目标文件
    3. 立刻调 parse-review.py 复判，把它的退出码原样返回

退出码：同 parse-review.py（0 PASS / 1 BLOCK / 2 INVALID）
  2 也包含「返回文本里找不到 JSON」这种情况 —— 那时不要猜，重派一次审查。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VALIDATOR = HERE / "parse-review.py"


def extract_json(text: str):
    """抽出第一个含 blocking 字段的 JSON 对象，找不到返回 None。"""
    # 1) 优先看 ``` 围栏块（模型最常这么给）
    for m in re.finditer(r"```(?:json|jsonc)?\s*\n(.*?)```", text, re.S):
        body = m.group(1).strip()
        try:
            obj = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "blocking" in obj:
            return obj

    # 2) 退化为括号配平扫描（散文里夹着一个裸 JSON）
    for start, ch in enumerate(text):
        if ch != "{":
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(obj, dict) and "blocking" in obj:
                        return obj
                    break
    return None


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print("用法：save-review.py <raw.txt> -o <out.json>   （或从 stdin 读）", file=sys.stderr)
        return 2

    out_path = None
    src_path = None
    i = 0
    while i < len(args):
        if args[i] in ("-o", "--out"):
            if i + 1 >= len(args):
                print("INVALID: -o 后面缺路径", file=sys.stderr)
                return 2
            out_path = Path(args[i + 1])
            i += 2
        else:
            src_path = Path(args[i])
            i += 1

    if out_path is None:
        print("INVALID: 缺少 -o <out.json>", file=sys.stderr)
        return 2

    if src_path is None:
        text = sys.stdin.read()
    else:
        if not src_path.is_file():
            print(f"INVALID: 返回文本文件不存在：{src_path}", file=sys.stderr)
            return 2
        text = src_path.read_text(encoding="utf-8", errors="replace")

    if not text.strip():
        print("INVALID: 返回内容为空（审查子代理什么都没交）", file=sys.stderr)
        return 2

    obj = extract_json(text)
    if obj is None:
        print("INVALID: 返回内容里找不到含 blocking 字段的 JSON 对象"
              "（重派一次审查，不要手工补写）", file=sys.stderr)
        return 2

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"SAVED: {out_path}", flush=True)

    # 判定器是唯一权威，不在这里重复一遍规则
    rc = subprocess.run([sys.executable, str(VALIDATOR), str(out_path)]).returncode

    # INVALID（2）的文件改名藏起来：否则下一轮 merge-reviews.py 的 review-*.json
    # 通配会把这份废文件一起合并进去，把整条判定链搅坏。留档供排查，但不参与合并。
    if rc == 2:
        bad = out_path.with_name(out_path.name + ".invalid")
        out_path.replace(bad)
        print(f"QUARANTINED: {bad}（已改名，不进下一次合并；重派审查覆盖它）", flush=True)

    return rc


if __name__ == "__main__":
    sys.exit(main())
