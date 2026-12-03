---
name: jump-search
description: "跳躍搜尋：看到「寄信、刪檔、重開」這類說法，直接跳到原文怎麼做的那一行；新增或檢查動作表、量省多少時使用。"
---

# jump-search 跳躍搜尋

AI 找資料慢、貴，不是因為搜尋工具不夠好，而是**每多翻一步，就要把整個開頭重讀一次**（實測每步約多 1.3 萬 token、2.4 秒）。jump-search 讓 AI 一聽到關鍵說法，就拿到「怎麼做那一行」原文＋檔案:行號，少走幾步。

## 原理

1. 一張 Markdown 表：`| 說法 | 原文 | 錨點 |`。說法用「、」分隔。
2. 每次使用者說話（Claude Code `UserPromptSubmit` hook），比對說法；命中就**即時**打開原文，找到含錨點的那一行帶給 AI。
3. 表只指路、不抄內容：原文改了自動跟上；錨點不見了會顯示「錨點失效」，不會給過時答案。
4. 不用模型、不建索引、不常駐；一次約 0.03 秒。

## 常用指令

- `python3 scripts/jump.py ask "要寄信給客人" --table 表.md`：手動試跳。
- `python3 scripts/jump.py init --docs 文件夾 [--history 對話紀錄夾] --output candidates.md`：從現有 Markdown 自動起第一張候選表（不覆寫既有檔；刪掉不要的列再用）。
- `python3 scripts/jump.py check --table 表.md`：檢查每列原檔與錨點；有失效離開碼 1，適合每天體檢。
- `python3 scripts/bench.py --questions 題目.json --table 表.md`：用真的 `claude -p` 比較「照舊翻檔」與「跳躍」的步數、token、秒數。

## 接上 Claude Code

在 settings.json 加：

```json
{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command",
  "command": "python3 /絕對路徑/jump-search/scripts/jump.py hook --table /絕對路徑/jumps.md"}]}]}}
```

## 寫好一列的規矩

- 說法放**動作或具體名詞**（寄信、刪檔、出血、TDAC），不要放太泛的字（我、這個，或整個專案名這類字）。
- 原文指到**規則或指令所在的那一行**，不要指到進度或新聞。
- 錨點挑那一行裡不常改的幾個字，不可含直線符號 `|`。
- 一個說法可以指到多處（例：寄信＝工具用法＋目前限制），`check` 會提醒但不算錯。
- 一句話最多帶 3 行；多了反而把開頭撐胖。

## 量到的成果

見 `README.md`〈Benchmark〉。
