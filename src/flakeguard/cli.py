from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from flakeguard.agent import AttemptFeedback, generate_fix, get_model_roster
from flakeguard.git_context import gather_failure_context
from flakeguard.verifier import verify_patches

app = typer.Typer(
    name="flakeguard",
    help="Autonomous Multi-Model AI Test-Healing Engine with Sandboxed Verification.",
    no_args_is_help=True,
)
console = Console()


def _execute_heal_pipeline(
    repo_path: Path,
    target: str | None = None,
    apply: bool = True,
    auto_commit: bool = False,
    max_retries: int = 3,
) -> dict[str, str | int | float | bool]:
    """Run the autonomous multi-attempt self-reflection healing loop."""
    start_time = time.perf_counter()

    with console.status("[bold cyan]Scanning repository and running pytest..."):
        context = gather_failure_context(repo_path, target_file=target)

    if context is None:
        console.print("[bold green]All tests already pass. Repository is healthy.[/bold green]")
        return {"status": "healthy", "attempts": 0, "elapsed": 0.0, "model": "-"}

    console.print(
        Panel(
            context.test_output,
            title=f"[bold red]Test Failure Detected[/bold red] (Inspected {len(context.files_content)} files)",
            border_style="red",
        )
    )

    roster = get_model_roster()
    feedback_history: list[AttemptFeedback] = []

    for attempt in range(1, max_retries + 1):
        chosen_model = roster[(attempt - 1) % len(roster)]
        with console.status(
            f"[bold yellow][Attempt {attempt}/{max_retries}] Querying {chosen_model} for multi-file synthesis..."
        ):
            proposal, actual_model = generate_fix(
                context=context,
                model_name=chosen_model,
                previous_attempts=feedback_history,
            )

        patched_list = ", ".join(p.file_path for p in proposal.patches)
        console.print(
            Panel(
                f"[bold]Attempt:[/bold] {attempt}/{max_retries} via [cyan]{actual_model}[/cyan]\n"
                f"[bold]Category:[/bold] {proposal.failure_category}\n"
                f"[bold]Root Cause:[/bold] {proposal.root_cause}\n"
                f"[bold]Files Patched:[/bold] {patched_list}\n"
                f"[bold]Confidence:[/bold] {proposal.confidence:.0%}",
                title="[bold cyan]AI Diagnosis & Multi-File Patch Proposal[/bold cyan]",
                border_style="cyan",
            )
        )

        with console.status("[bold magenta]Running isolated sandbox verification..."):
            verification = verify_patches(
                repo_path=repo_path,
                original_files=context.files_content,
                patches=proposal.patches,
            )

        if verification.passed:
            elapsed = round(time.perf_counter() - start_time, 2)
            console.print(
                Panel(
                    Syntax(verification.unified_diff or "# No diff", "diff", theme="monokai"),
                    title=f"[bold green]Sandbox Verification Passed in {elapsed}s (Attempt {attempt})[/bold green]",
                    border_style="green",
                )
            )

            if apply:
                for patch in proposal.patches:
                    dest = repo_path / patch.file_path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(patch.patched_code, encoding="utf-8")
                console.print(
                    f"[bold green]Applied verified fix to:[/bold green] {patched_list}"
                )

                if auto_commit:
                    subprocess.run(["git", "add", *verification.patched_files], cwd=repo_path)
                    subprocess.run(
                        ["git", "commit", "-m", proposal.commit_message],
                        cwd=repo_path,
                    )
                    console.print(
                        f"[bold green]Committed fix:[/bold green] {proposal.commit_message}"
                    )

            return {
                "status": "healed",
                "attempts": attempt,
                "elapsed": elapsed,
                "model": actual_model,
                "category": proposal.failure_category,
            }

        console.print(
            Panel(
                verification.test_output,
                title=f"[bold red]Attempt {attempt} Failed in Sandbox — Feeding Traceback to Next Model[/bold red]",
                border_style="red",
            )
        )
        feedback_history.append(
            AttemptFeedback(
                attempt_number=attempt,
                model_used=actual_model,
                root_cause=proposal.root_cause,
                sandbox_error=verification.test_output,
            )
        )

    elapsed = round(time.perf_counter() - start_time, 2)
    console.print("[bold red]Exhausted all self-reflection retries without passing tests.[/bold red]")
    return {"status": "failed", "attempts": max_retries, "elapsed": elapsed, "model": roster[-1]}


