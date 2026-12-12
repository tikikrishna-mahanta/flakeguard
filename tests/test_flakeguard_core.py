from __future__ import annotations

from pathlib import Path

from flakeguard.agent import FilePatch, get_model_roster
from flakeguard.git_context import gather_failure_context
from flakeguard.verifier import verify_patches


def test_model_roster_has_fallbacks():
    roster = get_model_roster()
    assert len(roster) >= 2
    assert "openai/gpt-oss-120b" in roster


def test_gather_failure_context_detects_bug(tmp_path: Path):
    (tmp_path / "math_ops.py").write_text(
        "def multiply(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (tmp_path / "test_math_ops.py").write_text(
        "from math_ops import multiply\n\ndef test_multiply():\n    assert multiply(3, 4) == 12\n",
        encoding="utf-8",
    )

    ctx = gather_failure_context(tmp_path)
    assert ctx is not None
    assert "math_ops.py" in ctx.files_content
    assert "FAILED" in ctx.test_output


def test_sandbox_verifier_validates_and_isolates_patch(tmp_path: Path):
    broken_code = "def multiply(a: int, b: int) -> int:\n    return a + b\n"
    fixed_code = "def multiply(a: int, b: int) -> int:\n    return a * b\n"

    (tmp_path / "math_ops.py").write_text(broken_code, encoding="utf-8")
    (tmp_path / "test_math_ops.py").write_text(
        "from math_ops import multiply\n\ndef test_multiply():\n    assert multiply(3, 4) == 12\n",
        encoding="utf-8",
    )

    result = verify_patches(
        repo_path=tmp_path,
        original_files={"math_ops.py": broken_code},
        patches=[FilePatch(file_path="math_ops.py", patched_code=fixed_code)],
    )

    assert result.passed is True
    assert "-    return a + b" in result.unified_diff
    assert "+    return a * b" in result.unified_diff
    # Original repo on disk remains untouched until CLI applies it
    assert (tmp_path / "math_ops.py").read_text(encoding="utf-8") == broken_code