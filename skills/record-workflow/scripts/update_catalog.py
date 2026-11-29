#!/usr/bin/env python3
"""将 Git 标签和固定版本的成品入口写入 Obsidian 清单。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import quote


DEFAULT_CONFIG = Path.home() / ".config/record-workflow/catalog.json"
START = "<!-- record-workflow:versions -->"
END = "<!-- /record-workflow:versions -->"
HEADER = "## 后续归档版本\n\n| 项目 | 版本 | 提交 | 成品 |\n| --- | --- | --- | --- |"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:20]


def cell(value):
    return re.sub(r"([\\`*_{}\[\]<>|])", r"\\\1", " ".join(value.splitlines()))


def sort_key(row):
    return [int(s) if i % 2 else s.casefold() for i, s in enumerate(re.split(r"(\d+)", row))]


def update_note(path, key, commit, row):
    original = path.read_text(encoding="utf-8") if path.exists() else "# 项目与版本清单\n"
    if START not in original and END not in original:
        original += f"\n{START}\n{HEADER}\n{END}\n"
    if original.count(START) != 1 or original.count(END) != 1:
        raise ValueError(f"清单的自动更新区域标记不完整，请检查 {path}")
    before, block = original.split(START)
    body, after = block.split(END)
    if not body.startswith("\n" + HEADER + "\n"):
        raise ValueError(f"清单的表头发生变化，请检查 {path}")
    rows = body[len(HEADER) + 2:].splitlines()
    marker = f"<!-- rw:{key}:"
    for index, old in enumerate(rows):
        if marker in old:
            if not old.endswith(f"{marker}{commit} -->"):
                raise ValueError("已有同名版本指向不同提交，请使用新标签")
            rows[index] = row
            break
    else:
        rows.append(row)
    table = "\n".join([HEADER, *sorted(rows, key=sort_key)])
    return f"{before}{START}\n{table}\n{END}{after}"


def group_name(args, config, repo):
    known = config.get("project_groups", {}).get(str(repo))
    archive = config.get("archive_root")
    if archive:
        base = Path(archive).expanduser().resolve()
        if base in repo.parents and len(repo.relative_to(base).parts) > 1:
            known = repo.relative_to(base).parts[0]
    group = args.group or known
    if known and group != known:
        raise ValueError(f"此项目已归入 {known}，请先迁移项目再改变分组")
    if group and (group in {".", ".."} or re.search(r'[\\/:*?"<>|#^\[\]\x00-\x1f]', group)
                  or group.startswith(".") or group.strip() != group):
        raise ValueError("分组名称需要是可用的单层文件夹名称")
    if archive and not group:
        raise ValueError("请使用 --group 指定该项目的归档分组")
    return group


def group_notes(index, directory, group, key, commit, row):
    note = directory / group / "项目与版本.md"
    relative = os.path.relpath(note, index.parent).replace(os.sep, "/")
    link = f"- [{cell(group)}]({quote(relative)})"
    first = "<!-- record-workflow:groups -->"
    last = "<!-- /record-workflow:groups -->"
    text = index.read_text(encoding="utf-8") if index.exists() else "# 项目与版本清单\n"
    if first not in text and last not in text:
        text += f"\n## 项目分组\n\n{first}\n{last}\n"
    if text.count(first) != 1 or text.count(last) != 1:
        raise ValueError(f"请检查分组导航标记 {index}")
    before, rest = text.split(first)
    links, after = rest.split(last)
    lines = sorted(set(links.strip().splitlines()) | {link}, key=sort_key)
    body = update_note(note, key, commit, row)
    if not note.exists():
        body = body.replace("# 项目与版本清单", f"# {group} · 项目与版本", 1)
    return {note: body, index: before + first + "\n" + "\n".join(lines) + "\n" + last + after}


def write_note(path, content):
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".rw-", delete=False,
                                     mode="w", encoding="utf-8") as handle:
        tmp = Path(handle.name)
        try:
            handle.write(content)
        except BaseException:
            handle.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if path.exists():
            tmp.chmod(path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def update(args, config, views):
    repo = Path(git(args.repo, "rev-parse", "--show-toplevel")).resolve()
    git(repo, "check-ref-format", f"refs/tags/{args.tag}")
    commit = git(repo, "rev-parse", "--verify", f"refs/tags/{args.tag}^{{commit}}")
    entry = Path(args.entry)
    if entry.is_absolute() or ".." in entry.parts or not entry.parts:
        raise ValueError("--entry 需要仓库内的相对文件路径")
    item = git(repo, "--literal-pathspecs", "ls-tree", commit, "--", entry.as_posix())
    if not item.startswith(("100644 blob ", "100755 blob ")):
        raise ValueError(f"在该版本中找不到常规文件 {entry}")
    identity = digest(str(repo))
    dest = views / identity / commit
    if repo == views or repo in views.parents:
        raise ValueError("请把 versions 目录设在项目仓库之外")
    key = digest(f"{repo}\0{args.tag}")
    target = dest / entry
    row = (f"| [{cell(args.project or repo.name)}]({repo.as_uri()}) | {cell(args.tag)} | "
           f"`{commit[:8]}` | [打开{cell(entry.suffix.lstrip('.') or '文件')}]({target.as_uri()}) | "
           f"<!-- rw:{key}:{commit} -->")
    paths = {Path(config[k]).expanduser().resolve() for k in ("index", "mirror") if config.get(k)}
    group = group_name(args, config, repo)
    notes = {}
    for path in paths:
        if group:
            directory = path.parent
            if config.get("archive_root") and config.get("mirror") and path == Path(config["mirror"]).expanduser().resolve():
                directory = Path(config["archive_root"]).expanduser().resolve()
            notes.update(group_notes(path, directory, group, key, commit, row))
        else:
            notes[path] = update_note(path, key, commit, row)
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        git(repo, "worktree", "add", "--quiet", "--detach", str(dest), commit)
    if (Path(git(dest, "rev-parse", "--show-toplevel")).resolve() != dest
            or git(dest, "rev-parse", "HEAD") != commit
            or git(dest, "status", "--porcelain", "--untracked-files=normal")):
        raise ValueError(f"版本预览已被改动，请先检查 {dest}")
    if not target.is_file() or target.resolve() != target:
        raise ValueError(f"版本预览缺少成品 {entry}")
    with target.open("rb") as f:
        if f.read(50).startswith(b"version https://git-lfs.github.com/spec/v1"):
            raise ValueError(f"成品仍是 LFS 指针，请先取回 {dest} 对应版本的资源")
    for path, content in notes.items():
        write_note(path, content)
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--project")
    parser.add_argument("--group", help="本地归档和 Obsidian 共用的项目分组")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if not config.get("index") or not config.get("versions"):
        raise ValueError("配置需要 index（清单）和 versions（固定版本目录）")
    views = Path(config["versions"]).expanduser().resolve()
    views.mkdir(parents=True, exist_ok=True)
    # 同一份个人清单可能由几个项目同时归档。
    with (views / ".catalog.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        update(args, config, views)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
