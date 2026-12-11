#!/usr/bin/env python3
"""
Half-day autonomous Claude Code orchestrator using isolated git worktrees.

Processes one Markdown ticket at a time from tasks/queue/, runs Claude Code
headlessly inside an isolated git worktree, verifies tests via Poetry/pytest,
extracts a draft of the next ticket into tasks/drafts/ without polluting git,
commits passing changes to an agent branch, and writes a short review summary.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# Temporary filename Claude writes inside the worktree for the next ticket draft.
# The orchestrator extracts and deletes it before staging/committing code.
DRAFT_FILENAME = ".claude_next_ticket_draft.md"

# Start time of a ticket, in its log names; read back to measure the whole run.
TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"

# Either one makes Claude Code bill the API instead of the claude.ai subscription.
BILLED_AUTH_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

# Strict allowlist for non-interactive execution.
ALLOWED_TOOLS = [
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "Bash(poetry run pytest *)",
    "Bash(poetry run python manage.py *)",
    "Bash(git status *)",
    "Bash(git diff *)",
    "Bash(git log *)",
]

# Explicit deny rules protecting secrets and preventing autonomous git commits/pushes.
DISALLOWED_TOOLS = [
    "Read(./.env)",
    "Read(./.env.*)",
    "Bash(git push *)",
    "Bash(git commit *)",
    "Bash(rm -rf *)",
]


@dataclass
class RunConfig:
    """Runtime configuration for a queue execution session."""

    repo_root: Path
    base_branch: str
    max_tasks: int
    max_turns: int
    timeout_seconds: int
    max_budget_usd: float | None
    dry_run: bool


def run_cmd(
    cmd: list[str],
    cwd: Path,
    timeout: int | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess command and capture text output."""
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )


def ensure_directories(repo_root: Path) -> dict[str, Path]:
    """Ensure all queue, draft, log, and worktree directories exist."""
    paths = {
        "queue": repo_root / "tasks" / "queue",
        "drafts": repo_root / "tasks" / "drafts",
        "done": repo_root / "tasks" / "done",
        "failed": repo_root / "tasks" / "failed",
        "logs": repo_root / "tasks" / "logs",
        "worktrees": repo_root / ".claude" / "worktrees",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    return paths


def preflight_checks(config: RunConfig) -> None:
    """Verify required CLI tools and git repository health before running."""
    if shutil.which("claude") is None:
        sys.exit("Error: 'claude' CLI was not found in PATH.")

    # The worktree gets a copy of this environment: a key here would be used silently.
    billed = [name for name in BILLED_AUTH_VARIABLES if os.environ.get(name)]
    if billed:
        sys.exit(
            f"Error: {', '.join(billed)} is set: Claude Code would bill the API "
            "instead of the subscription. Unset it before running the queue."
        )

    if shutil.which("poetry") is None:
        sys.exit("Error: 'poetry' CLI was not found in PATH.")

    git_check = run_cmd(["git", "rev-parse", "--is-inside-work-tree"], config.repo_root)
    if git_check.returncode != 0:
        sys.exit("Error: current directory is not a git repository.")

    branch_check = run_cmd(
        ["git", "rev-parse", "--verify", config.base_branch], config.repo_root
    )
    if branch_check.returncode != 0:
        sys.exit(f"Error: base branch '{config.base_branch}' does not exist.")


def build_agent_prompt(ticket_path: Path) -> str:
    """Build the headless prompt including code rules and next-ticket draft instructions."""
    ticket_content = ticket_path.read_text(encoding="utf-8").strip()
    return (
        "You are executing a single autonomous development ticket inside an isolated git worktree.\n"
        "Follow these rules strictly:\n"
        "1. Read CLAUDE.md and any referenced spec/roadmap files first.\n"
        "2. Implement ONLY the scope defined in the ticket below.\n"
        "3. Write or update tests covering every acceptance criterion.\n"
        "4. Run `poetry run pytest` and fix any failure before finishing.\n"
        "5. Do NOT run `git commit` or `git push`; the orchestrator handles commits.\n"
        f"6. Once all tests pass, write a draft for the NEXT logical ticket in `{DRAFT_FILENAME}` "
        "at the repository root (following tasks/TEMPLATE.md if it exists, based on the roadmap/spec "
        "and what you just implemented). Keep the draft atomic and reviewable in 10 minutes.\n"
        "7. End your response with a brief 3-to-5 bullet summary in French of what was built "
        "and any subtle design choices the developer should check during review.\n\n"
        f"--- TICKET: {ticket_path.name} ---\n\n"
        f"{ticket_content}\n"
    )


def link_local_venv(repo_root: Path, worktree_path: Path) -> Path | None:
    """Symlink the project's in-project Poetry .venv into the worktree if available."""
    main_venv = repo_root / ".venv"
    worktree_venv = worktree_path / ".venv"

    if main_venv.exists() and not worktree_venv.exists():
        worktree_venv.symlink_to(main_venv, target_is_directory=True)
        return worktree_venv
    return None


def unlink_local_venv(venv_symlink: Path | None) -> None:
    """Remove the temporary .venv symlink before git operations."""
    if venv_symlink is not None and venv_symlink.is_symlink():
        venv_symlink.unlink()


def extract_next_ticket_draft(
    worktree_path: Path,
    drafts_dir: Path,
    slug: str,
    timestamp: str,
) -> Path | None:
    """
    Move Claude's generated next-ticket draft out of the worktree into tasks/drafts/.

    Removing the draft file from the worktree ensures it never enters the feature commit.
    """
    source_draft = worktree_path / DRAFT_FILENAME
    if not source_draft.exists():
        return None

    content = source_draft.read_text(encoding="utf-8").strip()
    source_draft.unlink()
    if not content:
        return None

    target_draft = drafts_dir / f"next_after_{slug}_{timestamp}.md"
    target_draft.write_text(content + "\n", encoding="utf-8")
    return target_draft


def parse_claude_payload(raw_stdout: str) -> dict[str, object]:
    """Parse Claude Code JSON output and return key execution metadata."""
    try:
        payload = json.loads(raw_stdout)
    except json.JSONDecodeError:
        return {"parse_error": True}

    return {
        "is_error": payload.get("is_error"),
        "subtype": payload.get("subtype"),
        "num_turns": payload.get("num_turns"),
        "total_cost_usd": payload.get("total_cost_usd"),
        "duration_ms": payload.get("duration_ms"),
        "permission_denials": payload.get("permission_denials", []),
        "result": payload.get("result", ""),
    }


def extract_pytest_tail(pytest_stdout: str, max_lines: int = 4) -> str:
    """Return the last non-empty summary lines from pytest output."""
    lines = [line.strip() for line in pytest_stdout.splitlines() if line.strip()]
    if not lines:
        return "(no pytest output)"
    return "\n".join(lines[-max_lines:])


def format_duration(seconds: float) -> str:
    """Render a duration for the review card, e.g. ``4 min 35 s`` or ``42 s``."""
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def write_review_summary(
    dirs: dict[str, Path],
    repo_root: Path,
    slug: str,
    timestamp: str,
    status: str,
    base_branch: str,
    branch_name: str,
    meta: dict[str, object],
    diff_stat: str,
    pytest_tail: str,
    draft_path: Path | None,
    error_reason: str = "",
    worktree_path: Path | None = None,
) -> Path:
    """
    Generate a concise Markdown review card for quick lunch/evening triage.

    Writes both a timestamped archive copy and tasks/logs/latest_summary.md.
    """
    turns = meta.get("num_turns", "?")
    cost = meta.get("total_cost_usd")
    cost_str = f"${cost:.4f}" if isinstance(cost, (int, float)) else "N/A"
    agent_ms = meta.get("duration_ms")
    agent_str = (
        format_duration(agent_ms / 1000) if isinstance(agent_ms, (int, float)) else "N/A"
    )
    # The timestamp is taken when the ticket starts: the difference covers the
    # agent, the pytest gate and the commit.
    started = datetime.strptime(timestamp, TIMESTAMP_FORMAT)
    total_str = format_duration((datetime.now() - started).total_seconds())
    denials = meta.get("permission_denials") or []
    claude_notes = str(meta.get("result") or "").strip()

    lines = [
        f"# Revue rapide — `{slug}` ({status})",
        "",
        f"- **Date** : {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- **Branche** : `{branch_name}` (depuis `{base_branch}`)",
        f"- **Tours Claude** : {turns} | **Durée de l'agent** : {agent_str} "
        f"| **Durée totale** : {total_str}",
        f"- **Équivalent API** : {cost_str} (estimation de Claude Code, "
        "non facturée avec l'abonnement)",
    ]

    if denials:
        lines.append(f"- **Attention (permissions refusées)** : `{len(denials)}` action(s) bloquée(s)")

    if error_reason:
        lines.extend(["", "## Cause de l'échec", "", error_reason])

    if claude_notes:
        lines.extend(["", "## Résumé de Claude", "", claude_notes])

    if diff_stat:
        lines.extend(["", "## Fichiers modifiés (`git diff --stat`)", "", "```text", diff_stat.strip(), "```"])

    if pytest_tail:
        lines.extend(["", "## Bilan `pytest`", "", "```text", pytest_tail, "```"])

    if draft_path is not None:
        rel_draft = draft_path.relative_to(repo_root)
        lines.extend([
            "",
            "## Brouillon du prochain ticket",
            "",
            f"- Fichier généré : `{rel_draft}`",
            f"- Pour le valider pour la demi-journée suivante : `mv {rel_draft} tasks/queue/`",
        ])

    lines.extend(["", "## Commandes de revue", "", "```bash"])
    if status == "SUCCESS":
        lines.extend([
            f"# 1. Relire le diff complet",
            f"git diff {base_branch}...{branch_name}",
            "",
            f"# 2. Fusionner sur {base_branch} si tout est bon",
            f"git checkout {base_branch} && git merge --ff-only {branch_name} && git branch -d {branch_name}",
            "",
            f"# 3. Ou supprimer la branche si l'approche ne convient pas",
            f"git branch -D {branch_name}",
        ])
    else:
        if worktree_path is not None:
            rel_wt = worktree_path.relative_to(repo_root)
            lines.append(f"# Inspecter le worktree en échec : cd {rel_wt}")
            lines.append(f"# Nettoyer le worktree et la branche :")
            lines.append(f"git worktree remove --force {rel_wt} && git branch -D {branch_name}")
        else:
            lines.append(f"git branch -D {branch_name}")
    lines.append("```")

    summary_text = "\n".join(lines) + "\n"
    archived_summary = dirs["logs"] / f"{slug}_{timestamp}_summary.md"
    latest_summary = dirs["logs"] / "latest_summary.md"
    archived_summary.write_text(summary_text, encoding="utf-8")
    latest_summary.write_text(summary_text, encoding="utf-8")
    return latest_summary


def process_ticket(
    ticket_path: Path,
    config: RunConfig,
    dirs: dict[str, Path],
) -> bool:
    """Execute one queued ticket in an isolated worktree and report success."""
    slug = ticket_path.stem
    branch_name = f"agent/{slug}"
    worktree_path = dirs["worktrees"] / slug
    timestamp = datetime.now().strftime(TIMESTAMP_FORMAT)
    claude_log = dirs["logs"] / f"{slug}_{timestamp}_claude.json"
    pytest_log = dirs["logs"] / f"{slug}_{timestamp}_pytest.log"

    print(f"\n==> Ticket: {ticket_path.name} (base: {config.base_branch})")

    if config.dry_run:
        print(f"    [DRY RUN] Would create worktree {worktree_path} on branch {branch_name}")
        return True

    # Guard against colliding with an existing unmerged branch or leftover worktree.
    existing_branch = run_cmd(["git", "rev-parse", "--verify", branch_name], config.repo_root)
    if existing_branch.returncode == 0 or worktree_path.exists():
        msg = (
            f"Branch '{branch_name}' or worktree '{worktree_path}' already exists. "
            "Clean it up before retrying."
        )
        write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, {}, "", "", None, error_reason=msg,
        )
        print(f"    [SKIPPED] {msg}")
        return False

    # Step 1: Create isolated git worktree.
    wt_result = run_cmd(
        ["git", "worktree", "add", str(worktree_path), "-b", branch_name, config.base_branch],
        config.repo_root,
    )
    if wt_result.returncode != 0:
        msg = f"Failed to create git worktree:\n{wt_result.stderr.strip()}"
        write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, {}, "", "", None, error_reason=msg,
        )
        print(f"    [ERROR] {msg}")
        return False

    venv_symlink = link_local_venv(config.repo_root, worktree_path)
    worktree_env = os.environ.copy()
    worktree_env["PYTHONPATH"] = str(worktree_path)
    # A worktree has no .env (ignored by Git): without a key, Django refuses to start.
    worktree_env.setdefault("SECRET_KEY", "worktree-only-insecure-key")

    # Step 2: Run Claude Code headlessly.
    claude_cmd = [
        "claude",
        "-p",
        build_agent_prompt(ticket_path),
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        ",".join(ALLOWED_TOOLS),
        "--disallowedTools",
        ",".join(DISALLOWED_TOOLS),
        "--max-turns",
        str(config.max_turns),
        "--output-format",
        "json",
    ]
    if config.max_budget_usd is not None:
        claude_cmd.extend(["--max-budget-usd", f"{config.max_budget_usd:.2f}"])

    try:
        claude_result = run_cmd(
            claude_cmd,
            cwd=worktree_path,
            timeout=config.timeout_seconds,
            env=worktree_env,
        )
    except subprocess.TimeoutExpired:
        unlink_local_venv(venv_symlink)
        extract_next_ticket_draft(worktree_path, dirs["drafts"], slug, timestamp)
        msg = f"Claude timed out after {config.timeout_seconds} seconds."
        shutil.move(str(ticket_path), str(dirs["failed"] / ticket_path.name))
        summary = write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, {}, "", "", None,
            error_reason=msg, worktree_path=worktree_path,
        )
        print(f"    [FAILED] {msg} Summary: {summary}")
        return False

    claude_log.write_text(claude_result.stdout or claude_result.stderr, encoding="utf-8")
    meta = parse_claude_payload(claude_result.stdout)
    print(
        f"    Claude finished (exit={claude_result.returncode}, "
        f"turns={meta.get('num_turns')}, subtype={meta.get('subtype')})"
    )

    # Always extract and clean up the temporary draft file before git inspection.
    draft_path = extract_next_ticket_draft(worktree_path, dirs["drafts"], slug, timestamp)

    if claude_result.returncode != 0 or meta.get("is_error") is True:
        unlink_local_venv(venv_symlink)
        msg = f"Claude returned an error (exit={claude_result.returncode}). See {claude_log.name}."
        shutil.move(str(ticket_path), str(dirs["failed"] / ticket_path.name))
        summary = write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, meta, "", "", draft_path,
            error_reason=msg, worktree_path=worktree_path,
        )
        print(f"    [FAILED] {msg} Summary: {summary}")
        return False

    # Step 3: Independent pytest quality gate.
    print("    Running independent quality gate: poetry run pytest...")
    pytest_result = run_cmd(
        ["poetry", "run", "pytest"],
        cwd=worktree_path,
        timeout=300,
        env=worktree_env,
    )
    pytest_log.write_text(
        f"--- STDOUT ---\n{pytest_result.stdout}\n--- STDERR ---\n{pytest_result.stderr}\n",
        encoding="utf-8",
    )
    pytest_tail = extract_pytest_tail(pytest_result.stdout)

    # Remove symlink before checking git status and committing.
    unlink_local_venv(venv_symlink)

    if pytest_result.returncode != 0:
        msg = f"pytest failed with exit code {pytest_result.returncode}. Full log: {pytest_log.name}"
        shutil.move(str(ticket_path), str(dirs["failed"] / ticket_path.name))
        summary = write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, meta, "", pytest_tail, draft_path,
            error_reason=msg, worktree_path=worktree_path,
        )
        print(f"    [FAILED] Tests failed. Summary: {summary}")
        return False

    # Step 4: Verify code changes exist.
    status_result = run_cmd(["git", "status", "--porcelain"], worktree_path)
    if not status_result.stdout.strip():
        msg = "No repository files were modified by Claude."
        shutil.move(str(ticket_path), str(dirs["failed"] / ticket_path.name))
        summary = write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, meta, "", pytest_tail, draft_path,
            error_reason=msg, worktree_path=worktree_path,
        )
        print(f"    [FAILED] {msg} Summary: {summary}")
        return False

    # Step 5: Commit changes on the isolated branch and remove the worktree directory.
    run_cmd(["git", "add", "-A"], worktree_path)
    commit_result = run_cmd(
        ["git", "commit", "-m", f"agent({slug}): complete automated ticket"],
        worktree_path,
    )
    if commit_result.returncode != 0:
        msg = f"Git commit failed:\n{commit_result.stderr.strip()}"
        shutil.move(str(ticket_path), str(dirs["failed"] / ticket_path.name))
        summary = write_review_summary(
            dirs, config.repo_root, slug, timestamp, "FAILED",
            config.base_branch, branch_name, meta, "", pytest_tail, draft_path,
            error_reason=msg, worktree_path=worktree_path,
        )
        print(f"    [FAILED] {msg}")
        return False

    diff_stat_res = run_cmd(
        ["git", "diff", "--stat", f"{config.base_branch}...{branch_name}"],
        config.repo_root,
    )
    run_cmd(["git", "worktree", "remove", str(worktree_path)], config.repo_root)
    shutil.move(str(ticket_path), str(dirs["done"] / ticket_path.name))

    summary = write_review_summary(
        dirs, config.repo_root, slug, timestamp, "SUCCESS",
        config.base_branch, branch_name, meta, diff_stat_res.stdout, pytest_tail, draft_path,
    )
    print(f"    [SUCCESS] Branch '{branch_name}' ready. Review summary: {summary}")
    return True


