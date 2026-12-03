[English](README.md) | [繁體中文](README.zh-TW.md)

# jump-search

**聽到說法，直接跳到那一行。** 給 Claude Code（或任何有提示詞 hook 的 AI 代理）用的「反射神經」，不用模型、不建索引。使用者說「寄信」「刪除」「重開機器人」時，代理會立刻拿到文件裡對應的規則或指令那一行，附上 `檔案:行號`，不必先到處翻檔案。

![jump-search 示範：輸入一句話，立刻帶出對應規則行與檔案:行號](docs/demo.gif)

特色：只用 Python 標準函式庫（零依賴）、不呼叫模型、不連網、不建索引、不常駐。英文說法整字比對；中日韓文說法以子字串比對，同一張表可以中英混寫。

## 30 秒安裝

```bash
git clone https://github.com/Venturo-Agent/jump-search jump-search
python3 jump-search/scripts/jump.py ask "how do I deploy to production" --table jump-search/examples/jumps.md
```

把 hook 加進 Claude Code 的 `settings.json`（請用絕對路徑）：

```json
{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command",
  "command": "python3 /絕對路徑/jump-search/scripts/jump.py hook --table /絕對路徑/jumps.md"}]}]}}
```

或直接貼這句給 Claude Code：「幫我把這個 repo 裝成 UserPromptSubmit hook：https://github.com/Venturo-Agent/jump-search。請 clone，用 `jump.py init` 從我的文件產生第一張表，給我看候選列，再把 hook 加進 settings.json。」

隨時可以跑 `python3 scripts/jump.py check --table 你的表.md`；有錨點失效時離開碼為 1。

## 用 init 產生第一張表

空白的表最難下手，所以 `init` 會從你現有的 Markdown 起草一張：

```bash
python3 scripts/jump.py init --docs ./docs --output candidates.md
python3 scripts/jump.py init --docs ./docs --history ~/.claude/projects/<你的專案> --output candidates.md
python3 scripts/jump.py check --table candidates.md
```

- 掃 `--docs` 底下的 `.md`（略過 `node_modules`、`.git` 等雜訊資料夾；最多 500 個檔、每檔 200 KB）。刪除線行、程式碼區塊、表格與純連結行一律跳過。各檔輪流取列，不會讓單一檔占滿 `--max` 名額（預設 40）。
- **沒有 `--history`**：說法只來自標題（去掉日期、括號註記與符號）以及規則行裡像指令的行內程式碼（如 `make release`；路徑、`KEY=value` 設定、`@帳號`、檔名都不收）。規則行產不出這種說法就不產出該列。
- **有 `--history`**（Claude Code 的 `.jsonl` 對話紀錄資料夾）：說法改為你實際講過、且同時出現在該候選行或其標題裡的詞組（英文 1–3 個詞、中日韓文 2–6 個連續字）；出現在太多行的泛詞會丟掉。每列附次數。統計只在本機進行，輸出只有詞組與次數，不會寫入你的原話；讀不懂的行直接跳過。
- 每個錨點在該檔內都是唯一的；無法唯一定位就捨棄該列。輸出可直接通過 `check`。已存在的 `--output` 不會被覆寫，除非加 `--force`。
- 結果是**機器產生的候選清單**，需要你或你的 AI 助手審一遍：沒有歷史時只有標題與指令名；有歷史時說法好得多，但仍可能混入泛詞。請刪掉沒人會這樣講的說法、改寫其餘的，再跑 `check`。輸出檔頂端也有這段提醒。

## 運作原理

1. 一張 Markdown 表就是全部設定：

   ```markdown
   | says | file | anchor |
   | --- | --- | --- |
   | deploy, ship, 上線 | docs/deploy.md | Production deploys only via |
   ```

2. 每次使用者說話，hook 比對 *says* 欄（英文說法只做整字比對，所以 `IG` 不會命中 `config`；中日韓文以子字串比對）。
3. 命中時即時打開原檔，回傳含錨點的那一行，例如：
   `〈deploy〉→ docs/deploy.md:12｜Production deploys only via Coolify; never GitHub Pages.`
4. 表只指路、不抄內容。原文改了，跳點自動跟上；錨點不見了會顯示 `anchor broken`，不會給過時答案。
5. 每句話最多帶 3 行（每行約 100 token，遠比多走一步便宜）。每句約 0.03 秒。

表內路徑相對於表頭 front matter 的 `jump_root:`（相對於表所在位置，可用 `~`），沒寫則相對於表所在資料夾。

### 定位

jump-search 單獨可用，不需要任何索引或圖。它只回答一個問題：「這件事的規則或指令在哪一行？」程式碼影響分析（改這裡會壞到誰）是程式圖工具的範疇，兩者不重疊，也可以並用。

## 為什麼

