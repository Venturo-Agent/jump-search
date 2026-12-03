#!/usr/bin/env python3
"""jump-search：看到說法，直接跳到原文那一行。

一張 Markdown 表（說法｜原文｜錨點）就是全部設定。每次使用者說話時比對第一欄，
命中就即時從原檔讀出含錨點的那一行，附上 檔案:行號 交給 AI；表只指路、不抄內容，
原文改了自動跟上，錨點找不到會標「錨點失效」。不用模型、不建索引、不常駐。

用法：
  jump.py hook  [--table 表.md ...]        # Claude Code UserPromptSubmit hook：stdin 收 JSON
  jump.py ask   "要寄信給客人" [--table ...] # 手動試跳
  jump.py check [--table ...]              # 驗每列原檔與錨點；有失效離開碼 1
  jump.py init  --docs 文件夾 [--history 對話紀錄夾] [--output candidates.md] [--max 40] [--force]  # 自動起第一張候選表
  jump.py save --candidate 候選.md --output 表.md --table 表.md  # shell／Python 候選存檔
表的位置：--table 可重複；沒給就讀環境變數 JUMP_TABLES（以 : 分隔），再沒有就讀目前資料夾的 jumps.md。
原文路徑相對於表頭 frontmatter 的 jump_root（可用 ~），沒寫就相對於表所在資料夾。
"""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

LIMIT = 3          # 一句話最多帶幾行（一行約百字，遠小於多翻一步的上萬 token）
WIDTH = 160        # 每行最多幾個字
HEADERS = {"說法", "says", "say", "phrases"}


def one(s):
    return " ".join(str(s).split())


def word(say):
    """英數開頭結尾的說法要整字比對（IG 不可命中 config），中文直接子字串。"""
    pattern = re.escape(say)
    if say[0].isascii() and say[0].isalnum():
        pattern = r"(?<![A-Za-z0-9_])" + pattern
    if say[-1].isascii() and say[-1].isalnum():
        pattern += r"(?![A-Za-z0-9_])"
    return re.compile(pattern, re.I)


def frontmatter_root(text, table):
    if text.startswith("---"):
        end = text.find("\n---", 3)
        for line in text[3:end if end > 0 else 0].splitlines():
            if line.strip().startswith("jump_root:"):
                root = Path(os.path.expanduser(line.split(":", 1)[1].strip().strip("'\"")))
                return (root if root.is_absolute() else table.parent / root).resolve()
    return table.parent.resolve()


def load(tables, contents=None):
    """回傳 [(說法清單, 原文絕對路徑, 顯示路徑, 錨點, 表路徑, 表行號)]。"""
    rows = []
    for table in tables:
        table = Path(os.path.expanduser(str(table)))
        try:
            text = contents[table.resolve()] if contents and table.resolve() in contents else table.read_text(encoding="utf-8")
        except OSError:
            continue
        root = frontmatter_root(text, table)
        for n, line in enumerate(text.splitlines(), 1):
            if not line.lstrip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) not in (2, 3) or cells[0].lower() in HEADERS or not cells[0].strip("-: "):
                continue
            if len(cells) == 2:
                cells.append('')
            says = [s.strip() for s in re.split(r"[、,，]", cells[0]) if s.strip()]
            if says:
                rows.append((says, root / cells[1], cells[1], cells[2], table, n))
    return rows


def locate(path, anchor, cache):
    """回傳 (行號, 那一行)；找不到回 (None, 原因)。"""
    if not anchor:
        return None, "缺少錨點 anchor missing"
    if path not in cache:
        try:
            cache[path] = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            cache[path] = None
    lines = cache[path]
    if lines is None:
        return None, "原檔不在 file missing"
    for n, line in enumerate(lines, 1):
        if anchor in line:
            text = line
            if len(one(line)) < 40:  # 標題太短就補下一行實際內容
                nxt = next((x for x in lines[n:n + 3] if x.strip()), "")
                text = f"{line} {nxt}"
            return n, text
    return None, "錨點失效 anchor broken"


