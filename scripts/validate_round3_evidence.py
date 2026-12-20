"""Capture read-only repository and evidence invariants for the Round 3 smoke run."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def repository_identity(repo: Path) -> dict[str, Any]:
    status = git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    return {
        "head": git(repo, "rev-parse", "HEAD").strip(),
        "head_tree": git(repo, "rev-parse", "HEAD^{tree}").strip(),
        "index_tree": git(repo, "write-tree").strip(),
        "history": git(repo, "rev-list", "--all"),
        "status_porcelain_v1_all_untracked": status,
        "worktree_diff_sha256": hashlib.sha256(git(repo, "diff", "--binary").encode()).hexdigest(),
        "index_diff_sha256": hashlib.sha256(
            git(repo, "diff", "--cached", "--binary").encode()
        ).hexdigest(),
    }


def evidence_hashes(paths: list[Path]) -> dict[str, dict[str, str | int]]:
    result: dict[str, dict[str, str | int]] = {}
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Required immutable evidence is missing: {path}")
        result[str(path)] = {"sha256": sha256(path), "size": path.stat().st_size}
    return result


def run_logged(arguments: list[str], cwd: Path, environment: dict[str, str], log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8", newline="") as log:
        log.write("$ " + " ".join(arguments) + "\n")
        log.flush()
        result = subprocess.run(
            arguments,
            cwd=cwd,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        log.write(result.stdout)
        if result.stdout and not result.stdout.endswith("\n"):
            log.write("\n")
        log.write(f"[exit code: {result.returncode}]\n")
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--immutable-evidence", action="append", default=[], type=Path)
    parser.add_argument("--write-initial", action="store_true")
    args = parser.parse_args()

    repo = args.repo.resolve()
    evidence_dir = args.evidence_dir.resolve()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    state_path = evidence_dir / "repository-invariants.json"
    current = {
        "repository": repository_identity(repo),
        "immutable_evidence": evidence_hashes([path.resolve() for path in args.immutable_evidence]),
        "tmpdir": os.environ.get("TMPDIR"),
    }
    if args.write_initial:
        if state_path.exists():
            raise FileExistsError(f"Refusing to overwrite invariant baseline: {state_path}")
        state_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Initial repository/evidence identity captured: {state_path}")
        return 0

    if not state_path.is_file():
        raise FileNotFoundError(f"Invariant baseline is missing: {state_path}")
    initial = json.loads(state_path.read_text(encoding="utf-8"))
    comparison = {
        "repository_unchanged": current["repository"] == initial["repository"],
        "immutable_evidence_unchanged": current["immutable_evidence"] == initial["immutable_evidence"],
        "tmpdir_unchanged": current["tmpdir"] == initial["tmpdir"],
        "initial": initial,
        "final": current,
    }
    result_path = evidence_dir / "repository-invariants-final.json"
    if result_path.exists():
        raise FileExistsError(f"Refusing to overwrite final invariant report: {result_path}")
    result_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in comparison.items() if key.endswith("unchanged")}, ensure_ascii=False))
    return 0 if all(value for key, value in comparison.items() if key.endswith("unchanged")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