我們量過代理的 token 實際花在哪。在我們真實的公司問題上，**每多一步就要重讀一次整個固定開頭**（系統提示、工具定義、規則），約 **+13k token、+2.4 秒**。更聰明的搜尋引擎幫助有限（試過 BM25／向量引擎與圖索引，差距在 ±10% 以內）。真正有用的是**少走幾步**。所以不是做更好的搜尋，而是在代理開始搜尋之前，先把答案那一行給它。

## 寫好一列

- *says*：放人們真的會打的動詞和具體名詞（寄信、退款、出血、TDAC），避免太泛的字。
- *file + anchor*：指到**規則或指令那一行**，不要指到新聞或進度。我們踩過這個坑：舊的反射跳到「最新進度」行，幾乎沒省到東西。
- 錨點挑不常改的字，且不含 `|`。
- 一個說法可以指到多處（例如「寄信」指到工具用法，也指到它目前的限制）。`check` 會提醒，但不算失敗。

## Benchmark（歷史量測，2026-10-29）

> 歷史紀錄：這是 2026-10-29 當時的一次量測，數字只代表那次條件，不代表現況。

Claude Code `claude -p`、Sonnet、唯讀工具；20 個真實問題，對象是約 1,000 個檔案的公司知識庫（多為繁體中文）。同樣的題目、同一台機器，各跑一次。

| 路線 | 步數中位數 | 秒數中位數 | 輸入 token 總量 | 成本指數 |
| --- | --- | --- | --- | --- |
| Plain（代理自己搜） | 3 | 10.2 | 1,254,247 | 0.921 |
| **jump-search** | **2** | **8.3** | **962,926 (−23%)** | **0.756 (−18%)** |

總耗時 −16%。最大的進步在原本要 5 步、用跳躍只要 2 步的題目（時間與 token 約減半）。同一組題目稍早的測試中，本地搜尋引擎與我們舊的「別名轉狀態卡」反射，都與 Plain 相差 ±10% 以內。

### 與最直接的替代方案比較：把表貼進 CLAUDE.md

同樣 20 題，四種路線在同一時段交錯執行（2026-10-29，各 n=20）：

| 路線 | 步數中位數 | 總秒數 | 輸入 token 總量 | 新鮮 token（快取寫入＋輸出） | 成本指數 |
| --- | --- | --- | --- | --- | --- |
| Plain | 4 | 232 | 1,379,313 | 159,906 | 0.842 |
| **jump-search hook** | **2** | 221 (−5%) | 1,057,970 (−23%) | **138,386** | **0.694 (−18%)** |
| 指標表常駐系統提示 | 2 | 156 (−33%) | 1,020,786 (−26%) | 212,775 | 0.979 (+16%) |
| 30 條答案行全部常駐系統提示 | 2 | 229 (−1%) | 1,174,615 (−15%) | 232,641 | 1.067 (+27%) |

老實說這代表：

- **有效的是「說法 → 那一行」這張對照本身。** 把靜態表常駐在系統提示，步數同樣減半。如果你的表小而穩定，直接貼進 CLAUDE.md 也是好選擇。
- **hook 是最便宜的送法**：只注入 1–3 行相關內容，所以新鮮 token 與成本最低，而且表變大時常駐提示不會跟著變大（這裡是 30 列；若是 300 列，靜態表每個工作階段的每一步都要重讀）。但要注意：這次 Plain 與 hook 兩條路線的系統提示完全相同，可以互相沿用快取，因此成本比兩條靜態路線看起來有利。
- 牆鐘時間在 n=20 時雜訊大（hook 先前一輪是 −16%，這輪是 −5%）。

## 誤觸發

在 4,213 句過去的真實提示中，14% 至少觸發一次跳躍。隨機抽 20 次觸發：大約一半切題，五分之一部分相關，其餘是雜訊（例如在談 UI 設計時說「open a tour」，卻跳到 CLI 指令）。一次誤跳每行約 100 token，但也可能讓代理停在一條泛用規則上，所以說法要具體。

誠實的限制：只有 20 題；答案是抽查，沒有正式評分；表由寫題目的同一個團隊撰寫（20 題中有 6 題是在表完成後才寫的）。

## 相關做法

以關鍵字觸發注入脈絡並不新鮮，最接近的是 `skill-rules.json` 的 UserPromptSubmit 做法（diet103/claude-code-infrastructure-showcase），它建議的是整個技能。靜態索引（AGENTS.md、llms.txt）與文件連結的 CI 檢查也都存在。本工具多的是最細顆粒、零工具步驟的版本：說法 → 提示當下即時讀取的 `file:line`，每個錨點都有驗證，並支援中日韓文比對。

## 測試

```bash
python3 -m unittest tests/test_jump.py
python3 scripts/bench.py --questions questions.json --table jumps.md --cwd /your/repo   # 自己的 A/B
```

## 授權

[PolyForm Noncommercial 1.0.0](LICENSE)。個人、研究、教學及其他非商業用途可免費使用；本授權不允許商業使用，需要商用授權請到 https://github.com/Venturo-Agent/jump-search/issues 開一則議題洽談。
