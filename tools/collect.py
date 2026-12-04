#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描目录，把文件、Git 仓库与人工结论写入 SQLite，供 query.py 检索。

用法：
    python tools/collect.py --root <目录> --db <数据库路径> [选项]

选项：
    --root DIR       要扫描的根目录（必填）
    --db PATH        SQLite 输出路径（必填；已存在则整库覆盖）
    --notes FILE     结论文件，JSONL，每行一个对象
    --exclude LIST   额外排除的目录名，逗号分隔，可重复
    --max-bytes N    单个文本文件的读取上限，默认 1048576
    --no-git         不读取 Git 仓库状态
    --quiet          不打印汇总

设计原则：
    - 只读扫描：不修改被扫描目录中的任何文件。
    - 每次重建：结果不叠加历史；要保留旧版本就换一个 --db。
    - 文件仍在原处：数据库只存路径、摘要和截断后的正文。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime

TOOL_VERSION = "1.0"
SCHEMA_VERSION = 1
MAX_BODY_CHARS = 200_000

DOC_EXTS = {
    ".md", ".markdown", ".mdown", ".txt", ".rst", ".adoc", ".org",
}
SCRIPT_EXTS = {
    ".py", ".ps1", ".psm1", ".sh", ".bash", ".zsh", ".cmd", ".bat",
    ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".rb", ".pl", ".lua",
    ".go", ".rs", ".java", ".cs", ".c", ".h", ".cpp", ".hpp",
}
CONFIG_EXTS = {
    ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".xml", ".html", ".htm", ".css", ".env",
}
DATA_EXTS = {
    ".csv", ".tsv", ".sql", ".db", ".sqlite", ".sqlite3", ".parquet",
}
MEDIA_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".mp4", ".mkv",
    ".mov", ".webm", ".avi",
}
BINARY_EXTS = {
    ".exe", ".dll", ".so", ".dylib", ".pdb", ".lib", ".a", ".o", ".obj",
    ".bin", ".dat", ".zip", ".7z", ".rar", ".gz", ".bz2", ".xz", ".tar",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".ttf", ".otf", ".woff", ".woff2", ".iso", ".img",
}
TEXT_EXTS = DOC_EXTS | SCRIPT_EXTS | CONFIG_EXTS | DATA_EXTS

DEFAULT_EXCLUDES = [
    ".git", ".hg", ".svn",
    "node_modules", "__pycache__", ".venv", "venv", "env",
    "bin", "obj", "dist", "build", "target", "out",
    ".idea", ".vscode", ".tox", ".mypy_cache", ".pytest_cache",
    ".next", ".nuxt", ".cache", "coverage",
]


