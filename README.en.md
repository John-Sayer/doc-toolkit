# doc-toolkit

[简体中文](README.md) | English

A project documentation template built on one rule — **code outranks docs** — plus a local resource inventory tool. It uses only the Python standard library and never needs network access.

## What it is for

As a project grows, documentation tends to fail in three ways:

- the same status is written in several places and the copies disagree;
- decisions are discussed but never recorded, so they get re-argued months later;
- resources are scattered across directories and can only be found from memory.

This toolkit compresses project documentation into five fixed roles, then builds a queryable SQLite index over a directory tree. The core rule is simple: **when a document conflicts with source code, git history, or tests, the code wins**. Documents explain the code; they do not override it.

## Layout

| Path | Purpose |
|---|---|
| `template/` | Blank documentation template to copy into a new project |
| `tools/collect.py` | Scan a directory and rebuild the SQLite index |
| `tools/query.py` | Search files, repositories, statistics, or run read-only SQL |
| `tools/check_repo.py` | Pre-publish check for secrets, personal paths, and private terms |
| `tests/` | End-to-end collect + query tests in a temporary directory |
| `example/` | A fake project and notes file ready to scan |

## Documentation template

`template/` contains six core files. Each answers one question and does not repeat the others:

| File | Question it answers | Maintenance |
|---|---|---|
| `README.md` | How do I navigate this documentation? | Edit when structure changes |
| `BACKLOG.md` | What is still unresolved? | Delete items when done |
| `DECISIONS.md` | What is settled, and what is forbidden? | Append after a decision |
| `STATE.generated.md` | What is the current state? | Generated; never hand-edit |
| `AGENTS.md` | Where does an agent start? | Pointer only |
| `CLAUDE.md` | What rules must an agent follow? | Edit when the process changes |

`template/tasks/TEMPLATE.md` is the task-card template used by the "no card, no work" rule in `CLAUDE.md`.

### Why both AGENTS.md and CLAUDE.md

Different agent tools look for different entry filenames. `AGENTS.md` is only a pointer; the full rules live once in `CLAUDE.md`. Both entry points work, and there is no second copy to drift out of sync.

### Getting started

1. Copy the files from `template/` into your project's documentation directory.
2. Replace every `{{...}}` placeholder, especially the source repository path and branch.
3. Delete directories and example rows you do not need. Do not leave empty shells.
4. Commit the blank template once, so later changes can be rolled back.
5. For each work session, follow the reading order in `CLAUDE.md`.

## Inventory tool

### Requirements

- Python 3.9 or newer;
- SQLite with FTS5. The official Windows and macOS Python installers include it; some Linux distributions need a `libsqlite3` build with FTS5.
- No third-party packages.

### Collect

```powershell
python tools/collect.py --root . --db inventory.db
```

With a notes file and extra exclusions:

```powershell
python tools/collect.py --root . --db inventory.db --notes notes.jsonl --exclude .venv,dist
```

The collector:

- walks `--root` recursively and skips `.git`, `node_modules`, `__pycache__`, `bin`, `obj`, `dist`, `build`, and similar directories by default; add more with `--exclude`;
- records each file's relative path, extension, kind, size, modification time, title, and summary;
- indexes the truncated body of text files up to 1 MiB; binary files get metadata only;
- records branch, HEAD, subject, and uncommitted count for each `.git` repository; disable with `--no-git`;
- optionally imports a JSONL notes file;
- **rebuilds the database on every run** instead of appending. Use a different `--db` path to keep an older snapshot;
- automatically skips the database file if it sits inside the scanned tree.

Each line of the notes file is one JSON object:

```json
{"topic": "Cache location", "conclusion": "The offline cache lives in local SQLite.", "evidence": "docs/architecture.md"}
```

### Query

```powershell
# Search files and notes together
python tools/query.py --db inventory.db "deployment flow"

# Files only / notes only
python tools/query.py --db inventory.db --files config
python tools/query.py --db inventory.db --notes cache

# Repository state and index statistics
python tools/query.py --db inventory.db --repos
python tools/query.py --db inventory.db --stats

# Read-only SQL
python tools/query.py --db inventory.db --sql "select kind, count(*) from files group by kind"
```

Chinese search note: the default FTS5 tokenizer is `trigram`, so a query needs **at least three characters** to use the full-text index. One- and two-character queries fall back to `LIKE`. If SQLite lacks the `trigram` tokenizer, the collector falls back to `unicode61`, which matches whole tokens.

### Database schema

| Table | Contents |
|---|---|
| `meta` | Scan root, generation time, counts, tokenizer, and other metadata |
| `files` | Path, kind, size, timestamp, title, and summary for every file |
| `files_fts` | Full-text index over title, relative path, and body; `rowid` matches `files.id` |
| `repos` | Git branch, HEAD, subject, and uncommitted count |
| `notes` | Topic, conclusion, evidence, and recording time |

The schema is intentionally small and can be queried directly. `--sql` accepts only `select` or `with`, and the connection is opened read-only.

### Example

A fake project is included. Its content is Chinese, so the example query is too: `鲸落协议` is the fixed demo term defined in `docs/getting-started.md`, and it hits one file and one note.

```powershell
python tools/collect.py --root example/demo-tree --db example/inventory.db --notes example/notes.jsonl
python tools/query.py --db example/inventory.db "鲸落协议"
python tools/query.py --db example/inventory.db --stats
```

`example/inventory.db` is ignored by git.

## Tests

```powershell
python -m unittest discover -s tests -v
python tools/check_repo.py
```

The tests create a temporary directory whose name contains Chinese characters and a space, fill it with Markdown, Python, CSV, binary, and JSONL files, then:

- run `collect.py` and check the exit code, the database file, and table contents;
- run `query.py` for long-query full-text search, short-query fallback, notes search, statistics, and read-only SQL;
- verify that `--sql` rejects writes;
- verify that a database placed inside the scanned root does not index itself;
- run `py_compile` over every script.

All tests should pass.

## Pre-publish check

`tools/check_repo.py` looks for secret fields, personal directories, and binary files. Its built-in rules are generic. Machine-specific project names or paths go into `tools/*.local.txt`, which is ignored by git. Rules can also live outside the repository:

```powershell
$env:CHECK_REPO_LOCAL_DIR = Join-Path $HOME "private/doc-toolkit"
python tools/check_repo.py
```

## Not included

- **No `build_index.py` and no semantic search.** Vector search belongs to the separate `author-archive-rag` project. This toolkit only does deterministic inventory and keyword lookup.
- **No server connections, uploads, or remote scans.** Everything runs locally.
- **No automatic git commits.** Collection only writes the database given by `--db`.
- **No replacement for the source repository's tests.** The template constrains documentation; code quality remains the job of the code repository.

## Known limitations

- Exclusions match directory names exactly; wildcards are not supported.
- Symbolic links are recorded but not followed.
- Text files larger than `--max-bytes` get metadata only, with no body index.
- Git state is a snapshot taken at collection time.
- The database stores absolute paths and up to 200,000 characters of body text per file. It may contain sensitive material; do not commit or share it.

## License

Apache License 2.0. See [LICENSE](LICENSE). Attribution notes are in [NOTICE](NOTICE).
