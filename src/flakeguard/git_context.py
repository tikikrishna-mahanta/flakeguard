from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FailureContext:
    test_output: str
    git_diff: str
    recent_commits: str
    files_content: dict[str, str] = field(default_factory=dict)
    primary_target: str | None = None


def run_pytest(repo_path: Path) -> tuple[bool, str]:
    """Run pytest in repo_path and return (passed, combined_output)."""
    result = subprocess.run(
        ["pytest", "-v", "--tb=short"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )
    output = (result.stdout + "\n" + result.stderr).strip()
    return result.returncode == 0, output


def get_git_history(repo_path: Path) -> tuple[str, str, list[str]]:
    """Return (uncommitted_or_last_diff, recent_commit_log, modified_py_files)."""
    diff_proc = subprocess.run(
        ["git", "diff", "HEAD"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )
    diff_text = diff_proc.stdout.strip()

    if not diff_text:
        diff_proc = subprocess.run(
            ["git", "diff", "HEAD~1", "HEAD"],
            cwd=repo_path,
            capture_output=True,
            text=True,
        )
        diff_text = diff_proc.stdout.strip()

    log_proc = subprocess.run(
        ["git", "log", "-n", "5", "--oneline"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )
    recent_commits = log_proc.stdout.strip()

    files_proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_path,
        capture_output=True,
        text=True,
    )
    changed_files = [
        line[3:].strip()
        for line in files_proc.stdout.splitlines()
        if line[3:].strip().endswith(".py")
    ]
    return diff_text, recent_commits, changed_files


def _extract_traceback_files(test_output: str, repo_path: Path) -> list[str]:
    """Extract all repo-local .py file paths referenced in pytest tracebacks."""
    matches = re.findall(r"([A-Za-z0-9_./\\-]+\.py):\d+", test_output)
    found: list[str] = []
    for raw in matches:
        normalized = raw.replace("\\", "/")
        candidate = (repo_path / normalized).resolve()
        try:
            rel = str(candidate.relative_to(repo_path.resolve())).replace("\\", "/")
            if candidate.exists() and ".venv" not in candidate.parts and rel not in found:
                found.append(rel)
        except ValueError:
            continue
    return found


def gather_failure_context(
    repo_path: Path, target_file: str | None = None
) -> FailureContext | None:
    """Run tests; if failing, gather traceback, git history, and all relevant source/test files."""
    passed, test_output = run_pytest(repo_path)
    if passed:
        return None

    git_diff, recent_commits, changed_files = get_git_history(repo_path)
    traceback_files = _extract_traceback_files(test_output, repo_path)

    candidate_paths: list[str] = []
    if target_file:
        candidate_paths.append(target_file.replace("\\", "/"))

    for f in traceback_files + changed_files:
        norm = f.replace("\\", "/")
        if norm not in candidate_paths:
            candidate_paths.append(norm)

    # Ensure at least all small repo .py files are visible if traceback didn't resolve paths
    if len(candidate_paths) < 2:
        for p in sorted(repo_path.rglob("*.py")):
            if any(part in {".venv", "__pycache__", ".git", ".pytest_cache"} for part in p.parts):
                continue
            rel = str(p.relative_to(repo_path)).replace("\\", "/")
            if rel not in candidate_paths:
                candidate_paths.append(rel)
            if len(candidate_paths) >= 8:
                break

    files_content: dict[str, str] = {}
    for rel in candidate_paths[:8]:
        full_path = repo_path / rel
        if full_path.exists() and full_path.is_file():
            files_content[rel] = full_path.read_text(encoding="utf-8")

    non_test_files = [f for f in files_content if not Path(f).name.startswith("test_")]
    primary_target = (
        target_file
        or (non_test_files[0] if non_test_files else next(iter(files_content), None))
    )

    return FailureContext(
        test_output=test_output,
        git_diff=git_diff,
        recent_commits=recent_commits,
        files_content=files_content,
        primary_target=primary_target,
    )