@app.command()
def heal(
    repo: Annotated[
        Path, typer.Option("--repo", "-r", help="Target repository directory.")
    ] = Path("."),
    target: Annotated[
        str | None, typer.Option("--target", "-t", help="Optional primary file hint.")
    ] = None,
    apply: Annotated[
        bool, typer.Option("--apply/--dry-run", help="Apply verified patches automatically (default: --apply).")
    ] = True,
    auto_commit: Annotated[
        bool, typer.Option("--auto-commit", help="Create a Git commit automatically after sandbox verification.")
    ] = False,
    max_retries: Annotated[
        int, typer.Option("--max-retries", "-m", help="Max self-reflection attempts across model roster.")
    ] = 3,
) -> None:
    """Autonomously diagnose, patch, verify, and solve failing pytest suites."""
    result = _execute_heal_pipeline(
        repo_path=repo.resolve(),
        target=target,
        apply=apply,
        auto_commit=auto_commit,
        max_retries=max_retries,
    )
    if result["status"] == "failed":
        raise typer.Exit(code=1)


@app.command()
def watch(
    repo: Annotated[
        Path, typer.Option("--repo", "-r", help="Repository directory to monitor.")
    ] = Path("."),
    interval: Annotated[
        float, typer.Option("--interval", "-i", help="Polling interval in seconds.")
    ] = 3.0,
) -> None:
    """Continuously watch a repository and auto-heal any failing tests on save."""
    repo_path = repo.resolve()
    console.print(
        Panel(
            f"Watching [bold cyan]{repo_path}[/bold cyan] every {interval}s.\n"
            "Any failing test detected on file change will be autonomously patched and verified.\n"
            "Press [bold]Ctrl+C[/bold] to stop.",
            title="[bold green]FlakeGuard Autonomous Sentinel Active[/bold green]",
            border_style="green",
        )
    )
    last_snapshot: dict[str, float] = {}
    while True:
        current_snapshot = {
            str(p): p.stat().st_mtime
            for p in repo_path.rglob("*.py")
            if ".venv" not in p.parts
        }
        if current_snapshot != last_snapshot:
            last_snapshot = current_snapshot
            _execute_heal_pipeline(repo_path=repo_path, apply=True, auto_commit=False)
        time.sleep(interval)


@app.command()
def demo(
    suite: Annotated[
        bool, typer.Option("--suite", help="Run a 3-scenario multi-bug benchmark suite.")
    ] = False,
) -> None:
    """Demonstrate FlakeGuard autonomously solving real-world bugs end-to-end."""
    scenarios = [
        (
            "1. Pricing Logic Bug",
            {
                "calculator.py": (
                    "def apply_discount(price: float, percent: float) -> float:\n"
                    "    return round(price + (price * percent / 100.0), 2)\n"
                ),
                "test_calculator.py": (
                    "from calculator import apply_discount\n\n"
                    "def test_apply_discount():\n"
                    "    assert apply_discount(100.0, 20.0) == 80.0\n"
                ),
            },
        ),
        (
            "2. Multi-File API Contract Mismatch",
            {
                "user_service.py": (
                    "def get_user_profile(user_id: int) -> dict:\n"
                    "    return {'id': user_id, 'full_name': 'Ada Lovelace'}\n"
                ),
                "notifier.py": (
                    "from user_service import get_user_profile\n\n"
                    "def build_welcome_email(user_id: int) -> str:\n"
                    "    profile = get_user_profile(user_id)\n"
                    "    return f\"Welcome, {profile['username']}!\"\n"
                ),
                "test_notifier.py": (
                    "from notifier import build_welcome_email\n\n"
                    "def test_welcome_email():\n"
                    "    assert build_welcome_email(1) == 'Welcome, Ada Lovelace!'\n"
                ),
            },
        ),
        (
            "3. Edge-Case Crash (Empty Input)",
            {
                "analytics.py": (
                    "def average_score(scores: list[float]) -> float:\n"
                    "    return sum(scores) / len(scores)\n"
                ),
                "test_analytics.py": (
                    "from analytics import average_score\n\n"
                    "def test_average_score():\n"
                    "    assert average_score([10.0, 20.0]) == 15.0\n"
                    "    assert average_score([]) == 0.0\n"
                ),
            },
        ),
    ]

    active_scenarios = scenarios if suite else [scenarios[0]]
    summary_rows: list[tuple[str, str, str, str, str]] = []

    for title, files in active_scenarios:
        console.rule(f"[bold blue]{title}[/bold blue]")
        with tempfile.TemporaryDirectory(prefix="flakeguard_demo_") as tmp:
            demo_dir = Path(tmp)
            for fname, code in files.items():
                (demo_dir / fname).write_text(code, encoding="utf-8")

            res = _execute_heal_pipeline(repo_path=demo_dir, apply=True, max_retries=3)
            summary_rows.append(
                (
                    title,
                    str(res["status"]).upper(),
                    str(res["model"]),
                    str(res["attempts"]),
                    f"{res['elapsed']}s",
                )
            )

    if len(summary_rows) > 1:
        table = Table(title="FlakeGuard Autonomous Benchmark Summary", border_style="bright_blue")
        table.add_column("Scenario", style="bold")
        table.add_column("Status", style="green")
        table.add_column("Model Used", style="cyan")
        table.add_column("Attempts", justify="center")
        table.add_column("Time", justify="right")
        for row in summary_rows:
            table.add_row(*row)
        console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()