import importlib.util
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("jump", Path(__file__).resolve().parents[1] / "scripts/jump.py")
jump = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(jump)


class JumpTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        (root / "docs").mkdir()
        (root / "docs/rules.md").write_text("# Rules\n\n- Never use rm -rf; move files to trash.\n", encoding="utf-8")
        (root / "docs/mail.md").write_text("intro\n寄信用 mailbox send 編號\n", encoding="utf-8")
        self.table = root / "jumps.md"
        self.table.write_text(
            "---\njump_root: .\n---\n| says | file | anchor |\n| --- | --- | --- |\n"
            "| delete、刪除 | docs/rules.md | Never use rm -rf |\n"
            "| 寄信、IG | docs/mail.md | mailbox send |\n"
            "| gone | docs/missing.md | whatever |\n", encoding="utf-8")
        self.rows = jump.load([self.table])

    def tearDown(self):
        self.dir.cleanup()

    def test_jumps_to_live_line_with_line_number(self):
        out = jump.jump("可以直接刪除嗎", self.rows)
        self.assertEqual(out, ["〈刪除〉→ docs/rules.md:3｜- Never use rm -rf; move files to trash."])

    def test_follows_source_edits_without_touching_table(self):
        (Path(self.dir.name) / "docs/mail.md").write_text("new\n\n\n寄信改用 mailbox send v2\n", encoding="utf-8")
        self.assertIn("docs/mail.md:4｜寄信改用 mailbox send v2", jump.jump("幫我寄信", self.rows)[0])

    def test_ascii_phrase_needs_whole_word(self):
        self.assertEqual(jump.jump("check the config file", self.rows), [])
        self.assertTrue(jump.jump("有人傳 IG 連結", self.rows))

    def test_missing_anchor_is_flagged_not_hidden(self):
        out = jump.jump("it is gone", self.rows)
        self.assertIn("原檔不在", out[0])
        bad, _ = jump.check(self.rows)
        self.assertEqual(len(bad), 1)

    def test_save_guard_blocks_edit_and_write_before_anchor_disappears(self):
        path = Path(self.dir.name) / 'docs/mail.md'
        before = path.read_text()
        for tool, inp in [('Edit', {'old_string': 'mailbox send', 'new_string': 'mailbox deliver'}),
                          ('Write', {'content': 'mailbox deliver'})]:
            bad = jump.save_guard({'tool_name': tool, 'tool_input': dict(inp, file_path=str(path))}, [self.table])
            self.assertTrue(bad)
            self.assertIn('〈寄信、IG〉', bad[0])
            self.assertIn('mailbox send', bad[0])
            self.assertEqual(path.read_text(), before)

    def test_save_guard_passes_preserved_anchor_relative_path_and_unregistered_file(self):
        data = {'tool_name': 'Edit', 'cwd': self.dir.name,
                'tool_input': {'file_path': 'docs/mail.md', 'old_string': '寄信用', 'new_string': '新指令用'}}
        self.assertEqual(jump.save_guard(data, [self.table]), [])
        data['tool_input']['file_path'] = 'other.txt'
        self.assertEqual(jump.save_guard(data, [self.table]), [])
        self.assertEqual(jump.save_guard({'tool_name': 'Read'}, [self.table]), [])

    def test_save_guard_checks_all_replacements_and_registered_tables_only(self):
        path = Path(self.dir.name) / 'docs/mail.md'
        data = {'tool_name': 'Edit', 'tool_input': {'file_path': str(path),
                'old_string': 'mailbox send', 'new_string': 'new command', 'replace_all': True}}
        self.assertTrue(jump.save_guard(data, [self.table]))
        self.table.write_text(self.table.read_text().replace('mailbox send', 'new command'))
        self.assertEqual(jump.save_guard(data, [self.table]), [])

    def test_staged_check_uses_staged_source_not_repaired_working_copy(self):
        import os
        import subprocess
        root = Path(self.dir.name)
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        path = root / 'docs/mail.md'
        path.write_text('broken command')
        subprocess.run(['git', '-C', str(root), 'add', 'docs/mail.md'], check=True)
        path.write_text('mailbox send working copy repaired')
        previous = os.getcwd()
        try:
            os.chdir(root)
            (bad, _), count = jump.staged_check(self.rows)
            self.assertEqual(count, 1)
            self.assertIn('〈寄信、IG〉', bad[0])
            subprocess.run(['git', 'add', 'docs/mail.md'], check=True)
            self.assertEqual(jump.staged_check(self.rows)[0][0], [])
        finally:
            os.chdir(previous)

    def test_no_match_returns_nothing(self):
        self.assertEqual(jump.jump("今天去散步", self.rows), [])

    def test_limit_and_dedupe(self):
        rows = self.rows + self.rows
        out = jump.jump("刪除 寄信", rows, limit=3)
        self.assertEqual(len(out), 2)

    def make_docs(self):
        docs = Path(self.dir.name) / "kb"
        docs.mkdir()
        (docs / "a.md").write_text("# Deploy rules\n\nNever push to `main` directly.\nNever push to `main` directly.\n"
                                   "- Only deploy through `coolify deploy` please\n禁止直接刪除正式資料\n", encoding="utf-8")
        return docs

    def test_init_candidates_pass_check(self):
        docs, out = self.make_docs(), Path(self.dir.name) / "cand.md"
        self.assertEqual(jump.main(["init", "--docs", str(docs), "--output", str(out)]), 0)
        rows = jump.load([out])
        self.assertTrue(rows)
        self.assertEqual(jump.check(rows)[0], [])
        self.assertTrue(jump.jump("how do I deploy rules", rows))

    def test_init_drops_non_unique_anchor(self):
        docs, out = self.make_docs(), Path(self.dir.name) / "cand.md"
        jump.init(docs, out)
        self.assertNotIn("Never push to", out.read_text(encoding="utf-8"))  # 該行重複兩次，錨點無法唯一
        self.assertIn("coolify deploy", out.read_text(encoding="utf-8"))

    def test_init_does_not_overwrite_without_force(self):
        docs, out = self.make_docs(), Path(self.dir.name) / "cand.md"
        out.write_text("keep me", encoding="utf-8")
        self.assertEqual(jump.main(["init", "--docs", str(docs), "--output", str(out)]), 1)
        self.assertEqual(out.read_text(encoding="utf-8"), "keep me")
        self.assertEqual(jump.main(["init", "--docs", str(docs), "--output", str(out), "--force"]), 0)

    def test_init_history_skips_bad_lines_and_ranks(self):
        docs, out, hist = self.make_docs(), Path(self.dir.name) / "cand.md", Path(self.dir.name) / "hist"
        hist.mkdir()
        (hist / "s.jsonl").write_text('not json\n{"type":"user"}\n[1]\n'
            '{"type":"user","message":{"content":"請問 coolify deploy 怎麼做"}}\n'
            '{"type":"user","message":{"content":[{"type":"text","text":"coolify deploy again"},{"type":"tool_result"}]}}\n', encoding="utf-8")
        self.assertEqual(jump.main(["init", "--docs", str(docs), "--output", str(out), "--history", str(hist)]), 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("coolify deploy: 2", text)
        self.assertNotIn("請問", text)
        self.assertIn("coolify deploy", [l for l in text.splitlines() if l.startswith("| ")][2])  # 被講最多的排第一列

    def make_mixed(self):
        docs = Path(self.dir.name) / "mixed"
        docs.mkdir()
        for i, name in enumerate(["a", "b", "c"]):
            (docs / f"{name}.md").write_text(
                f"# 部署流程{name}\n\n- 只用 `make release{name}`，設定放 `/etc/acme/{name}.conf`，`ACME_FLAG=1`，`@acme_bot`，`run.sh`。\n"
                f"- ~~Never use `old cmd{name}` anymore~~\n- Always run `real task{name}` first.\n\n```\nOnly `fence cmd{name}` here\n```\n"
                + "".join(f"\n## 備用標題{name}{k}\n\nNever do `extra step{name}{k}` twice.\n" for k in range(5)), encoding="utf-8")
        return docs

    def says_of(self, out):
        return [c.strip() for r in jump.load([out]) for c in r[0]]

    def test_init_spreads_across_files_under_max(self):
        docs, out = self.make_mixed(), Path(self.dir.name) / "cand.md"
        jump.init(docs, out, limit=6)
        files = {r[2] for r in jump.load([out])}
        self.assertEqual(files, {"a.md", "b.md", "c.md"})

    def test_init_paths_settings_accounts_never_become_says(self):
        docs, out = self.make_mixed(), Path(self.dir.name) / "cand.md"
        jump.init(docs, out)
        says = " ".join(self.says_of(out))
        for bad in ("/etc", "acme_flag", "=", "@acme_bot", "run.sh", ".conf"):
            self.assertNotIn(bad, says)
        self.assertIn("make releasea", says)  # 像指令的行內程式碼才收

    def test_init_skips_strikethrough_and_code_fence_lines(self):
        docs, out = self.make_mixed(), Path(self.dir.name) / "cand.md"
        jump.init(docs, out)
        text = out.read_text(encoding="utf-8")
        self.assertNotIn("old cmd", text)
        self.assertNotIn("fence cmd", text)
        self.assertIn("real taska", text)

    def test_init_with_history_says_come_from_user_phrases(self):
        docs, out, hist = self.make_mixed(), Path(self.dir.name) / "cand.md", Path(self.dir.name) / "h"
        hist.mkdir()
        lines = ['{"type":"user","message":{"content":"跑 real taska 然後看部署流程a"}}'] * 3
        (hist / "s.jsonl").write_text("\n".join(lines) + "\nbroken\n", encoding="utf-8")
        jump.init(docs, out, history=hist)
        says = self.says_of(out)
        self.assertTrue(says)
        self.assertTrue(all(s in "跑 real taska 然後看部署流程a" for s in says))  # 每個說法都是使用者講過的片段
        self.assertNotIn("extra stepa0", " ".join(says))  # 沒被講過的指令名不會出現


if __name__ == "__main__":
    unittest.main()
