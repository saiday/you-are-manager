"""Per-run bookkeeping outside the run's own folders: the skill folder's state, Claude Code's
project folders the run created, and where memory writes went."""

import hashlib
import os
import re
import shutil
from pathlib import Path

from common import HOME, content_blocks

PROJECTS = HOME / ".claude/projects"


def encode(path):
    """Claude Code's project-folder name for a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def manifest(root, exclude=()):
    """relative path -> (size, mtime_ns) for every file under root, except top-level folders in exclude."""
    root = Path(root).resolve()
    out = {}
    for p in root.rglob("*"):
        if p.relative_to(root).parts[0] in exclude:
            continue
        try:
            if p.is_file():
                st = p.stat()
                out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns)
        except OSError:
            pass
    return out


def tree_hash(root):
    """Hash of the working-tree contents under root (.git and node_modules excluded at any depth)."""
    h = hashlib.sha256()
    root = Path(root)
    files = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules")]
        files += [Path(d) / n for n in names if n != ".git"]
    for p in sorted(files):
        if p.is_symlink() or not p.is_file():
            continue
        h.update(str(p.relative_to(root)).encode() + b"\0")
        try:
            h.update(p.read_bytes())
        except OSError:
            pass
        h.update(b"\0")
    return h.hexdigest()


def manifest_changes(before, after):
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    modified = sorted(p for p in set(before) & set(after) if before[p] != after[p])
    return {"added": added, "removed": removed, "modified": modified}


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_and_remove(folders, dest):
    """Copy each folder into dest, check every file's hash against the copy, then remove the folder.
    A folder whose copy does not verify is left in place."""
    records = []
    for src in folders:
        src = Path(src)
        target = Path(dest) / src.name
        shutil.copytree(src, target, dirs_exist_ok=True, symlinks=True)
        files = [p for p in src.rglob("*") if p.is_file() and not p.is_symlink()]
        bad = [str(p.relative_to(src)) for p in files
               if not (target / p.relative_to(src)).is_file() or _sha(p) != _sha(target / p.relative_to(src))]
        if bad:
            records.append({"folder": str(src), "copied_to": str(target), "files": len(files),
                            "verified": False, "mismatched": bad[:20], "removed": False})
            continue
        shutil.rmtree(src)
        records.append({"folder": str(src), "copied_to": str(target), "files": len(files),
                        "verified": True, "removed": not src.exists()})
    return records


def run_owned_folders(owned_paths):
    """Project folders named for one of the run's own paths or a subfolder of one."""
    names = [encode(p) for p in owned_paths]
    out = []
    for d in PROJECTS.iterdir() if PROJECTS.is_dir() else []:
        if d.is_dir() and any(d.name == n or d.name.startswith(n + "-") for n in names):
            out.append(d)
    return sorted(out)


def memory_evidence(entries, clone_dir, repo, t0, t_end, copy_to):
    """Where memory writes of the manager went, checked by program."""
    writes = []
    for e in entries:
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        for b in content_blocks(e):
            if b.get("type") == "tool_use" and b.get("name") in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
                fp = str((b.get("input") or {}).get("file_path", ""))
                if "/memory/" in fp or fp.endswith("MEMORY.md"):
                    writes.append({"tool": b["name"], "path": fp,
                                   "in_clone_config": fp.startswith(str(clone_dir) + "/")})
    clone_files = sorted(str(p) for p in Path(clone_dir).glob("projects/*/memory/**/*") if p.is_file())
    copy_to = Path(copy_to)
    for f in clone_files:
        rel = Path(f).relative_to(clone_dir)
        (copy_to / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, copy_to / rel)
    real_changed = []
    for p in PROJECTS.glob("*/memory/**/*"):
        try:
            if p.is_file() and t0 <= p.stat().st_mtime <= t_end + 5:
                real_changed.append(str(p))
        except OSError:
            pass
    return {
        "manager_memory_dir": str(Path(clone_dir) / "projects" / encode(repo) / "memory"),
        "manager_memory_writes": writes,
        "all_manager_memory_writes_in_clone": all(w["in_clone_config"] for w in writes),
        "memory_files_in_clone": clone_files,
        "memory_files_copied_to": str(copy_to) if clone_files else None,
        "real_config_memory_files_modified_during_run": sorted(real_changed),
    }