def jump(prompt, rows, limit=LIMIT):
    """回傳要帶給 AI 的行（已排序、去重）。較長的說法優先，同長度依出現位置。"""
    hits = []
    for i, (says, path, shown, anchor, _, _) in enumerate(rows):
        found = [(len(s), m.start(), s) for s in says for m in [word(s).search(prompt)] if m]
        if found:
            size, start, say = max(found, key=lambda x: (x[0], -x[1]))
            hits.append((-size, start, i, say, path, shown, anchor))
    out, seen, cache = [], set(), {}
    for _, _, _, say, path, shown, anchor in sorted(hits):
        n, text = locate(path, anchor, cache)
        key = (str(path), n if n else anchor)
        if key in seen:
            continue
        seen.add(key)
        where = f"{shown}:{n}" if n else shown
        body = one(text)[:WIDTH] if n else f"（{text}，請看原檔或回報）"
        out.append(f"〈{one(say)}〉→ {where}｜{body}")
        if len(out) == limit:
            break
    return out


def check(rows, cache=None):
    """每列都要找得到原檔與錨點；同一個說法指到多處只提醒、不算錯。"""
    bad, cache, owners = [], {} if cache is None else cache, {}
    for says, path, shown, anchor, table, n in rows:
        line, why = locate(path, anchor, cache)
        if line is None:
            bad.append(f"{table}:{n}  〈{'、'.join(says)}〉→ {shown}  「{anchor}」→ {why}")
        for s in says:
            owners.setdefault(s, []).append(shown)
    many = {s: v for s, v in owners.items() if len(v) > 1}
    return bad, many


def candidate_check(path, candidate, tables, cache=None, all_rows=False):
    """同一引擎驗來源檔及動作表；手寫表只驗新增／改列，避免舊錯阻擋局部修復。"""
    path = Path(path).expanduser().resolve()
    tables = [Path(t).expanduser().resolve() for t in tables]
    rows = load(tables)
    selected = [r for r in rows if r[1].resolve() == path]
    cache = dict(cache or {})
    cache.update({r[1]: candidate.splitlines() for r in selected})
    if path in tables:
        key = lambda r: (tuple(r[0]), r[1].resolve(), r[3])
        before = {key(r) for r in load([path])}
        selected += [r for r in load([path], {path: candidate}) if all_rows or key(r) not in before]
    return check(selected, cache)[0]


def save(path, candidate, tables, all_rows=False):
    """Python／shell 共用候選存檔；檢查通過才原子替換，拒絕時原檔不動。"""
    path = Path(path).expanduser().resolve()
    bad = candidate_check(path, candidate, tables, all_rows=all_rows)
    if bad:
        raise ValueError('錨點存檔檢查失敗，保留舊檔：\n' + '\n'.join(bad))
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.jump-save-', delete=False) as fh:
        fh.write(candidate)
        temporary = Path(fh.name)
    temporary.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o644)
    os.replace(temporary, path)


def python_table_write(source, tables):
    """只解析常見 Python 檔案寫入，不執行候選程式；確認目標是表才拒絕。"""
    tree, values = ast.parse(source), {}

    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return values.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            left, right = value(node.left), value(node.right)
            if left is not None and right is not None:
                return str(Path(left) / right) if isinstance(node.op, ast.Div) else left + right
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == 'Path' or isinstance(node.func, ast.Attribute) and node.func.attr == 'Path':
                return value(node.args[0]) if node.args else '.'
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('resolve', 'expanduser'):
                return value(node.func.value)
        return None

    names = {Path(t).name for t in tables}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = value(node.value)
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in ('write_text', 'write_bytes', 'write'):
            target = value(node.func.value)
        elif isinstance(node.func, ast.Attribute) and node.func.attr in ('replace', 'rename', 'copyfile', 'copy', 'copy2', 'move'):
            if node.func.attr in ('replace', 'rename') and value(node.func.value) is None and not (isinstance(node.func.value, ast.Name) and node.func.value.id == 'os'):
                continue  # read_text() 的字串 replace 不是路徑替換。
            target = value(node.args[-1]) if node.args else None
        elif isinstance(node.func, ast.Name) and node.func.id == 'open' or isinstance(node.func, ast.Attribute) and node.func.attr == 'open':
            offset = 1 if isinstance(node.func, ast.Name) else 0
            mode = next((value(k.value) for k in node.keywords if k.arg == 'mode'), value(node.args[offset]) if len(node.args) > offset else 'r')
            if not mode or not any(m in mode for m in 'wa+'):
                continue
            target = value(node.args[0]) if isinstance(node.func, ast.Name) and node.args else value(node.func.value)
        else:
            continue
        if target is not None and Path(target).name in names:
            return True
    return False


