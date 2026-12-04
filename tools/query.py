#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查询 collect.py 建立的 SQLite 资源索引。

用法：
    python tools/query.py --db <数据库> 关键词
    python tools/query.py --db <数据库> --files [关键词]
    python tools/query.py --db <数据库> --notes [关键词]
    python tools/query.py --db <数据库> --repos
    python tools/query.py --db <数据库> --stats
    python tools/query.py --db <数据库> --sql "select ..."

说明：
    - 默认同时搜索文件与人工结论。
    - 数据库以只读方式打开，--sql 也只允许查询语句。
    - 中文短词（1 到 2 个字）会自动退回 LIKE 匹配。
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path


def configure_stdout():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def human_size(num):
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return "%d B" % int(value)
            return "%.1f %s" % (value, unit)
        value /= 1024
    return "%d B" % num


def open_database(path):
    if not os.path.isfile(path):
        raise SystemExit("数据库不存在：%s\n请先运行 tools/collect.py。" % path)
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True)
        con.execute("PRAGMA query_only=ON")
        schema = con.execute(
            "SELECT value FROM meta WHERE key='schema'"
        ).fetchone()
    except sqlite3.Error as exc:
        raise SystemExit("打不开数据库或不是本工具生成的库：%s" % exc)
    if not schema:
        raise SystemExit("数据库缺少版本信息，可能不是本工具生成的库。")
    return con


def read_meta(con):
    return dict(con.execute("SELECT key, value FROM meta").fetchall())


def like_pattern(term):
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + escaped + "%"


def build_match(term, tokenizer):
    """构造 FTS5 MATCH 表达式；返回 None 表示应退回 LIKE。"""
    term = term.strip()
    if not term:
        return None
    if tokenizer == "trigram":
        if len(term) < 3:
            return None
        return '"' + term.replace('"', '""') + '"'
    parts = [part for part in re.split(r"\s+", term) if part]
    if not parts:
        return None
    return " AND ".join('"' + part.replace('"', '""') + '"' for part in parts)


