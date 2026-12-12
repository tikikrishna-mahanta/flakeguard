from __future__ import annotations

import difflib
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from flakeguard.agent import FilePatch


@dataclass
class VerificationResult:
    passed: bool
    test_output: str
    unified_diff: str
    patched_files: list[str]


def verify_patches(
    repo_path: Path,
    original_files: dict[str, str],
    patches: list[FilePatch],
) -> VerificationResult:
    """Copy repo to an isolated sandbox, apply all FilePatches atomically, run pytest, and build a combined diff."""
    diff_chunks: list[str] = []
    patched_paths: list[str] = []

    for patch in patches:
        rel = patch.file_path.replace("\\", "/")
        patched_paths.append(rel)
        before = original_files.get(rel, "")
        if not before and (repo_path / rel).exists():
            before = (repo_path / rel).read_text(encoding="utf-8")

        diff_lines = difflib.unified_diff(
            before.splitlines(keepends=True),
            patch.patched_code.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
        chunk = "".join(diff_lines)
        if chunk:
            diff_chunks.append(chunk)

    unified_diff = "\n".join(diff_chunks)

    with tempfile.TemporaryDirectory(prefix="flakeguard_sandbox_") as tmp_dir:
        sandbox_repo = Path(tmp_dir) / "repo"
        shutil.copytree(
            repo_path,
            sandbox_repo,
            ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", ".pytest_cache"),
        )

        for patch in patches:
            rel = patch.file_path.replace("\\", "/")
            sandbox_target = sandbox_repo / rel
            sandbox_target.parent.mkdir(parents=True, exist_ok=True)
            sandbox_target.write_text(patch.patched_code, encoding="utf-8")

        result = subprocess.run(
            ["pytest", "-q", "--tb=short"],
            cwd=sandbox_repo,
            capture_output=True,
            text=True,
        )
        output = (result.stdout + "\n" + result.stderr).strip()
        return VerificationResult(
            passed=result.returncode == 0,
            test_output=output,
            unified_diff=unified_diff,
            patched_files=patched_paths,
        )