def bash_guard(command, tables):
    """不執行任意候選程式；直接寫動作表改走 save，原有 Bash hook 共用此門。"""
    names = '|'.join(re.escape(Path(t).name) for t in tables)
    if not names or not re.search(names, command):
        return []
    # 純 save 命令自己驗候選；不可順帶接另一條直接寫檔命令。
    args = []
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        args = list(lex)
        operators = {';', '&&', '||', '|', '&', '>', '>>', '<', '<<'}
        if args and Path(args[0]).name in ('cat', 'rg', 'grep', 'head', 'tail', 'stat', 'wc', 'gpt-do', 'codex-bg') and not operators.intersection(args):
            return []  # 派工內文及唯讀搜尋字串是資料，不能當成直接寫入。
        if len(args) >= 3 and Path(args[0]).name in ('python3', 'python') and Path(args[1]).resolve() == Path(__file__).resolve() and args[2] == 'save' and not re.search(r'[;&|\n]', command):
            return []
    except ValueError:
        pass
    # 候選檔產生可讀原表；只有實際寫入目標是表才退回。
    scripts = list(re.finditer(r'''\bpython3?\s+-?\s*<<-?\s*['"]?(\w+)['"]?[^\n]*\n(.*?)\n\1(?=\n|$)''', command, re.S))
    direct_python = False
    try:
        for script in scripts:
            direct_python |= python_table_write(script[2], tables)
        for script in reversed(scripts):
            command = command[:script.start(2)] + command[script.end(2):]
        lex = shlex.shlex(command, posix=True, punctuation_chars=';&|<>\n')
        lex.whitespace, lex.whitespace_split = ' \t\r', True
        segments = [[]]
        for token in lex:
            if re.fullmatch(r'[;&|\n]+', token):
                segments.append([])
            else:
                segments[-1].append(token)
        table_names = {Path(t).name for t in tables}
        is_table = lambda token: Path(token).name in table_names
        for segment in filter(None, segments):
            executable = Path(segment[0]).name
            if executable in ('python3', 'python') and '-c' in segment:
                index = segment.index('-c') + 1
                if index < len(segment):
                    direct_python |= python_table_write(segment[index], tables)
                    segment[index] = ''  # Python 字串不是 shell 命令或重導。
            operands = []
            for index, token in enumerate(segment):
                if token.isdigit() and index + 1 < len(segment) and segment[index + 1].startswith(('<', '>')):
                    continue  # 2>&1 的 2 是描述符，不是 cp/mv 的目的檔。
                if token in ('>', '>>', '>|', '&>', '&>>') and index + 1 < len(segment) and is_table(segment[index + 1]):
                    direct_python = True
                if token not in ('>', '>>', '>|', '&>', '&>>', '<', '<<', '>&', '<&') and not (index and segment[index - 1] in ('>', '>>', '>|', '&>', '&>>', '<', '<<', '>&', '<&')):
                    operands.append(token)
            if executable in ('cp', 'mv', 'install'):
                direct_python |= len(operands) > 2 and is_table(operands[-1])
            elif executable in ('tee', 'truncate') or executable in ('sed', 'perl', 'ruby') and any(re.match(r'(-[A-Za-z]*i|--in-place)', token) for token in operands[1:]):
                direct_python |= any(is_table(token) for token in operands[1:] if not token.startswith('-'))
    except (SyntaxError, ValueError):
        pass  # 解析失敗不能當成已確認寫表。
    if direct_python:
        return [f'動作表不可直接覆寫；先把候選內容存到 /tmp，再用 python3 {Path(__file__).resolve()} save --candidate /tmp/候選.md --output <動作表路徑> ' + ' '.join('--table ' + str(t) for t in tables) + '；同一錨點門通過才存檔。']
    return []