def search_files(cur, term, limit, tokenizer):
    columns = "f.rel_path, f.title, f.kind, f.mtime"
    if not term:
        return cur.execute(
            "SELECT %s FROM files f ORDER BY f.mtime DESC LIMIT ?" % columns,
            (limit,),
        ).fetchall()

    match = build_match(term, tokenizer)
    if match:
        try:
            return cur.execute(
                "SELECT %s FROM files_fts JOIN files f ON f.id = files_fts.rowid "
                "WHERE files_fts MATCH ? ORDER BY f.mtime DESC LIMIT ?" % columns,
                (match, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            pass

    pattern = like_pattern(term)
    return cur.execute(
        "SELECT %s FROM files f LEFT JOIN files_fts x ON x.rowid = f.id "
        "WHERE f.title LIKE ? ESCAPE '\\' OR f.rel_path LIKE ? ESCAPE '\\' "
        "OR f.summary LIKE ? ESCAPE '\\' OR x.body LIKE ? ESCAPE '\\' "
        "ORDER BY f.mtime DESC LIMIT ?" % columns,
        (pattern, pattern, pattern, pattern, limit),
    ).fetchall()


def search_notes(cur, term, limit):
    if not term:
        return cur.execute(
            "SELECT topic, conclusion, evidence, recorded_at FROM notes "
            "ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()
    pattern = like_pattern(term)
    return cur.execute(
        "SELECT topic, conclusion, evidence, recorded_at FROM notes "
        "WHERE topic LIKE ? ESCAPE '\\' OR conclusion LIKE ? ESCAPE '\\' "
        "OR evidence LIKE ? ESCAPE '\\' ORDER BY id LIMIT ?",
        (pattern, pattern, pattern, limit),
    ).fetchall()


def print_files(rows, title):
    print("=== %s（%d 条）===" % (title, len(rows)))
    if not rows:
        print("  无")
        return
    for rel_path, title_text, kind, mtime in rows:
        print("%s  [%s] %s" % (mtime, kind, title_text))
        print("    %s" % rel_path)


def print_notes(rows, title):
    print("=== %s（%d 条）===" % (title, len(rows)))
    if not rows:
        print("  无")
        return
    for topic, conclusion, evidence, recorded_at in rows:
        print("【%s】 %s" % (topic, recorded_at))
        print("  %s" % conclusion)
        if evidence:
            print("  证据：%s" % evidence)


def show_repos(cur):
    rows = cur.execute(
        "SELECT rel_path, branch, head, head_time, subject, dirty_count "
        "FROM repos ORDER BY rel_path"
    ).fetchall()
    print("=== Git 仓库（%d 个）===" % len(rows))
    if not rows:
        print("  无")
        return
    for rel_path, branch, head, head_time, subject, dirty_count in rows:
        print("- %s（%s）" % (rel_path, branch))
        if head:
            print("  HEAD：%s %s %s" % (head, head_time, subject))
        else:
            print("  HEAD：无提交")
        print("  未提交：%d 条" % dirty_count)


def show_stats(con):
    meta = read_meta(con)
    total, text_files, total_size = con.execute(
        "SELECT count(*), coalesce(sum(indexed), 0), coalesce(sum(size), 0) FROM files"
    ).fetchone()
    repo_count = con.execute("SELECT count(*) FROM repos").fetchone()[0]
    note_count = con.execute("SELECT count(*) FROM notes").fetchone()[0]

    print("扫描根目录：%s" % meta.get("root", ""))
    print("生成时间：%s" % meta.get("generated_at", ""))
    print("分词器：%s" % meta.get("fts_tokenizer", ""))
    print("文件：%d（文本 %d，其他 %d）" % (total, text_files, total - text_files))
    print("仓库：%d" % repo_count)
    print("结论：%d" % note_count)
    print("总大小：%s" % human_size(total_size))
    print("按类型：")
    for kind, count in con.execute(
        "SELECT kind, count(*) FROM files GROUP BY kind ORDER BY count(*) DESC, kind"
    ):
        print("  %-8s %d" % (kind, count))
    newest = con.execute(
        "SELECT mtime, rel_path FROM files ORDER BY mtime DESC LIMIT 1"
    ).fetchone()
    if newest:
        print("最新修改：%s  %s" % (newest[0], newest[1]))


def run_sql(cur, sql):
    if not re.match(r"^\s*(select|with)\b", sql, re.I):
        raise SystemExit("只允许 select 或 with 查询。")
    try:
        cursor = cur.execute(sql)
    except sqlite3.Error as exc:
        raise SystemExit("SQL 执行失败：%s" % exc)
    if cursor.description is None:
        raise SystemExit("该语句没有返回结果；只允许查询。")
    rows = cursor.fetchall()
    for row in rows:
        print(" | ".join("" if value is None else str(value) for value in row))
    if not rows:
        print("（无结果）")


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(
        description="查询 collect.py 建立的 SQLite 资源索引。",
        epilog=(
            "示例：\n"
            "  python tools/query.py --db inventory.db 部署流程\n"
            "  python tools/query.py --db inventory.db --stats\n"
            "  python tools/query.py --db inventory.db "
            "--sql \"select kind, count(*) from files group by kind\""
        ),
    )
    parser.add_argument("--db", required=True, help="collect.py 生成的数据库")
    parser.add_argument("keyword", nargs="*", help="检索词；省略时列出最近文件")
    parser.add_argument("--files", action="store_true", help="只搜文件")
    parser.add_argument("--notes", action="store_true", help="只搜人工结论")
    parser.add_argument("--repos", action="store_true", help="列出 Git 仓库")
    parser.add_argument("--stats", action="store_true", help="显示索引统计")
    parser.add_argument("--sql", help="执行只读 SQL 查询")
    parser.add_argument("--limit", type=int, default=20, help="最多返回条数，默认 20")
    args = parser.parse_args(argv)

    if args.limit < 1:
        parser.error("--limit 必须大于 0")
    mode_count = sum(bool(x) for x in (args.files, args.notes, args.repos, args.stats, args.sql))
    if mode_count > 1:
        parser.error("--files、--notes、--repos、--stats、--sql 只能选一个")
    if args.sql and args.keyword:
        parser.error("--sql 不能和检索词同时使用")

    term = " ".join(args.keyword).strip()
    con = open_database(args.db)
    cur = con.cursor()
    meta = read_meta(con)
    tokenizer = meta.get("fts_tokenizer", "unicode61")

    if args.stats:
        show_stats(con)
    elif args.repos:
        show_repos(cur)
    elif args.notes:
        title = "结论：%s" % term if term else "全部结论"
        print_notes(search_notes(cur, term, args.limit), title)
    elif args.sql:
        run_sql(cur, args.sql)
    elif args.files:
        title = "文件：%s" % term if term else "最近文件"
        print_files(search_files(cur, term, args.limit, tokenizer), title)
    else:
        title = "文件：%s" % term if term else "最近文件"
        print_files(search_files(cur, term, args.limit, tokenizer), title)
        print("")
        note_title = "结论：%s" % term if term else "全部结论"
        print_notes(search_notes(cur, term, args.limit), note_title)

    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
