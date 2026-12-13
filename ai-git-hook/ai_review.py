#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 代码审查（支持 pre-commit / pre-push 两种模式）

用法：
  python ai_review.py            # pre-commit：审查已暂存内容（git diff --cached）
  python ai_review.py --push     # pre-push：审查本次要推送的 commit 区间

设计要点：
1. 只审查真正要走的那部分：暂存区 / 待推送区间，不是整个工作区
2. 按内容哈希做本地缓存，同一份 diff 不重复调用模型（省时间省钱）
3. 网络/模型异常时 fail-open（默认放行并提示），不会把提交或推送卡死
4. 结果分 blocking / warnings 两级，只有 blocking 才返回非 0

环境变量：
  AI_REVIEW=off            彻底关闭
  AI_REVIEW_SOFT=1         只提示不拦截（观察期用）
  AI_REVIEW_MODEL=xxx      覆盖模型名
  AI_REVIEW_MAX_CHARS=...  diff 字符上限，默认 120000，超出截断并提示
  AI_REVIEW_TIMEOUT=...    单次调用超时秒数，默认 240
  AI_REVIEW_PUSH_MAX_COMMITS=20
                           首次推送（远端无对应 ref）时最多回溯多少个 commit
  ANTHROPIC_API_KEY / OPENAI_API_KEY (+ OPENAI_BASE_URL 可选)
                           有 key 时走 HTTP API；否则回退到本机 `claude` CLI

Skill 引擎（让钩子直接跑一个 review skill，由 python 解析结构化结论）：
  AI_REVIEW_ENGINE=skill   启用；等于内置 prompt 模板之外的第二条路径
  AI_REVIEW_SKILL=名称     已注册的 skill 名（如 code-review）→ 以 /code-review 调用
  AI_REVIEW_SKILL=路径.md  改为把该文件当系统提示词注入（不依赖注册位置）
  AI_REVIEW_PLUGIN_DIR=dir 随钩子分发的 skill：按 Claude 插件目录加载（含 skills/）
  AI_REVIEW_TOOLS=...      skill 可用的工具，默认 ""（完全禁用，最安全）；
                           想让它读仓库上下文用 "Read,Grep,Glob"，绝不要给 Bash/Edit
  AI_REVIEW_MAX_BUDGET_USD=0.5  单次会话花费上限
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MAX_CHARS = int(os.environ.get("AI_REVIEW_MAX_CHARS", "120000"))
TIMEOUT = int(os.environ.get("AI_REVIEW_TIMEOUT", "240"))
PUSH_MAX_COMMITS = int(os.environ.get("AI_REVIEW_PUSH_MAX_COMMITS", "20"))
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # 空树，用于根提交

EXCLUDE = [
    ":(exclude)*.lock",
    ":(exclude)*lock.json",
    ":(exclude)*.min.js",
    ":(exclude)*.min.css",
    ":(exclude)*.map",
    ":(exclude)*.svg",
    ":(exclude)*.png",
    ":(exclude)*.jpg",
    ":(exclude)*.jpeg",
    ":(exclude)*.gif",
    ":(exclude)*.ico",
    ":(exclude)*.pdf",
    ":(exclude)*.zip",
    ":(exclude)dist/*",
    ":(exclude)build/*",
    ":(exclude)node_modules/*",
    ":(exclude).venv/*",
]

PROMPT_TMPL = """你是一位严格但务实的资深代码审查者。请审查{scope}。

只报真正值得卡住这次变更的问题，重点看：
- 明确的 bug、空指针/未处理异常、边界条件、资源未释放
- 安全风险：硬编码密钥/口令、注入、越权、路径穿越、日志泄露敏感信息
- 并发/事务/幂等性问题
- 明显破坏接口兼容性或误改业务逻辑的地方

不要报：纯风格偏好、命名口味、缺少注释、"建议加单元测试"这类泛泛而谈的话。
没有问题就明确说没有问题，不要为了凑数编造问题。

严格只输出一个 JSON 对象，不要有任何额外文字、不要用 markdown 代码块包裹：
{{"blocking":[{{"file":"路径","line":123,"issue":"问题","fix":"怎么改"}}],"warnings":[{{"file":"路径","issue":"提示"}}],"summary":"一句话结论"}}
line 不确定就填 0；没有对应项就给空数组。

改动如下：

{payload}
"""

