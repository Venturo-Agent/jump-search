#!/usr/bin/env python3
"""用真的 `claude -p` 比較「照舊翻檔（plain）」與「跳躍（jump）」：步數、token、秒數。

  bench.py --questions 題目.json --table jumps.md [--cwd 專案根] [--model sonnet] [--workers 3]
題目.json：[{"q": "要寄信給客人怎麼做？", "expect": "mailbox"}, ...]；expect 是答案裡應出現的字（粗略核對，可省略）。
兩路都只開 Read／Grep／Glob、禁止寫檔；唯一差別是 jump 路有 UserPromptSubmit hook。結果逐筆寫進 --out（jsonl）。
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
TAIL = "\n\n（只查這台電腦上的資料，不要改任何檔案。回答兩三句，最後一行寫「依據：」加檔案路徑。）"


def settings(route, table, tmp):
    hooks = {}
    if route == "jump":
        cmd = f"python3 {HERE / 'jump.py'} hook --table {Path(table).resolve()}"
        hooks["UserPromptSubmit"] = [{"hooks": [{"type": "command", "command": cmd}]}]
    p = Path(tmp) / f"settings-{route}.json"
    p.write_text(json.dumps({"hooks": hooks}))
    return p


def one_run(args, route, item, tmp):
    cmd = ["claude", "-p", item["q"] + TAIL, "--model", args.model, "--output-format", "json",
           "--setting-sources", "project", "--settings", str(settings(route, args.table, tmp)),
           "--allowedTools", "Read,Grep,Glob",
           "--disallowedTools", "Edit,Write,NotebookEdit,WebFetch,WebSearch,Task,Agent,Bash",
           "--max-turns", "30"]
    t0 = time.time()
    try:
        d = json.loads(subprocess.run(cmd, cwd=args.cwd, capture_output=True, text=True, timeout=420).stdout)
    except Exception as exc:  # noqa: BLE001
        d = {"error": f"{type(exc).__name__}: {exc}"}
    u = d.get("usage") or {}
    answer = d.get("result") or ""
    return {"route": route, "q": item["q"], "turns": d.get("num_turns"), "seconds": round(time.time() - t0, 1),
            "tokens_in": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0),
            "tokens_out": u.get("output_tokens", 0), "cost": d.get("total_cost_usd"), "error": d.get("error"),
            "hit": (item.get("expect") or "").lower() in answer.lower(), "answer": answer[:1500]}


def summary(rows):
    print(f"{'路':6}{'題':>4}{'中位步數':>8}{'中位秒':>8}{'總 token':>12}{'粗略命中':>8}")
    for route in ("plain", "jump"):
        xs = [r for r in rows if r["route"] == route and not r["error"]]
        if xs:
            print(f"{route:6}{len(xs):>4}{statistics.median(r['turns'] for r in xs):>8}"
                  f"{statistics.median(r['seconds'] for r in xs):>8.1f}{sum(r['tokens_in'] for r in xs):>12}"
                  f"{sum(r['hit'] for r in xs):>8}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", required=True)
    ap.add_argument("--table", required=True)
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default="bench-results.jsonl")
    args = ap.parse_args()
    items = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    jobs = [(r, it) for it in items for r in ("plain", "jump")]
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(args.workers) as ex:
        rows = list(ex.map(lambda j: one_run(args, j[0], j[1], tmp), jobs))
    with open(args.out, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    summary(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