def save_guard(data, tables):
    """存檔前驗來源及動作表；Bash 直接寫表須走同一個候選入口。"""
    tool, inp = data.get('tool_name'), data.get('tool_input') or {}
    if tool == 'Bash' and data.get('hook_event_name') != 'PostToolUse':
        return bash_guard(inp.get('command', ''), tables)
    if tool not in ('Edit', 'Write') or data.get('hook_event_name') == 'PostToolUse':
        return []
    raw = Path(os.path.expanduser(inp.get('file_path') or ''))
    path = (raw if raw.is_absolute() else Path(data.get('cwd') or os.getcwd()) / raw).resolve()
    if path not in [Path(t).expanduser().resolve() for t in tables] and not any(r[1].resolve() == path for r in load(tables)):
        return []
    if tool == 'Write':
        candidate = inp['content']
    else:
        candidate = path.read_text(encoding='utf-8')
        old = inp['old_string']
        if not old or old not in candidate:
            return []  # Edit 自己會拒絕不匹配的舊字串
        candidate = candidate.replace(old, inp['new_string'], -1 if inp.get('replace_all') else 1)
    return candidate_check(path, candidate, tables)


def staged_check(rows):
    """提交前只驗本倉庫暫存區改動的登記檔，Bash 改檔也不能漏。"""
    root = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())
    names = subprocess.check_output(['git', 'diff', '--cached', '--name-only', '-z'], text=True).split('\0')
    changed = {root / name for name in names if name}
    selected = [r for r in rows if r[1].resolve() in changed]
    cache = {}
    for _, path, *_ in selected:
        result = subprocess.run(['git', 'show', ':' + str(path.resolve().relative_to(root))], capture_output=True, text=True)
        cache[path] = result.stdout.splitlines() if result.returncode == 0 else None
    return check(selected, cache), len(selected)

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build", ".cache", "vendor", ".next"}
STOP = set("the a an of to with for and in on is are be it this that how why what when your our from or as at by not use using if then do does did can will should you we they there here so but also more any all no yes".split())
GENERIC = set("overview introduction intro summary notes note todo faq license tests why background details usage 概述 簡介 說明 備註 總結 背景 注意 待辦".split())
EDGE = set("的了是在和與或也都就把被將可有不我你他這那之個們來去要會能還及對於")  # 中文碎字常以這些字開頭或結尾
RULE = re.compile(r"`[^`\n]+`|^[\s>*\-\d.)_]*(?:must|never|only|always|do not|don't|禁|只|一律|不得|務必|必須)", re.I)
MAX_FILES, MAX_BYTES, MIN_DF = 500, 200_000, 2
INTRO = ("Note for the AI assistant installing this: this table was generated mechanically from headings and rule lines. "
         "Review every row, delete rows whose `says` are not phrases a person would actually type, rewrite `says` where needed, then run `jump.py check`.")


def head_phrases(text):
    """標題去掉日期、括號註記、符號後的短詞組；太長就依標點切，不像人講的（路徑、設定、檔名）不收。"""
    text = re.sub(r"\d{4}[-/.]\d{1,2}([-/.]\d{1,2})?|[（(\[【][^）)\]】]*[）)\]】]", " ", text.replace("`", ""))
    text = re.sub(r"[^\w\s,;:：，、；\-./／—–]", " ", text)
    out = []
    for part in re.split(r"[,;:：，、；/／—–]|\s-\s|\s{2,}", text):
        part = part.strip(" -._").lower()
        ascii_words, cjk = len(re.findall(r"[a-z0-9][a-z0-9-]*", part)), len(re.findall(r"[\u3400-\u9fff]", part))
        if (part and part not in GENERIC and ascii_words <= 3 and cjk <= 8 and not re.search(r"_|\.\w{1,4}$|^[\d\s-]+$", part)
                and len(part) >= (2 if cjk else 3)):
            out.append(part)
    return out


def commands(line):
    """規則行裡像指令的行內程式碼（至少兩個詞或含連字號）；路徑、設定、帳號、檔名不收。"""
    pat = r"[a-z][a-z0-9]+(?: -{0,2}[a-z0-9][a-z0-9-]*){1,2}|[a-z][a-z0-9]*-[a-z0-9-]+"
    return [c.strip().lower() for c in re.findall(r"`([^`\n]{3,30})`", line) if re.fullmatch(pat, c.strip(), re.I)]