# skill 引擎的结构化输出契约：claude 会把它放进 structured_output 字段
# 字段是 code-review 技能输出格式与钩子自有格式的并集，两边都能通过：
# 技能给 verdict/blocking/warnings/scope_drift，blocking 条目还带 repro/expected_failure。
SKILL_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string"},
        "blocking": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "issue": {"type": "string"},
                    "fix": {"type": "string"},
                    "why_blocking": {"type": "string"},
                    "repro": {"type": "string"},
                    "expected_failure": {"type": "string"},
                },
                "required": ["file", "issue"],
            },
        },
        "warnings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "issue": {"type": "string"},
                    "bucket": {"type": "string"},
                },
                "required": ["file", "issue"],
            },
        },
        "scope_drift": {"type": "string"},
        "summary": {"type": "string"},
    },
    "required": ["blocking"],
    "additionalProperties": False,
}

VERDICT_RE = re.compile(r"VERDICT\s*[:：]\s*(PASS|BLOCK|FAIL)", re.IGNORECASE)


def git(*args: str, cwd: Path, check: bool = True) -> str:
    p = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败: {p.stderr.strip()}")
    return p.stdout


def is_zero(sha: str) -> bool:
    return not sha.strip("0")


def object_exists(repo: Path, sha: str) -> bool:
    p = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=str(repo),
        capture_output=True, text=True,
    )
    return p.returncode == 0


def has_parent(repo: Path, sha: str) -> bool:
    p = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{sha}^"],
                       cwd=str(repo), capture_output=True, text=True)
    return p.returncode == 0


def pack(head: str, stat: str, diff: str) -> str:
    """拼装 payload 并做长度控制"""
    truncated = len(diff) > MAX_CHARS
    if truncated:
        diff = diff[:MAX_CHARS]
    body = f"{head}\n### 改动统计\n{stat}\n\n### 具体 diff\n{diff}"
    if truncated:
        body += "\n\n（注意：diff 过长已截断，仅审查了前部分内容）"
    return body


# ---------------------------------------------------------------- commit 模式

def staged_payload(repo: Path) -> tuple[str, str]:
    stat = git("diff", "--cached", "--stat", "--", ".", *EXCLUDE, cwd=repo).strip()
    diff = git("diff", "--cached", "--unified=3", "--no-color", "--", ".", *EXCLUDE, cwd=repo)
    if not diff.strip():
        return "", ""
    return pack("", stat, diff), ""


# ---------------------------------------------------------------- push 模式

def read_push_refs() -> list:
    """git 通过 stdin 传入：<local_ref> <local_sha> <remote_ref> <remote_sha>"""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return []
        raw = sys.stdin.read()
    except Exception:
        return []
    refs = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            refs.append((parts[0], parts[1], parts[2], parts[3]))
    return refs


def new_commit_shas(repo: Path, tip: str) -> list:
    """tip 上「不在任何远端分支里」的 commit，按时间正序"""
    for pattern in ("refs/remotes/*", "refs/remotes/*/*"):
        out = git("rev-list", "--reverse", tip, "--not", "--glob=" + pattern,
                  cwd=repo, check=False)
        shas = out.split()
        if shas:
            return shas
    return []