def configure_stdout():
    """在 Windows 管道或旧控制台下尽量稳定输出中文。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def classify(ext):
    if ext in DOC_EXTS:
        return "doc"
    if ext in SCRIPT_EXTS:
        return "script"
    if ext in CONFIG_EXTS:
        return "config"
    if ext in DATA_EXTS:
        return "data"
    if ext in MEDIA_EXTS:
        return "media"
    if ext in BINARY_EXTS:
        return "binary"
    return "other"


def human_size(num):
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return "%d B" % int(value)
            return "%.1f %s" % (value, unit)
        value /= 1024
    return "%d B" % num


def first_comment(text, ext):
    """从脚本头部取一句用途，兼容 Python、PowerShell 与常见注释。"""
    if ext == ".py":
        match = re.match(r"[ \t]*(?:#[^\n]*\n|[ \t]*\n)*[ \t]*(?:\"\"\"|''')", text)
        if match:
            quote = text[match.end() - 3:match.end()]
            end = text.find(quote, match.end())
            if end > match.end():
                body = " ".join(
                    line.strip() for line in text[match.end():end].splitlines()
                    if line.strip()
                )
                if body:
                    return body[:400]

    if ext in (".ps1", ".psm1"):
        block = re.search(r"<#(.*?)#>", text, re.S)
        if block:
            lines = [line.strip() for line in block.group(1).splitlines()]
            for index, line in enumerate(lines):
                if re.match(r"^\.SYNOPSIS\b", line, re.I):
                    for nxt in lines[index + 1:index + 6]:
                        if nxt:
                            return nxt[:400]
            for line in lines:
                if line and not line.startswith("."):
                    return line.lstrip("#").strip()[:400]

    block = re.search(r"/\*(.*?)\*/", text, re.S)
    if block:
        body = " ".join(
            line.strip().lstrip("*").strip()
            for line in block.group(1).splitlines()
            if line.strip()
        )
        if len(body) > 3:
            return body[:400]

    for line in text.splitlines()[:80]:
        stripped = line.strip()
        if stripped.startswith("#!"):
            continue
        for prefix in ("#", "//", ";"):
            if stripped.startswith(prefix):
                body = stripped.lstrip(prefix).strip()
                if body and not body.startswith("-*-"):
                    return body[:400]
    return ""


def extract_title_summary(text, ext, name):
    """标题优先取 Markdown 一级标题；摘要取正文首句或脚本头注释。"""
    lines = text.splitlines()
    title = ""

    if ext in (".md", ".markdown", ".mdown"):
        for line in lines:
            if line.startswith("# "):
                title = line[2:].strip()
                break
    elif ext in (".html", ".htm"):
        match = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
        if match:
            title = re.sub(r"\s+", " ", match.group(1)).strip()

    comment = first_comment(text, ext)
    if not title and comment:
        title = comment.splitlines()[0].strip()
    if not title:
        for line in lines:
            stripped = line.strip()
            if stripped:
                title = stripped.lstrip("#;/*").strip()
                break
    title = (title or name)[:120]

    summary = ""
    if ext in DOC_EXTS:
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped and set(stripped) <= set("=-~^"):
                continue
            if stripped == title:
                continue
            summary = stripped.lstrip(">-*+ ").strip()
            if summary:
                break
    if not summary and comment:
        summary = " ".join(comment.split())

    return title, summary[:200]


def describe_file(path, rel_path, max_bytes):
    size = os.path.getsize(path)
    mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S")
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    kind = classify(ext)
    title = name
    summary = ""
    body = ""
    indexed = 0

    if os.path.islink(path):
        kind = "link"
    elif ext in TEXT_EXTS and size <= max_bytes:
        try:
            with open(path, "rb") as handle:
                raw = handle.read(max_bytes)
        except OSError:
            raw = b""
        if raw and b"\x00" not in raw[:4096]:
            text = raw.decode("utf-8", errors="replace")
            body = text[:MAX_BODY_CHARS]
            title, summary = extract_title_summary(text, ext, name)
            indexed = 1

    return {
        "path": path,
        "rel_path": rel_path,
        "name": name,
        "ext": ext,
        "kind": kind,
        "size": size,
        "mtime": mtime,
        "title": title,
        "summary": summary,
        "body": body,
        "indexed": indexed,
    }


def is_database_file(path, db_abs):
    candidate = os.path.normcase(os.path.abspath(path))
    return candidate in {
        db_abs,
        db_abs + ".tmp",
        db_abs + "-wal",
        db_abs + "-shm",
        db_abs + "-journal",
    }


def scan(root, excludes, db_path, max_bytes):
    records = []
    repo_dirs = []
    db_abs = os.path.normcase(os.path.abspath(db_path))

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if ".git" in dirnames or ".git" in filenames:
            repo_dirs.append(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d not in excludes)

        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if is_database_file(path, db_abs):
                continue
            rel_path = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                records.append(describe_file(path, rel_path, max_bytes))
            except OSError as exc:
                print("跳过无法读取的文件 %s：%s" % (path, exc), file=sys.stderr)

    return records, sorted(set(repo_dirs))


def git_output(repo, *args):
    try:
        result = subprocess.run(
            ["git", "-C", repo, "-c", "core.quotepath=false"] + list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def read_repo(repo, root):
    rel_path = os.path.relpath(repo, root).replace(os.sep, "/") or "."
    branch = git_output(repo, "rev-parse", "--abbrev-ref", "HEAD") or "(无提交)"
    head = ""
    head_time = ""
    subject = ""
    line = git_output(repo, "log", "-1", "--format=%h%x09%ad%x09%s", "--date=short")
    if line:
        parts = line.split("\t", 2)
        head = parts[0] if len(parts) > 0 else ""
        head_time = parts[1] if len(parts) > 1 else ""
        subject = parts[2] if len(parts) > 2 else ""
    dirty = git_output(repo, "status", "--porcelain")
    dirty_count = len([line for line in dirty.splitlines() if line.strip()]) if dirty else 0

    return {
        "path": repo,
        "rel_path": rel_path,
        "branch": branch,
        "head": head,
        "head_time": head_time,
        "subject": subject,
        "dirty_count": dirty_count,
    }


def load_notes(path, recorded_at):
    notes = []
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            for lineno, line in enumerate(handle, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise SystemExit("结论文件第 %d 行不是合法 JSON：%s" % (lineno, exc))
                if not isinstance(item, dict):
                    raise SystemExit("结论文件第 %d 行必须是 JSON 对象" % lineno)
                topic = str(item.get("topic", "")).strip()
                conclusion = str(item.get("conclusion", "")).strip()
                evidence = str(item.get("evidence", "")).strip()
                if not topic or not conclusion:
                    raise SystemExit("结论文件第 %d 行缺少 topic 或 conclusion" % lineno)
                notes.append({
                    "topic": topic,
                    "conclusion": conclusion,
                    "evidence": evidence,
                    "recorded_at": recorded_at,
                })
    except OSError as exc:
        raise SystemExit("读不到结论文件 %s：%s" % (path, exc))
    return notes


def create_schema(con):
    con.executescript(
        """
        CREATE TABLE meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE files (
            id       INTEGER PRIMARY KEY,
            path     TEXT NOT NULL,
            rel_path TEXT NOT NULL UNIQUE,
            name     TEXT NOT NULL,
            ext      TEXT NOT NULL,
            kind     TEXT NOT NULL,
            size     INTEGER NOT NULL,
            mtime    TEXT NOT NULL,
            title    TEXT NOT NULL,
            summary  TEXT NOT NULL,
            indexed  INTEGER NOT NULL
        );
        CREATE INDEX idx_files_kind ON files(kind);
        CREATE INDEX idx_files_mtime ON files(mtime);
        CREATE TABLE repos (
            path        TEXT PRIMARY KEY,
            rel_path    TEXT NOT NULL,
            branch      TEXT NOT NULL,
            head        TEXT NOT NULL,
            head_time   TEXT NOT NULL,
            subject     TEXT NOT NULL,
            dirty_count INTEGER NOT NULL
        );
        CREATE TABLE notes (
            id          INTEGER PRIMARY KEY,
            topic       TEXT NOT NULL,
            conclusion  TEXT NOT NULL,
            evidence    TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );
        """
    )
    try:
        con.execute(
            "CREATE VIRTUAL TABLE files_fts USING fts5("
            "title, rel_path, body, tokenize='trigram')"
        )
        tokenizer = "trigram"
    except sqlite3.OperationalError:
        try:
            con.execute(
                "CREATE VIRTUAL TABLE files_fts USING fts5(title, rel_path, body)"
            )
            tokenizer = "unicode61"
        except sqlite3.OperationalError as exc:
            raise SystemExit(
                "当前 Python 的 SQLite 没有启用 FTS5（%s）。"
                "请换用官方 Python，或安装带 FTS5 的 SQLite。" % exc
            )
    return tokenizer


def build_db(db_path, root, records, repos, notes, tokenizer_holder, max_bytes, generated_at):
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)

    temp_path = db_path + ".tmp"
    for stale in (temp_path, temp_path + "-wal", temp_path + "-shm", temp_path + "-journal"):
        if os.path.exists(stale):
            os.remove(stale)

    con = sqlite3.connect(temp_path)
    try:
        tokenizer = create_schema(con)
        tokenizer_holder.append(tokenizer)

        for record in records:
            cursor = con.execute(
                "INSERT INTO files"
                " (path, rel_path, name, ext, kind, size, mtime, title, summary, indexed)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    record["path"], record["rel_path"], record["name"], record["ext"],
                    record["kind"], record["size"], record["mtime"], record["title"],
                    record["summary"], record["indexed"],
                ),
            )
            con.execute(
                "INSERT INTO files_fts (rowid, title, rel_path, body) VALUES (?,?,?,?)",
                (cursor.lastrowid, record["title"], record["rel_path"], record["body"]),
            )

        for repo in repos:
            con.execute(
                "INSERT INTO repos"
                " (path, rel_path, branch, head, head_time, subject, dirty_count)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    repo["path"], repo["rel_path"], repo["branch"], repo["head"],
                    repo["head_time"], repo["subject"], repo["dirty_count"],
                ),
            )

        for note in notes:
            con.execute(
                "INSERT INTO notes (topic, conclusion, evidence, recorded_at)"
                " VALUES (?,?,?,?)",
                (
                    note["topic"], note["conclusion"], note["evidence"],
                    note["recorded_at"],
                ),
            )

        meta = {
            "schema": str(SCHEMA_VERSION),
            "tool": "doc-toolkit-collect",
            "tool_version": TOOL_VERSION,
            "root": os.path.abspath(root),
            "generated_at": generated_at,
            "files": str(len(records)),
            "text_files": str(sum(1 for record in records if record["indexed"])),
            "repos": str(len(repos)),
            "notes": str(len(notes)),
            "fts_tokenizer": tokenizer,
            "max_bytes": str(max_bytes),
        }
        con.executemany("INSERT INTO meta (key, value) VALUES (?,?)", meta.items())
        con.commit()
    except BaseException:
        con.close()
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise
    con.close()

    for stale in (db_path + "-wal", db_path + "-shm", db_path + "-journal"):
        if os.path.exists(stale):
            os.remove(stale)
    os.replace(temp_path, db_path)


def main(argv=None):
    configure_stdout()
    parser = argparse.ArgumentParser(
        description="扫描目录并重建 SQLite 资源索引。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python tools/collect.py --root . --db inventory.db\n"
            "  python tools/collect.py --root . --db inventory.db "
            "--notes notes.jsonl --exclude .venv,dist"
        ),
    )
    parser.add_argument("--root", required=True, help="要扫描的根目录")
    parser.add_argument("--db", required=True, help="SQLite 输出路径，已存在则覆盖")
    parser.add_argument("--notes", help="JSONL 结论文件")
    parser.add_argument("--exclude", action="append", default=[],
                        help="额外排除的目录名，逗号分隔，可重复")
    parser.add_argument("--max-bytes", type=int, default=1024 * 1024,
                        help="单个文本文件的读取上限，默认 1048576")
    parser.add_argument("--no-git", action="store_true", help="不读取 Git 仓库状态")
    parser.add_argument("--quiet", action="store_true", help="不打印汇总")
    args = parser.parse_args(argv)

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        parser.error("--root 不是目录：%s" % root)
    if args.max_bytes < 1:
        parser.error("--max-bytes 必须大于 0")

    excludes = set(DEFAULT_EXCLUDES)
    for item in args.exclude:
        excludes.update(part.strip() for part in item.split(",") if part.strip())

    db_path = os.path.abspath(args.db)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    records, repo_dirs = scan(root, excludes, db_path, args.max_bytes)
    repos = [] if args.no_git else [read_repo(repo, root) for repo in repo_dirs]
    notes = load_notes(args.notes, generated_at) if args.notes else []

    tokenizer_holder = []
    build_db(
        db_path, root, records, repos, notes, tokenizer_holder,
        args.max_bytes, generated_at,
    )

    if not args.quiet:
        text_count = sum(1 for record in records if record["indexed"])
        print(
            "已索引 %d 个文件（文本 %d，其他 %d），%d 个 Git 仓库，%d 条结论。"
            % (len(records), text_count, len(records) - text_count, len(repos), len(notes))
        )
        print("数据库：%s" % db_path)
        print("分词器：%s" % tokenizer_holder[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
