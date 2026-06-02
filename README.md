# Terraform AI Agent

An AI-powered pipeline that **generates, validates, and auto-fixes production-ready Terraform modules** from a plain-English prompt. Backed by Azure OpenAI (with a built-in mock fallback), it enforces organizational coding standards and can automatically open a pull request on GitHub or Azure DevOps.

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
  - [Run built-in examples](#run-built-in-examples)
  - [Custom prompt](#custom-prompt)
  - [Create a PR automatically](#create-a-pr-automatically)
  - [Update an existing module](#update-an-existing-module)
  - [Programmatic usage](#programmatic-usage)
- [Pipeline Internals](#pipeline-internals)
  - [Generate](#1-generate)
  - [Validate](#2-validate)
  - [Auto-fix loop](#3-auto-fix-loop)
  - [PR creation](#4-pr-creation)
- [Terraform Standards Enforced](#terraform-standards-enforced)
- [Generated Module Structure](#generated-module-structure)
- [Project Structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)

---

## Overview

The Terraform AI Agent removes toil from module authoring. You describe what you need in plain English — the agent produces a complete, standards-compliant Terraform module, validates it with the `terraform` CLI, and iteratively fixes any errors it finds.

```
Prompt → Generate → Validate → Auto-fix (loop) → Save files → (Optional) Open PR
```

---

## Features

| Feature | Details |
|---|---|
| **AI generation** | Calls Azure OpenAI (GPT-4o-mini by default); falls back to a built-in MockLLM if no credentials are set |
| **Multi-file output** | Produces `main.tf`, `variables.tf`, `outputs.tf`, `providers.tf`, and `README.md` in one shot |
| **Three-layer validation** | Per-file standards check → cross-file variable reference check → live `terraform validate` |
| **Auto-fix loop** | Heuristic regex fixes applied first, then LLM-based correction; retries up to `--max-iterations` times |
| **CREATE / UPDATE modes** | Detects an existing module in the output directory and runs in non-breaking update mode |
| **PR automation** | Pushes a feature branch and opens a PR on GitHub (`gh` CLI) or Azure DevOps (REST API) |
| **No external dependencies** | Only `openai` and `python-dotenv` are required; Terraform CLI is optional (validation skipped if absent) |

---

## Architecture

```
run_example.py          ← CLI entry point (argparse)
    │
    └─► agent_real.py   ← Core pipeline
            ├── generate_tf()           # Build LLM prompt, call Azure OpenAI / MockLLM
            ├── parse_multi_file_response()  # Split ### FILE: blocks, strip fences
            ├── validate_tf()           # terraform_standards.validate + cross-file checks + terraform validate
            ├── fix_tf()                # apply_heuristic_fixes() then LLM fix prompt
            ├── full_pipeline()         # Orchestrates generate → validate → fix loop
            └── create_pr()             # git branch → push → GitHub or ADO PR

terraform_standards.py  ← TERRAFORM_STANDARDS string + validate() regex linter
```

---

## Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.9+** | |
| **`terraform` CLI** | Must be on `PATH` for the validation step. [Download](https://developer.hashicorp.com/terraform/downloads) |
| **Azure OpenAI resource** | Optional — omit to use MockLLM |
| **`gh` CLI** | Only needed for `--pr-provider github`. [Download](https://cli.github.com/) |
| **Azure DevOps PAT** | Only needed for `--pr-provider azuredevops`. PAT scope: **Code (Read & Write)** |

---

## Installation

```bash
# Clone the repo
git clone <repo-url>
cd Terraform_AI_Agent

# Install Python dependencies
pip install -r requirements.txt
```

---

## Configuration

Copy `.env.example` to `.env` and fill in the values relevant to your setup:

```bash
cp .env.example .env
```

```dotenv
# ── Azure OpenAI (omit both to fall back to MockLLM) ─────────────────────────
AZURE_AI_ENDPOINT=https://<your-resource>.openai.azure.com
AZURE_AI_KEY=<your-api-key>
AZURE_AI_DEPLOYMENT=gpt-4o-mini
# AZURE_OPENAI_API_VERSION=2024-08-01-preview   # optional, this is the default

# ── Azure DevOps PR creation ──────────────────────────────────────────────────
# Required only when using --pr-provider azuredevops (or auto-detected)
# PAT must have: Code (Read & Write) scope
AZURE_DEVOPS_ORG_URL=https://dev.azure.com/<your-org>
AZURE_DEVOPS_PAT=<your-personal-access-token>
AZURE_DEVOPS_PROJECT=<your-project>
AZURE_DEVOPS_REPO=<your-repository-name>
# AZURE_DEVOPS_TARGET_BRANCH=main               # optional, defaults to main
```

> **No credentials?** The agent falls back to a built-in `MockLLM` that returns a hardcoded Azure App Configuration module — useful for testing the pipeline without any API keys.

---

## Usage

### Run built-in examples

Runs three pre-defined example prompts and writes output to `output/example_01/`, `output/example_02/`, and `output/example_03/`:

```bash
python run_example.py
```

### Custom prompt

```bash
python run_example.py --prompt "Create an Azure Key Vault module with RBAC"
```

Output is saved to `output/custom_module/` by default. Override with `--output-dir`:

```bash
python run_example.py --prompt "Create an Azure Key Vault module" --output-dir output/keyvault
```

### Create a PR automatically

The `--create-pr` flag pushes a feature branch and opens a PR. The provider is **auto-detected** from the git remote URL (`github.com` → GitHub, `dev.azure.com` → Azure DevOps):

```bash
python run_example.py --prompt "Create an Azure Storage Account module" --create-pr
```

Force a specific provider:

```bash
# GitHub (requires gh CLI to be authenticated)
python run_example.py --prompt "..." --create-pr --pr-provider github

# Azure DevOps (requires AZURE_DEVOPS_* env vars)
python run_example.py --prompt "..." --create-pr --pr-provider azuredevops
```

### Update an existing module

If `--output-dir` points to a directory that already contains `.tf` or `.md` files, the pipeline automatically enters **UPDATE mode**. Existing resource names, variable names, and outputs are preserved; only the requested changes are applied.

```bash
# First run — CREATE mode
python run_example.py --prompt "Create an Azure App Configuration module" --output-dir output/appconfig

# Second run — UPDATE mode (adds private endpoint to existing module)
python run_example.py --prompt "Add a private endpoint to the App Configuration module" --output-dir output/appconfig
```

### Control iteration limit

```bash
python run_example.py --prompt "..." --max-iterations 10
```

Default is `5`. Each iteration runs heuristic fixes + an LLM correction call.

### Programmatic usage

```python
from agent_real import full_pipeline

# CREATE mode
files = full_pipeline("Create an Azure Key Vault module with soft delete and RBAC.")

# UPDATE mode — pass existing files as a dict
from pathlib import Path
existing = {f.name: f.read_text() for f in Path("output/keyvault").glob("*.tf")}
files = full_pipeline("Add a private endpoint", existing_files=existing, max_iterations=5)

for filename, content in files.items():
    print(f"--- {filename} ---")
    print(content)
```

---

## Pipeline Internals

### 1. Generate

`generate_tf(request, existing_files)` builds a structured prompt that injects `TERRAFORM_STANDARDS` and calls Azure OpenAI (or `MockLLM` as fallback).

- **CREATE mode** uses `PROMPT_TEMPLATE` — full module from scratch.
- **UPDATE mode** uses `UPDATE_PROMPT_TEMPLATE` — preserves all existing names and types; appends only what is needed.

The LLM is instructed to return output using `### FILE: <filename>` separators (no markdown fences for `.tf` files).

### 2. Validate

`validate_tf(files)` runs three checks in sequence:

| Layer | What it checks |
|---|---|
| **Per-file standards** (`terraform_standards.validate`) | Required tags, no hardcoded secrets, snake_case variable names, RBAC least-privilege, storage TLS, Key Vault purge protection, VNet subnets |
| **Cross-file references** | Every `var.<name>` used in any `.tf` file must be declared in `variables.tf` |
| **`terraform validate`** | Runs `terraform init -backend=false` + `terraform validate -json` in a temporary directory for full HCL syntax and provider-schema validation |

### 3. Auto-fix loop

If validation fails, `fix_tf(files, issues)` is called:

1. **Heuristic fixes** (`apply_heuristic_fixes`) — deterministic regex patches applied first:
   - SKU casing: `"Standard"` → `"standard"`, `"Free"` → `"free"`
   - `identities {}` block renamed to `identity {}`
   - `user_assigned_identity_ids` renamed to `identity_ids`
   - Deprecated `retention_policy` blocks removed from diagnostic settings
   - `tags = merge(...)` simplified to `tags = var.tags`
   - Invalid `azurerm_app_configuration_replica` resource blocks stubbed out
   - Broken `tags` variable validation conditions corrected
2. **LLM fix pass** — if Azure OpenAI credentials are present, the issues list and current file content are sent to the LLM with precise fix instructions.

The loop retries up to `max_iterations` times. If issues remain after all iterations, the best available output is returned with a warning.

### 4. PR creation

`create_pr(branch_name, files, module_path, provider)`:

1. Writes files to `module_path`
2. Creates/resets a local git branch (`git checkout -B`)
3. Stages, commits, and pushes
4. Opens a PR via:
   - **GitHub**: `gh pr create` (requires `gh` CLI authenticated)
   - **Azure DevOps**: ADO REST API `/_apis/git/repositories/{repo}/pullrequests`

---

## Terraform Standards Enforced

The following rules are checked by `terraform_standards.validate()` and injected into every generation prompt:

| # | Rule |
|---|---|
| 1 | Every `resource` block must contain tags with `environment`, `owner`, and `cost_center` keys |
| 2 | Tags belong **only** in resource blocks — never in `output`, `variable`, or `provider` blocks |
| 3 | `output` blocks support only: `value`, `description`, `sensitive`, `depends_on` |
| 4 | `variable` blocks support only: `type`, `description`, `default`, `validation`, `sensitive`, `nullable` |
| 5 | All variable names must be `snake_case` |
| 6 | No hardcoded secrets, connection strings, or access keys — use Key Vault references or `sensitive` variables |
| 7 | Azure RBAC: never `Owner` or `Contributor` at subscription scope |
| 8 | Storage accounts: `min_tls_version = "TLS1_2"` required |
| 9 | Key Vault: `purge_protection_enabled = true` required |
| 10 | Virtual networks: at least two subnets (public + private) |
| 11 | Use `azurerm_resource_group` data source or variable — never hardcode resource group names |
| 12 | `azurerm` provider version constraint `>= 4.0` required |
| 13 | Resource local names should be `main`, not `example` |

---

## Generated Module Structure

Every generated module produces the following files:

```
output/<module-name>/
├── main.tf          # Resource definitions with tags blocks
├── variables.tf     # All input variables with types, descriptions, defaults, and validation
├── outputs.tf       # Module outputs (value + description only)
├── providers.tf     # required_providers with version constraints and terraform version floor
└── README.md        # Module documentation with usage example, inputs table, and outputs table
```

Example `providers.tf`:

```hcl
terraform {
  required_version = ">= 1.3.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
}
```

---

## Project Structure

```
Terraform_AI_Agent/
├── agent_real.py          # Core pipeline: generate, validate, fix, PR creation
├── terraform_standards.py # Org standards string + regex-based HCL linter
├── run_example.py         # CLI entry point (argparse)
├── requirements.txt       # Python dependencies (openai, python-dotenv)
├── .env.example           # Environment variable template
├── .env                   # Local secrets (git-ignored)
└── output/                # Generated modules written here (git-ignored)
```

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `No AZURE_AI_ENDPOINT/AZURE_AI_KEY set — using MockLLM` | Credentials not configured | Add `AZURE_AI_ENDPOINT` and `AZURE_AI_KEY` to `.env` |
| `Terraform validation timed out` | `terraform init` is slow (downloading providers) | Increase system timeout or pre-warm the provider cache |
| `terraform: command not found` | Terraform CLI not on PATH | [Install Terraform](https://developer.hashicorp.com/terraform/downloads) and add to PATH |
| `GitHub PR creation failed: ...` | `gh` CLI not authenticated | Run `gh auth login` |
| `ADO PR skipped: missing env vars` | Azure DevOps env vars not set | Add `AZURE_DEVOPS_ORG_URL`, `AZURE_DEVOPS_PAT`, `AZURE_DEVOPS_PROJECT`, `AZURE_DEVOPS_REPO` to `.env` |
| `Could not fix all issues after N iterations` | Complex provider-specific error | Inspect the generated files and fix manually, then re-run in UPDATE mode |
| `git push failed` | Remote not configured or no write access | Ensure `origin` remote is set and you have push access |

---

## Contributing

1. Fork and clone the repository.
2. Create a feature branch: `git checkout -b feat/your-feature`
3. Make your changes and test locally:
   ```bash
   python run_example.py --prompt "Create an Azure Storage Account module"
   ```
4. Submit a pull request with a clear description of the change.

When adding new Terraform standards, update both `TERRAFORM_STANDARDS` in `terraform_standards.py` (for prompt injection) and the `validate()` function (for automated checking).
