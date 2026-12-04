# -*- coding: utf-8 -*-
"""doc-toolkit 的端到端测试。

在临时目录造一个带中文和空格的假项目，运行 collect.py 与 query.py，
检查 SQLite 内容、检索结果、只读保护和自排除行为。
"""

from __future__ import annotations

import os
import py_compile
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLLECT = os.path.join(ROOT, "tools", "collect.py")
QUERY = os.path.join(ROOT, "tools", "query.py")


def run_tool(script, *args):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, script] + list(args),
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
    )


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


class ToolkitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="doc-toolkit-测试 ")
        cls.tree = os.path.join(cls.base, "项目 目录")
        cls.db = os.path.join(cls.base, "索引.db")
        cls.notes = os.path.join(cls.base, "notes.jsonl")

        write_text(
            os.path.join(cls.tree, "README.md"),
            "# 演示项目\n\n用于测试的假项目。\n",
        )
        write_text(
            os.path.join(cls.tree, "docs", "guide.md"),
            "# 使用指南\n\n## 安装\n\n运行 collect.py 建立索引。\n\n"
            "## 检索\n\n鲸落协议 是固定测试词。\n",
        )
        write_text(
            os.path.join(cls.tree, "docs", "architecture.md"),
            "# 架构说明\n\n采集与查询分开，查询只读打开数据库。\n",
        )
        write_text(
            os.path.join(cls.tree, "scripts", "build.py"),
            '#!/usr/bin/env python3\n"""构建演示资源。"""\n\nprint("ok")\n',
        )
        write_text(
            os.path.join(cls.tree, "config", "app.json"),
            '{"name": "demo", "port": 8080}\n',
        )
        write_text(
            os.path.join(cls.tree, "data", "sample.csv"),
            "name,value\nalpha,1\nbeta,2\n",
        )
        os.makedirs(os.path.join(cls.tree, "assets"), exist_ok=True)
        with open(os.path.join(cls.tree, "assets", "logo.bin"), "wb") as handle:
            handle.write(b"\x00\x01\x02\x03")
        write_text(
            cls.notes,
            '{"topic": "缓存", "conclusion": "离线缓存使用本地 SQLite。", '
            '"evidence": "docs/guide.md"}\n'
            '{"topic": "检索", "conclusion": "鲸落协议是用于测试的检索词。", '
            '"evidence": "docs/guide.md"}\n',
        )

        cls.collect_result = run_tool(
            COLLECT,
            "--root", cls.tree,
            "--db", cls.db,
            "--notes", cls.notes,
            "--no-git",
        )
        if cls.collect_result.returncode != 0:
            raise AssertionError(
                "collect 失败：\n%s\n%s"
                % (cls.collect_result.stdout, cls.collect_result.stderr)
            )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_collect_summary_and_database(self):
        self.assertIn("已索引 7 个文件", self.collect_result.stdout)
        self.assertTrue(os.path.isfile(self.db))

    def test_database_rows_and_kinds(self):
        con = sqlite3.connect(self.db)
        try:
            total, indexed = con.execute(
                "select count(*), sum(indexed) from files"
            ).fetchone()
            self.assertEqual(total, 7)
            self.assertEqual(indexed, 6)
            kinds = dict(con.execute(
                "select kind, count(*) from files group by kind"
            ).fetchall())
            self.assertEqual(kinds, {"doc": 3, "script": 1, "data": 1, "binary": 1, "config": 1})
            self.assertEqual(con.execute("select count(*) from notes").fetchone()[0], 2)
            tokenizer = con.execute(
                "select value from meta where key='fts_tokenizer'"
            ).fetchone()[0]
            self.assertIn(tokenizer, ("trigram", "unicode61"))
            # 脚本摘要来自 docstring，而不是文件名
            title, summary = con.execute(
                "select title, summary from files where rel_path='scripts/build.py'"
            ).fetchone()
            self.assertIn("构建演示资源", summary)
        finally:
            con.close()

    def test_long_query_uses_fts_and_hits_notes(self):
        result = run_tool(QUERY, "--db", self.db, "鲸落协议")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs/guide.md", result.stdout)
        self.assertIn("【检索】", result.stdout)

    def test_short_query_falls_back_to_like(self):
        result = run_tool(QUERY, "--db", self.db, "缓存")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docs/guide.md", result.stdout)
        self.assertIn("【缓存】", result.stdout)

    def test_files_only_and_notes_only(self):
        files = run_tool(QUERY, "--db", self.db, "--files", "缓存")
        self.assertEqual(files.returncode, 0, files.stderr)
        self.assertIn("=== 文件：缓存", files.stdout)
        self.assertNotIn("=== 结论", files.stdout)

        notes = run_tool(QUERY, "--db", self.db, "--notes", "缓存")
        self.assertEqual(notes.returncode, 0, notes.stderr)
        self.assertIn("【缓存】", notes.stdout)
        self.assertNotIn("=== 文件", notes.stdout)

    def test_stats(self):
        result = run_tool(QUERY, "--db", self.db, "--stats")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("文件：7", result.stdout)
        self.assertIn("文本 6", result.stdout)
        self.assertIn("仓库：0", result.stdout)
        self.assertIn("结论：2", result.stdout)

    def test_repos_empty(self):
        result = run_tool(QUERY, "--db", self.db, "--repos")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Git 仓库（0 个）", result.stdout)

    @unittest.skipUnless(shutil.which("git"), "需要 git")
    def test_git_repository_recorded(self):
        repo = os.path.join(self.base, "gitrepo")
        os.makedirs(repo)
        write_text(os.path.join(repo, "README.md"), "# 演示仓库\n")
        subprocess.run(
            ["git", "init", "-b", "main"], cwd=repo,
            check=True, capture_output=True, timeout=60,
        )
        subprocess.run(
            ["git", "add", "."], cwd=repo,
            check=True, capture_output=True, timeout=60,
        )
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
             "commit", "-m", "initial"],
            cwd=repo, check=True, capture_output=True, timeout=60,
        )

        db = os.path.join(self.base, "repository.db")
        result = run_tool(COLLECT, "--root", repo, "--db", db)
        self.assertEqual(result.returncode, 0, result.stderr)

        con = sqlite3.connect(db)
        try:
            row = con.execute(
                "select rel_path, branch, head, dirty_count from repos"
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], ".")
            self.assertEqual(row[1], "main")
            self.assertTrue(row[2])
            self.assertEqual(row[3], 0)
        finally:
            con.close()

    def test_sql_select(self):
        result = run_tool(QUERY, "--db", self.db, "--sql", "select count(*) from files")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("7", result.stdout)

    def test_sql_write_rejected(self):
        result = run_tool(QUERY, "--db", self.db, "--sql", "delete from files")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("只允许", result.stdout + result.stderr)

    def test_missing_database(self):
        result = run_tool(QUERY, "--db", os.path.join(self.base, "不存在.db"), "任意")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("数据库不存在", result.stdout + result.stderr)

    def test_database_inside_root_is_not_indexed(self):
        inner_db = os.path.join(self.tree, "inventory.db")
        result = run_tool(
            COLLECT, "--root", self.tree, "--db", inner_db, "--no-git"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        con = sqlite3.connect(inner_db)
        try:
            self.assertEqual(
                con.execute("select count(*) from files").fetchone()[0], 7
            )
            self.assertEqual(
                con.execute(
                    "select count(*) from files where rel_path like '%inventory.db%'"
                ).fetchone()[0],
                0,
            )
        finally:
            con.close()

    def test_collect_missing_root(self):
        result = run_tool(
            COLLECT, "--root", os.path.join(self.base, "不存在目录"),
            "--db", os.path.join(self.base, "x.db"),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("不是目录", result.stdout + result.stderr)

    def test_py_compile_every_script(self):
        pyc_dir = os.path.join(self.base, "pyc")
        os.makedirs(pyc_dir, exist_ok=True)
        scripts = []
        for folder in ("tools", "tests", os.path.join("example", "demo-tree", "scripts")):
            for dirpath, _, filenames in os.walk(os.path.join(ROOT, folder)):
                for name in filenames:
                    if name.endswith(".py"):
                        scripts.append(os.path.join(dirpath, name))
        self.assertTrue(scripts)
        for index, script in enumerate(scripts):
            py_compile.compile(
                script,
                cfile=os.path.join(pyc_dir, "%02d-%s.pyc" % (index, os.path.basename(script))),
                doraise=True,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