def grams(text):
    """文字裡的詞組：英文 1–3 個詞、中日韓文 2–6 字連續片段（去掉路徑、設定、網址）。"""
    text = re.sub(r"`[^`\n]*[/=@\\][^`\n]*`|https?://\S+|[\w./-]*[/=][\w./=-]*|@\w+", " ", text.lower())
    out, words = set(), re.findall(r"[a-z][a-z0-9.\-]+", text)
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            g = words[i:i + n]
            if g[0] not in STOP and g[-1] not in STOP and not re.search(r"\.\w{1,4}$", g[-1]) and (n > 1 or len(g[0]) >= 5):
                out.add(" ".join(g))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        out.update(run[i:i + n] for n in range(2, 7) for i in range(len(run) - n + 1) if run[i] not in EDGE and run[i + n - 1] not in EDGE)
    return out


def history_df(folder, wanted):
    """讀 Claude Code 對話紀錄（*.jsonl）裡使用者打的字，只算 wanted 詞組各出現在幾句話裡；讀不懂的行跳過，不保存原話。"""
    df, seen = {}, 0
    for f in sorted(Path(folder).expanduser().rglob("*.jsonl"))[:2000]:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                msg = json.loads(line)
                content = msg["message"]["content"] if msg["type"] == "user" else ""
                text = content if isinstance(content, str) else " ".join(b["text"] for b in content if b.get("type") == "text")
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            seen += 1
            for g in grams(text[:600]) & wanted:
                df[g] = df.get(g, 0) + 1
        if seen > 20000:
            break
    return df


def init(docs, output, history=None, limit=40, force=False):
    """掃 Markdown 標題與規則行產生候選表；錨點在該檔必須唯一，說法只收像人會講的，產不出就不產出該列。"""
    docs, output = Path(docs).expanduser().resolve(), Path(output).expanduser()
    if not docs.is_dir():
        raise ValueError(f"--docs 不是資料夾：{docs}")
    if output.exists() and not force:
        raise FileExistsError(f"{output} 已存在，不覆寫；換檔名或加 --force")
    files = []
    for base, dirs, names in os.walk(docs):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        files += [Path(base) / n for n in sorted(names) if n.lower().endswith(".md") and (Path(base) / n).resolve() != output.resolve()]
    cands = []  # [檔序, 行序, 說法, 檔, 錨點, 本文, 標題, 規則行 0／標題層級]
    for fi, path in enumerate(files[:MAX_FILES]):
        if path.stat().st_size > MAX_BYTES:
            continue
        lines, fence, title = path.read_text(encoding="utf-8", errors="replace").splitlines(), False, ""
        for n, raw in enumerate(lines):
            s = raw.strip()
            if s.startswith("```"):
                fence = not fence
            if fence or not s or s.startswith(("|", "```")) or "~~" in s or re.fullmatch(r"\W*(\[[^\]]*\]\([^)]*\)|https?://\S+)\W*", s):
                continue
            head = re.match(r"(#{1,4})\s+(.*)", s)
            if not head and not RULE.search(s):
                continue
            body = head[2] if head else re.sub(r"^[\s>*\-\d.)]+", "", s)
            if head:
                title = body
            options = [body[:24], body[:48], body[:120]] + ([s] if head else [])
            anchor = next((a.split("|")[0].strip() for a in options if len(a.split("|")[0].strip()) >= 6
                           and sum(a.split("|")[0].strip() in l for l in lines) == 1), None)
            says = head_phrases(body) if head else commands(body)
            if anchor and (says or history):
                cands.append([fi, n, says, path.relative_to(docs).as_posix(), anchor, body, title, len(head[1]) if head else 0])
    counts = {}
    if history:
        texts = [re.sub(r"\*+", "", c[5] + " " + c[6]) for c in cands]
        sets = [grams(t) for t in texts]
        spread = {}
        for g in map(grams, (c[5] for c in cands)):  # 泛詞只看本文行，標題共用不算
            for x in g:
                spread[x] = spread.get(x, 0) + 1
        df = history_df(history, set(spread))
        crowd = max(3, len(cands) * 0.15)
        goods = [{x: df[x] for x in g if df.get(x, 0) >= MIN_DF and spread[x] <= crowd} for g in sets]
        every = set().union(*goods) if goods else set()
        for c, good in zip(cands, goods):  # 別處有更長的講法就不留短碎片
            good = {x: v for x, v in good.items() if not any(x != y and x in y for y in every)}
            c[2] = [x for x, _ in sorted(good.items(), key=lambda kv: (-kv[1], -len(kv[0])))[:2]]
            counts[id(c)] = sum(good[x] for x in c[2])
    rank = {}
    for fi in {c[0] for c in cands}:  # 每檔內排名：被講最多、規則行、上層標題優先
        mine = sorted((c for c in cands if c[0] == fi), key=lambda c: (-counts.get(id(c), 0), c[7], c[1]))
        rank.update({id(c): k for k, c in enumerate(mine)})
    used, picked = set(), []
    for c in sorted(cands, key=lambda c: (rank[id(c)], -counts.get(id(c), 0), c[0], c[1])):  # 各檔輪流取：先每檔第 1 名，再第 2 名……
        c[2] = [x for x in c[2] if x not in used]
        if c[2] and len(picked) < limit:
            used.update(c[2])
            picked.append(c)
    picked.sort(key=lambda c: (-counts.get(id(c), 0), c[0], c[1]))
    root = os.path.relpath(docs, output.resolve().parent)
    root = str(docs) if root.startswith("../..") else root
    out = ["---", f"jump_root: {root}", "---", "", "# Jump table candidates", "",
           "這是候選，請刪掉不要的列再使用。This is a candidate list: delete the rows you do not want, then use it.", "", INTRO, "",
           "| says | file | anchor |", "| --- | --- | --- |"]
    out += [f"| {', '.join(c[2])} | {c[3]} | {c[4]} |" for c in picked]
    if history:
        out += ["", "History counts (prompts containing the phrases; no prompt text is stored):", ""]
        out += [f"- {', '.join(c[2])}: {counts[id(c)]}" for c in picked]
    output.write_text("\n".join(out) + "\n", encoding="utf-8")
    return len(picked), len(cands)


