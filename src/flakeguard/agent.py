from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, Field

from flakeguard.git_context import FailureContext

load_dotenv()


class FilePatch(BaseModel):
    file_path: str = Field(
        description="Relative path of the file to update (must match one of the provided project files)."
    )
    patched_code: str = Field(
        description="Complete, valid, runnable Python source code for this file after applying the fix."
    )


class ProposedFix(BaseModel):
    failure_category: str = Field(
        description="One of: 'logic_bug', 'multi_file_contract', 'edge_case_exception', 'flaky_test', or 'stale_test'."
    )
    root_cause: str = Field(
        description="Clear 1-2 sentence technical diagnosis of the root cause."
    )
    commit_message: str = Field(
        description="Conventional commit message (e.g., 'fix(calculator): subtract discount instead of adding')."
    )
    patches: list[FilePatch] = Field(
        min_length=1,
        description="One or more file patches required to completely resolve all failing tests.",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score between 0.0 and 1.0 that all tests will pass after applying patches.",
    )


@dataclass
class AttemptFeedback:
    attempt_number: int
    model_used: str
    root_cause: str
    sandbox_error: str


DEFAULT_MODEL_ROSTER = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]


SYSTEM_PROMPT = (
    "You are FlakeGuard v2, an elite autonomous software reliability and self-healing engineer.\n"
    "You are given failing pytest output, recent git history, and the full contents of relevant repository files.\n"
    "Your mission is to diagnose the exact root cause and produce a minimal, atomic, multi-file patch that makes the entire test suite pass.\n\n"
    "Strict Engineering Rules:\n"
    "1. Every entry in `patches` MUST contain the COMPLETE updated Python file in `patched_code` (never use placeholders or `# ...`).\n"
    "2. Fix bugs in implementation files first; only modify test files if the test itself has an obvious syntax/import error or stale expectation.\n"
    "3. If multiple files are out of sync (e.g., function signature or return schema changed), patch ALL affected files atomically.\n"
    "4. Preserve existing type hints, docstrings, and public API compatibility.\n"
    "5. If previous attempt feedback is provided, analyze why the prior patch failed in the sandbox and do NOT repeat the same mistake."
)


def get_model_roster() -> list[str]:
    """Build ordered list of AI models from FLAKEGUARD_MODELS or FLAKEGUARD_MODEL."""
    custom_roster = os.getenv("FLAKEGUARD_MODELS", "").strip()
    if custom_roster:
        return [m.strip() for m in custom_roster.split(",") if m.strip()]

    primary = os.getenv("FLAKEGUARD_MODEL", "").strip()
    if primary:
        return [primary] + [m for m in DEFAULT_MODEL_ROSTER if m != primary]
    return list(DEFAULT_MODEL_ROSTER)


def _build_client() -> OpenAI:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key or api_key == "gsk_your_actual_groq_key_here":
        raise RuntimeError("GROQ_API_KEY is missing or still set to placeholder in .env")
    base_url = os.getenv("FLAKEGUARD_BASE_URL", "https://api.groq.com/openai/v1")
    return OpenAI(api_key=api_key, base_url=base_url)


def generate_fix(
    context: FailureContext,
    model_name: str | None = None,
    previous_attempts: list[AttemptFeedback] | None = None,
) -> tuple[ProposedFix, str]:
    """Generate a multi-file ProposedFix using the specified model (with automatic fallback)."""
    if not context.files_content:
        raise ValueError("No Python files found in repository context to inspect.")

    client = _build_client()
    roster: list[str] = []
    if model_name:
        roster.append(model_name)
    for m in get_model_roster():
        if m not in roster:
            roster.append(m)

    files_section_parts: list[str] = []
    for rel_path, content in context.files_content.items():
        files_section_parts.append(f"=== FILE: {rel_path} ===\n{content}\n=== END FILE ===")
    files_blob = "\n\n".join(files_section_parts)

    history_blob = ""
    if previous_attempts:
        feedback_lines = ["### Previous Failed Sandbox Attempts (Learn & Self-Correct)"]
        for fb in previous_attempts:
            feedback_lines.append(
                f"- Attempt {fb.attempt_number} ({fb.model_used}): Diagnosed '{fb.root_cause}', "
                f"but sandbox pytest still failed with:\n{fb.sandbox_error}"
            )
        history_blob = "\n".join(feedback_lines) + "\n\n"

    user_prompt = (
        f"### Failing Pytest Output\n{context.test_output}\n\n"
        f"### Recent Git Diff\n{context.git_diff or 'No uncommitted diff.'}\n\n"
        f"### Recent Commits\n{context.recent_commits or 'Initial commit.'}\n\n"
        f"{history_blob}"
        f"### Repository Files\n{files_blob}"
    )

    last_error: Exception | None = None
    for candidate_model in roster:
        try:
            completion = client.beta.chat.completions.parse(
                model=candidate_model,
                temperature=0.1,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                response_format=ProposedFix,
            )
            parsed = completion.choices[0].message.parsed
            if parsed is not None:
                return parsed, candidate_model
        except Exception as exc:
            last_error = exc
            continue

    raise RuntimeError(f"All models in roster failed. Last error: {last_error}")