# 🛡️ FlakeGuard

https://github.com/user-attachments/assets/31d9c23f-f43f-4446-a616-a1446e01135f

**Autonomous Multi-Model AI Test-Healing Engine with Isolated Sandboxed Verification**

[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Powered by Groq](https://img.shields.io/badge/Inference-Groq%20LPU-orange.svg)](https://groq.com/)
[![Pydantic Structured Outputs](https://img.shields.io/badge/Schema-Pydantic%20v2-E92063.svg)](https://docs.pydantic.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://opensource.org/licenses/MIT)

**FlakeGuard** detects failing `pytest` suites, extracts git diffs and multi-file tracebacks, synthesizes surgical patches using a **multi-model AI ensemble** (`openai/gpt-oss-120b`, `qwen/qwen3-32b`, `openai/gpt-oss-20b`), and **verifies every fix inside an isolated temporary sandbox** before touching a single line of your repository.

---

## ⚡ Why FlakeGuard?

Most AI coding tools blindly suggest code snippets that break other tests. FlakeGuard enforces a **zero-hallucination verification loop**:

1. **Traceback & Git Context Engine (`git_context.py`)**: Runs `pytest`, parses every implicated source and test file from the traceback, and captures recent `git diff` + commit history.
2. **Multi-Model Ensemble + Self-Reflection (`agent.py`)**: Uses Pydantic structured outputs across a cascading model roster (`gpt-oss-120b` → `qwen3-32b` → `gpt-oss-20b`). If an attempt fails in the sandbox, the exact `pytest` failure traceback is fed back into the next model so it self-corrects.
3. **Atomic Multi-File Sandbox (`verifier.py`)**: Clones the repository into an isolated `tempfile` sandbox, applies multi-file patches atomically, and re-runs the full test suite. Unverified patches are automatically discarded.
4. **Autonomous Sentinel & CI Ready (`cli.py`)**: Supports one-command healing (`flakeguard heal`), automatic Git commits (`--auto-commit`), live file-save monitoring (`flakeguard watch`), and GitHub Actions CI integration.

---

## 🏗️ Architecture

```text
  pytest failure + git diff
             │
             ▼
  ┌─────────────────────┐
  │   Context Engine    │  Extracts tracebacks, git history & implicated files
  └──────────┬──────────┘
             │
             ▼
  ┌─────────────────────┐      Sandbox Failed (Traceback Feedback)
  │ Multi-Model Agent   │◄────────────────────────────────────────┐
  │ (gpt-oss-120b /     │                                         │
  │  qwen3-32b)         │                                         │
  └──────────┬──────────┘                                         │
             │ Structured Multi-File Patch (Pydantic)             │
             ▼                                                    │
  ┌─────────────────────┐      No                                 │
  │  Isolated Sandbox   │────► Tests Pass? ───────────────────────┘
  │  (tempfile + pytest)│
  └──────────┬──────────┘
             │ Yes (100% Verified)
             ▼
  Apply Verified Unified Diff (+ Optional Auto-Commit)