def tables_from(args):
    if args.table:
        return args.table
    env = os.environ.get("JUMP_TABLES")
    if env:
        return [p for p in env.split(":") if p]
    return ["jumps.md"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["hook", "ask", "check", "guard", "staged", "save", "init"])
    ap.add_argument("prompt", nargs="?")
    ap.add_argument("--table", action="append")
    ap.add_argument("--limit", type=int, default=LIMIT)
    ap.add_argument("--candidate", type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--docs", type=Path)
    ap.add_argument("--history", type=Path)
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == 'init':
        if not args.docs:
            ap.error('init 需要 --docs')
        try:
            out = args.output or Path('candidates.md')
            kept, total = init(args.docs, out, args.history, args.max, args.force)
        except (OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f'{out}：{kept} 列候選（共找到 {total} 列）。刪掉不要的列後用 check 驗證')
        return 0
    if args.cmd == 'save':
        if not args.candidate or not args.output:
            ap.error('save 需要 --candidate 與 --output')
        try:
            tables = tables_from(args)
            if args.output.expanduser().resolve() not in [Path(t).expanduser().resolve() for t in tables]:
                ap.error('--output 必須是 --table 登記的動作表')
            save(args.output, args.candidate.read_text(encoding='utf-8'), tables)
        except (OSError, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f'{args.output}：錨點存檔檢查通過，已存檔')
        return 0
    if args.cmd == 'guard':
        try:
            bad = save_guard(json.load(sys.stdin), tables_from(args))
        except Exception as exc:
            bad = [f'錨點存檔檢查無法確認：{type(exc).__name__}；保留原檔，修好檢查後再存。']
        if bad:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                'permissionDecision': 'deny', 'permissionDecisionReason': '\n'.join(bad)}}, ensure_ascii=False))
        return 0
    rows = load(tables_from(args))
    if args.cmd in ("check", "staged"):
        (bad, many), count = staged_check(rows) if args.cmd == "staged" else (check(rows), len(rows))
        print(f"{count} 列，失效 {len(bad)}")
        for b in bad:
            print("  失效", b)
        for s, v in sorted(many.items()):
            print(f"  提醒：「{s}」同時指到 {len(v)} 處（{'、'.join(v)}）")
        return 1 if bad else 0
    if args.cmd == "ask":
        print("\n".join(jump(args.prompt or "", rows, args.limit)) or "（沒跳）")
        return 0
    try:  # hook：任何錯都不擋使用者說話
        prompt = json.load(sys.stdin).get("prompt", "")
        if isinstance(prompt, str) and prompt:
            out = jump(prompt, rows, args.limit)
            if out:
                print("\n".join(out))
    except Exception as exc:  # noqa: BLE001
        print(f"jump-search 略過：{exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
