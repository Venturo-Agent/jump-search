---
jump_root: ..
---

# Jump table example

Each row: phrases people actually say (separated by 、 or comma) | file relative to jump_root | a few words from the exact line to jump to.
Try it: `python3 scripts/jump.py ask "how do I deploy to production" --table examples/jumps.md`

| says | file | anchor |
| --- | --- | --- |
| deploy, ship, 上線 | examples/docs/ops.md | Production deploys go only |
| send email, 寄信 | examples/docs/ops.md | Customer emails are sent |
| delete, 刪檔 | examples/docs/ops.md | Never use `rm -rf` |
| restart, 重開 | examples/docs/ops.md | 重開機器人只用 |
| install, 30 seconds | README.md | 30-second install |
| first table, init | README.md | Generate your first table |
| writing rows, 怎麼寫列 | README.md | Writing good rows |
| benchmark, 量省多少 | README.md | Benchmark |
| tests, 跑測試 | README.md | ## Tests |