def push_payload(repo: Path, refs: list) -> tuple[str, str]:
    """返回 (payload, 摘要说明)；payload 为空表示无需审查"""
    segments, skipped = [], []

    for local_ref, local_sha, remote_ref, remote_sha in refs:
        if is_zero(local_sha):
            skipped.append(f"{remote_ref or local_ref}（删除引用，跳过）")
            continue
        if local_sha == remote_sha:
            continue

        note = ""
        if not is_zero(remote_sha) and object_exists(repo, remote_sha):
            base = remote_sha
        else:
            shas = new_commit_shas(repo, local_sha) or [local_sha]
            if len(shas) > PUSH_MAX_COMMITS:
                shas = shas[-PUSH_MAX_COMMITS:]
                note = f"（首次推送，仅回溯最近 {PUSH_MAX_COMMITS} 个 commit）"
            if len(shas) == 1 and not has_parent(repo, shas[0]):
                base = EMPTY_TREE
                note = note or "（首次推送，按完整历史审查）"
            else:
                base = f"{shas[0]}^"

        diff = git("diff", base, local_sha, "--unified=3", "--no-color",
                   "--", ".", *EXCLUDE, cwd=repo)
        if not diff.strip():
            continue
        stat = git("diff", base, local_sha, "--stat", "--", ".", *EXCLUDE, cwd=repo).strip()
        log = git("log", "--oneline", "--no-decorate", f"{base}..{local_sha}",
                  cwd=repo, check=False).strip()
        lines = log.splitlines()
        if len(lines) > 30:
            log = "\n".join(lines[:30]) + "\n…（更多提交已省略）"
        segments.append((local_ref + note, log, stat, diff))

    if not segments:
        if skipped:
            print("· " + "；".join(skipped))
        return "", ""

    head = "\n\n".join(
        f"## 引用：{label}\n\n### 提交记录\n{log or '（无）'}\n\n### 改动统计\n{stat}"
        for label, log, stat, _ in segments
    )
    combined_diff = "\n\n".join(f"## {label}\n{d}" for label, _, _, d in segments)
    truncated = len(combined_diff) > MAX_CHARS
    if truncated:
        combined_diff = combined_diff[:MAX_CHARS]

    payload = f"{head}\n\n### 具体 diff\n{combined_diff}"
    if truncated:
        payload += "\n\n（注意：diff 过长已截断，仅审查了前部分内容）"

    desc = f"本次推送 {len(segments)} 个引用"
    if skipped:
        desc += "，跳过：" + "；".join(skipped)
    return payload, desc


# ---------------------------------------------------------------- 模型调用

def call_via_cli(prompt: str) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("未找到 claude CLI")
    cmd = [exe, "-p", "--output-format", "text"]
    model = os.environ.get("AI_REVIEW_MODEL")
    if model:
        cmd += ["--model", model]
    p = subprocess.run(
        cmd, input=prompt, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=TIMEOUT,
    )
    if p.returncode != 0:
        raise RuntimeError(f"claude 退出码 {p.returncode}: {p.stderr.strip()[:300]}")
    return p.stdout


def call_via_http(prompt: str) -> str:
    import urllib.request

    model = os.environ.get("AI_REVIEW_MODEL", "gpt-4o-mini")
    if os.environ.get("ANTHROPIC_API_KEY"):
        url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com") + "/v1/messages"
        body = {"model": model, "max_tokens": 2048,
                "messages": [{"role": "user", "content": prompt}]}
        headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                   "anthropic-version": "2023-06-01", "content-type": "application/json"}
    else:
        base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        url = base + "/chat/completions"
        body = {"model": model, "temperature": 0, "max_tokens": 2048,
                "messages": [{"role": "user", "content": prompt}]}
        headers = {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                   "content-type": "application/json"}

    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    if "content" in data:
        return data["content"][0]["text"]
    return data["choices"][0]["message"]["content"]


def _fallback_verdict(text: str) -> dict:
    """没有 structured_output 时，从自然语言结果里兜出结论"""
    text = text or ""
    try:
        return extract_json(text)
    except Exception:
        pass
    m = VERDICT_RE.search(text)
    if m:
        verdict = m.group(1).upper()
        if verdict == "PASS":
            return {"blocking": [], "warnings": [], "summary": "由 VERDICT PASS 得出"}
        # BLOCK / FAIL：技能已经判了不通过，哪怕拿不到明细也必须拦住，不能降级放行
        return {"blocking": [{"file": "?", "issue": text.strip()[:500]}],
                "warnings": [],
                "summary": f"由 VERDICT {verdict} 得出（未解析到明细，原文见上方）"}
    raise ValueError("skill 未返回可解析的结论")