def parse_args() -> argparse.Namespace:
    """Parse CLI options for the half-day orchestrator."""
    parser = argparse.ArgumentParser(
        description="Run queued Markdown tickets (default: 1 per half-day) via Claude Code."
    )
    parser.add_argument(
        "--base-branch",
        default="master",
        help="Git branch to branch worktrees from (default: master).",
    )
    parser.add_argument(
        "--max-tasks",
        type=int,
        default=1,
        help="Maximum tickets to process per invocation (default: 1 for half-day workflow).",
    )
    # Raised to 50 turns to give Claude room for migrations, test fixes, and next-ticket drafting.
    parser.add_argument(
        "--max-turns",
        type=int,
        default=50,
        help="Maximum Claude Code agentic turns per ticket (default: 50).",
    )
    # Hard 30-minute safety cap to prevent runaway sessions without cutting off larger tickets.
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Hard timeout in seconds per ticket (default: 1800, i.e., 30 minutes).",
    )
    parser.add_argument(
        "--max-budget-usd",
        type=float,
        default=None,
        help="Optional USD spend cap per ticket.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview queued tickets without invoking git or Claude.",
    )
    return parser.parse_args()


def main() -> None:
    """Entry point for the half-day task queue orchestrator."""
    args = parse_args()
    repo_root = Path.cwd().resolve()
    config = RunConfig(
        repo_root=repo_root,
        base_branch=args.base_branch,
        max_tasks=args.max_tasks,
        max_turns=args.max_turns,
        timeout_seconds=args.timeout,
        max_budget_usd=args.max_budget_usd,
        dry_run=args.dry_run,
    )

    preflight_checks(config)
    dirs = ensure_directories(repo_root)

    tickets = sorted(dirs["queue"].glob("*.md"))[: config.max_tasks]
    if not tickets:
        print("No Markdown tickets found in tasks/queue/. Nothing to do.")
        return

    print(f"Processing {len(tickets)} ticket(s) from tasks/queue/...")
    for ticket in tickets:
        process_ticket(ticket, config, dirs)

    latest_summary = dirs["logs"] / "latest_summary.md"
    if latest_summary.exists() and not config.dry_run:
        print(f"\nLunch/evening review card written to: {latest_summary}")


if __name__ == "__main__":
    main()
    
