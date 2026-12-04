#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布前检查：密钥、个人路径、二进制文件与可选私有词。

公开仓库本身不含私有模式。要检查本机特有的路径或无关项目名称，
在 tools/ 下建立这两个文件（已被 .gitignore 忽略）：

    private_patterns.local.txt   每行一个正则表达式
    terms.local.txt              每行一个字面词

也可以把它们放在仓库外，用环境变量指定目录：

    $env:CHECK_REPO_LOCAL_DIR = Join-Path $HOME "private/doc-toolkit"
    python tools/check_repo.py

以 # 开头的行会被忽略；*.local.txt 文件本身不参与扫描。
发现任何问题时退出码为 1。

用法：
    python tools/check_repo.py
"""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "obj", "bin", "build", "dist",
    "logs", "data", "downloads", ".pytest_cache", ".mypy_cache",
}
SKIP_FILES = {"tools/check_repo.py"}
LOCAL_SUFFIX = ".local.txt"
LOCAL_DIR = os.environ.get("CHECK_REPO_LOCAL_DIR") or os.path.join(ROOT, "tools")

SECRET_JSON = re.compile(
    r'(?i)"(api[_-]?key|secret|token|password|appid)"\s*:\s*"([^"]*)"'
)
SECRET_INI = re.compile(
    r"(?im)^\s*(api[_-]?key|apikey|secret|token|password|appid)\s*=\s*(\S+)"
)
LOCAL_PATH = re.compile(r"(?i)([A-Z]:[\\/]Users[\\/]|OneDrive)")
PLACEHOLDER_VALUES = {
    "", "YOUR_API_KEY", "YOUR_APPID", "YOUR_TOKEN", "your-api-key", "your-appid",
    "touristappid", "wx0000000000000000", "changeme", "<token>", "<key>",
}

BINARY_EXT = {
    ".exe", ".dll", ".pdb", ".gguf", ".onnx", ".bin",
    ".png", ".jpg", ".jpeg", ".gif", ".zip", ".7z", ".rar",
    ".mp3", ".mp4", ".wav",
}
IGNORED_EXT = {
    ".db", ".db-wal", ".db-shm", ".db-journal",
    ".sqlite", ".sqlite3", ".pyc", ".pyo",
}
MAX_BYTES = 1024 * 1024


def configure_stdout():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def load_lines(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return [
                line.strip()
                for line in handle
                if line.strip() and not line.lstrip().startswith("#")
            ]
    except OSError:
        return []


PRIVATE_PATTERNS = []
for pattern in load_lines(os.path.join(LOCAL_DIR, "private_patterns.local.txt")):
    try:
        PRIVATE_PATTERNS.append(re.compile(pattern, re.I))
    except re.error as exc:
        print("警告：私有正则无效 %r：%s" % (pattern, exc))

TERMS = []
for term in load_lines(os.path.join(LOCAL_DIR, "terms.local.txt")):
    if term.isascii():
        TERMS.append(re.compile(r"\b" + re.escape(term) + r"\b", re.I))
    else:
        TERMS.append(re.compile(re.escape(term), re.I))

hits = []


def add(rel, lineno, kind, detail):
    hits.append((rel, lineno, kind, detail))


def main():
    configure_stdout()
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            if rel in SKIP_FILES or rel.endswith(LOCAL_SUFFIX):
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in IGNORED_EXT:
                continue
            if ext in BINARY_EXT:
                add(rel, 0, "binary", ext)
                continue
            if size > MAX_BYTES:
                add(rel, 0, "large", "%d bytes" % size)
                continue
            try:
                with open(path, encoding="utf-8", errors="ignore") as handle:
                    lines = handle.read().splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, 1):
                match = SECRET_JSON.search(line)
                if match and match.group(2).strip() not in PLACEHOLDER_VALUES:
                    add(rel, lineno, "secret", line.strip()[:140])
                match = SECRET_INI.search(line)
                if match and match.group(2).strip() not in PLACEHOLDER_VALUES:
                    add(rel, lineno, "secret", line.strip()[:140])
                if LOCAL_PATH.search(line):
                    add(rel, lineno, "local-path", line.strip()[:140])
                if any(pattern.search(line) for pattern in PRIVATE_PATTERNS):
                    add(rel, lineno, "private-pattern", line.strip()[:140])
                if any(term.search(line) for term in TERMS):
                    add(rel, lineno, "private-term", line.strip()[:140])

    if hits:
        for rel, lineno, kind, detail in hits:
            print("%s:%d: [%s] %s" % (rel, lineno, kind, detail))
        print("\n发现 %d 个问题。" % len(hits))
        return 1

    if not PRIVATE_PATTERNS and not TERMS:
        print("OK：没有发现密钥或通用个人路径。")
        print("未找到本机私有规则文件，私有词检查已跳过。")
    else:
        print("OK：没有发现密钥、个人路径或私有词。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