def call_via_skill(payload: str) -> dict:
    """
    以受限 agent 会话执行一个 review skill，返回结构化结论。

    关键约束（都是实测踩出来的）：
    - 不能用 --bare：它会让 /skill-name 解析失败（Unknown command）
    - 结论在 structured_output 字段，不是 result（后者此时是空串）
    - prompt 走 stdin：Windows 命令行上限 32KB，diff 超了会被截断
    - 工具默认全禁：钩子里绝不能让 agent 改工作区或跑 git 造成递归
    """
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("未找到 claude CLI")
    skill = os.environ.get("AI_REVIEW_SKILL", "").strip()
    if not skill:
        raise RuntimeError("AI_REVIEW_ENGINE=skill 但未设置 AI_REVIEW_SKILL")

    cmd = [exe, "-p", "--output-format", "json",
           "--json-schema", json.dumps(SKILL_SCHEMA, ensure_ascii=False)]
    cmd += ["--tools", os.environ.get("AI_REVIEW_TOOLS", "")]

    plugin = os.environ.get("AI_REVIEW_PLUGIN_DIR", "").strip()
    if plugin:
        cmd += ["--plugin-dir", str(Path(plugin).expanduser())]
    model = os.environ.get("AI_REVIEW_MODEL")
    if model:
        cmd += ["--model", model]
    budget = os.environ.get("AI_REVIEW_MAX_BUDGET_USD", "").strip()
    if budget:
        cmd += ["--max-budget-usd", budget]

    as_file = Path(skill).expanduser()
    if skill.lower().endswith(".md") and as_file.is_file():
        cmd += ["--append-system-prompt-file", str(as_file)]
        prompt = payload
    else:
        name = skill.lstrip("/")
        prompt = f"/{name} 请按该 skill 的规则审查下面的改动：\n\n{payload}"

    env = os.environ.copy()
    env["AI_REVIEW"] = "off"  # 防递归：子进程里任何钩子都直接放行

    p = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=TIMEOUT)
    try:
        data = json.loads(p.stdout)
    except Exception:
        raise RuntimeError(f"claude 未返回 JSON（退出码 {p.returncode}）："
                           f"{(p.stdout or p.stderr)[:300]}")
    if data.get("is_error"):
        raise RuntimeError(f"claude 报错：{str(data.get('result'))[:300]}")

    cost = data.get("total_cost_usd")
    if isinstance(cost, (int, float)) and cost > 0:
        print(f"· 本次会话花费 ${cost:.4f}，{data.get('num_turns', '?')} 轮")

    out = data.get("structured_output")
    if isinstance(out, dict):
        return out
    return _fallback_verdict(data.get("result") or "")


def call_model(prompt: str) -> str:
    errors = []
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY"):
        try:
            return call_via_http(prompt)
        except Exception as e:  # noqa: BLE001
            errors.append(f"HTTP: {e}")
    try:
        return call_via_cli(prompt)
    except Exception as e:  # noqa: BLE001
        errors.append(f"CLI: {e}")
    raise RuntimeError(" | ".join(errors))


def extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        text = text.split("\n", 1)[1] if "\n" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("模型未返回 JSON")
    return json.loads(text[start:end + 1])


# ---------------------------------------------------------------- 主流程

def main() -> int:
    push_mode = "--push" in sys.argv[1:]
    action = "推送" if push_mode else "提交"

    if os.environ.get("AI_REVIEW", "").lower() in ("0", "off", "false", "no"):
        print("· AI 审查已跳过（AI_REVIEW=off）")
        return 0

    try:
        repo = Path(git("rev-parse", "--show-toplevel", cwd=Path.cwd()).strip())
    except Exception:
        return 0

    if push_mode:
        payload, desc = push_payload(repo, read_push_refs())
        scope = "一批即将推送到远端的提交（可能包含多个 commit）"
        tip = "要推送的"
    else:
        payload, desc = staged_payload(repo)
        scope = "你即将提交的改动"
        tip = "暂存的"

    if not payload:
        return 0

    engine = os.environ.get("AI_REVIEW_ENGINE", "").strip().lower()
    if not engine:
        engine = "skill" if os.environ.get("AI_REVIEW_SKILL", "").strip() else "prompt"

    if not payload:
        return 0

    if engine == "skill" and not os.environ.get("AI_REVIEW_SKILL", "").strip():
        print(f"· AI_REVIEW_ENGINE=skill 但未设置 AI_REVIEW_SKILL，放行本次{action}")
        return 0

    key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    tag = "push" if push_mode else "commit"
    if engine == "skill":
        tag += "-skill-" + re.sub(r"[^A-Za-z0-9_.-]", "_",
                                  os.environ.get("AI_REVIEW_SKILL", "").strip() or "x")[:40]
    cache_dir = repo / ".git" / "ai-review-cache"
    cache_file = cache_dir / f"{tag}-{key}.json"

    result = None
    if cache_file.exists():
        try:
            result = json.loads(cache_file.read_text(encoding="utf-8"))
            print("· AI 审查命中缓存")
        except Exception:
            result = None

    if result is None:
        if desc:
            print(f"· {desc}")
        if engine == "skill":
            print(f"· 正在用 skill「{os.environ.get('AI_REVIEW_SKILL', '').strip()}」"
                  f"审查本次{tip}改动……（可 Ctrl+C 中断）")
        else:
            print(f"· 正在让 AI 审查本次{tip}改动……（可 Ctrl+C 中断）")
        try:
            if engine == "skill":
                result = call_via_skill(payload)
            else:
                result = extract_json(call_model(PROMPT_TMPL.format(scope=scope, payload=payload)))
        except KeyboardInterrupt:
            print(f"· 已中断，放行本次{action}")
            return 0
        except Exception as e:  # noqa: BLE001
            print(f"· AI 审查不可用，放行本次{action}。原因：{e}")
            return 0
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    blocking = result.get("blocking") or []
    warnings = result.get("warnings") or []
    summary = result.get("summary", "")

    # verdict 与 blocking 自相矛盾时按严处理：技能已经判了不通过，不能因为明细没写全就放行
    verdict = str(result.get("verdict", "")).strip().upper()
    if verdict in ("BLOCK", "FAIL") and not blocking:
        blocking = [{"file": "?", "issue": f"审查判了 {verdict} 但 blocking 为空，"
                                           f"请人工确认（原文：{summary or '见上方输出'}）"}]

    # 越界改动本身就是阻断项，钩子侧也要认，不能只靠技能自述
    if str(result.get("scope_drift", "")).strip():
        blocking = list(blocking) + [{"file": "?", "issue": f"越界改动：{result['scope_drift']}"}]

    if summary:
        print(f"\n  AI 结论：{summary}")

    for w in warnings:
        print(f"  [提示] {w.get('file', '?')}: {w.get('issue', '')}")

    if blocking:
        print("\n  ✗ 发现阻断性问题：")
        for b in blocking:
            loc = b.get("file", "?")
            if b.get("line"):
                loc += f":{b['line']}"
            print(f"    - {loc}  {b.get('issue', '')}")
            if b.get("fix"):
                print(f"      建议：{b['fix']}")
        print()
        if os.environ.get("AI_REVIEW_SOFT") == "1":
            print("  AI_REVIEW_SOFT=1，仅提示不拦截。\n")
            return 0
        hint = "git push --no-verify" if push_mode else "git commit --no-verify"
        print(f"  请修复后重试；确认无误可跳过：{hint}\n")
        return 1

    print("  ✓ AI 审查通过\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
