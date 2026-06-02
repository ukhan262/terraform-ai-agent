# Copilot Instructions

## Architecture

This repo is a Python-based AI agent pipeline that generates, validates, and auto-fixes Terraform modules using an Azure OpenAI LLM (or a built-in mock fallback).

**Core files:**
- `agent_real.py` — Orchestrates the full pipeline: generate → validate → heuristic-fix → LLM-fix loop → optional PR creation. Contains `MockLLM`, `create_pr`, and all pipeline logic.
- `terraform_standards.py` — Defines `TERRAFORM_STANDARDS` (org rules injected into LLM prompts) and `validate(code)` (regex-based HCL linter).
- `run_example.py` — CLI entry point with `--prompt`, `--create-pr`, `--pr-provider`, `--output-dir`, `--max-iterations` flags. Supports CREATE and UPDATE modes.

## Environment Setup

```bash
pip install openai python-dotenv
```

Copy `.env.example` to `.env` and fill in values:
```
# LLM (omit AZURE_AI_ENDPOINT/KEY to fall back to MockLLM)
AZURE_AI_ENDPOINT=https://<your-resource>.openai.azure.com
AZURE_AI_KEY=<your-api-key>
AZURE_AI_DEPLOYMENT=gpt-4o-mini

# Azure DevOps PR creation (only needed with --create-pr --pr-provider azuredevops)
# PAT requires: Code (Read & Write) scope
AZURE_DEVOPS_ORG_URL=https://dev.azure.com/<your-org>
AZURE_DEVOPS_PAT=<your-pat>
AZURE_DEVOPS_PROJECT=<project>
AZURE_DEVOPS_REPO=<repository>
# AZURE_DEVOPS_TARGET_BRANCH=main   # optional, defaults to main
```

Omit `AZURE_AI_ENDPOINT`/`AZURE_AI_KEY` to use the built-in `MockLLM` fallback (returns a hardcoded Azure App Configuration module).

`terraform` CLI must be on `PATH` for the `run_terraform_validate()` step (`terraform init -backend=false` + `terraform validate -json` in a temp dir).

## Running the Pipeline

```bash
# Run all built-in examples
python run_example.py

# Run a single custom prompt
python run_example.py --prompt "Create an Azure Key Vault module with RBAC"

# Run and create a PR — provider auto-detected from remote URL (github.com → GitHub, dev.azure.com → ADO)
python run_example.py --prompt "..." --create-pr

# Force GitHub PR (requires gh CLI auth)
python run_example.py --prompt "..." --create-pr --pr-provider github

# Force Azure DevOps PR (requires AZURE_DEVOPS_* env vars; PAT needs Code Read & Write scope)
python run_example.py --prompt "..." --create-pr --pr-provider azuredevops

# Run with a specific output directory and iteration cap
python run_example.py --prompt "..." --output-dir output/mymodule --max-iterations 5
```

`run_example.py` detects an existing module in `--output-dir` and automatically switches to **UPDATE mode** — preserving existing resources, variables, and outputs while applying only the requested changes.

To invoke programmatically:
```python
from agent_real import full_pipeline
files = full_pipeline("Create an Azure App Configuration module with RBAC.")
```

## Pipeline Flow

1. **`generate_tf(request, existing_files)`** — If `existing_files` is provided, uses `UPDATE_PROMPT_TEMPLATE` (preserves existing names/types); otherwise uses `PROMPT_TEMPLATE`. Injects `TERRAFORM_STANDARDS`. Calls Azure OpenAI or `MockLLM`.
2. **`parse_multi_file_response(response)`** — Splits on `### FILE: <name>` separators; strips markdown fences; calls `fix_output_syntax()` on `outputs.tf` to remove invalid arguments.
3. **`validate_tf(files)`** — Three-layer check:
   - Per-file: `terraform_standards.validate()` (regex rules)
   - Cross-file: all `var.<name>` references must be declared in `variables.tf`
   - Binary: `run_terraform_validate()` via subprocess in a temp dir
4. **`fix_tf(files, issues)`** — Runs `apply_heuristic_fixes()` first (deterministic regex fixes), then sends issues + files to LLM for correction if credentials are set.
5. Loop repeats up to `max_iterations` (default 3 in `full_pipeline`, 5 in `run_example.py`).

## Key Conventions

### Terraform Standards (enforced by `terraform_standards.validate`)
- Required tags in every resource block: `environment`, `owner`, `cost_center`
- Tags belong **only** in resource blocks — never in `output`, `variable`, or `provider` blocks
- `output` blocks only support: `value`, `description`, `sensitive`, `depends_on`
- `variable` blocks only support: `type`, `description`, `default`, `validation`, `sensitive`, `nullable`
- All variable names must be `snake_case`
- No hardcoded secrets (connection strings, access keys, passwords)
- Azure RBAC: never `Owner` or `Contributor` at subscription scope
- Storage accounts: `min_tls_version = "TLS1_2"` required
- Key Vault: `purge_protection_enabled = true` required
- Virtual networks: at least two subnets (public + private)

### LLM Prompt Contract
- Output uses `### FILE: <filename>` separators — no markdown fences
- `parse_multi_file_response` regex: `r"###\s*FILE:\s*([\w\.-]+)\s*\n(.*?)(?=###\s*FILE:|$)"`
- If no separators found, entire response becomes `main.tf`

### Azure-Specific HCL Patterns (enforced by `apply_heuristic_fixes` and fix prompts)
- `azurerm_app_configuration` uses an `identity {}` block (not `identities {}`)
- `identity` block uses `identity_ids` (not `user_assigned_identity_ids`)
- Replicas are **nested blocks** inside `azurerm_app_configuration` — `azurerm_app_configuration_replica` is not a valid resource type
- `azurerm_monitor_diagnostic_setting` uses `enabled_log`/`enabled_metric` blocks — no `retention_policy`, `time_grain`, or `metric`
- SKU values must be lowercase: `"free"` or `"standard"` (not `"Free"`/`"Standard"`)
- `variable "tags"` validation must reference `var.tags` directly: `condition = alltrue([for k, v in var.tags : can(tostring(v))])`
- Use `tags = var.tags` (flat map variable) rather than `merge()` inside tags blocks
- RBAC variables must be a list of objects with `object_id`, `object_type`, `role_definition_name`; iterate with `for_each = { for r in var.rbac_assignments : r.object_id => r }`
- Resources eligible for private endpoints must define a private endpoint in the same module with `subnet_id` from a variable
- Diagnostic settings must be in the same module with `log_analytics_workspace_id` from a variable
- Private DNS zone integration belongs in a **separate** module — not alongside resource deployment
- Resource local names should be `main`, not `example`
- Use `azurerm_resource_group` data source or variable — never hardcode resource group names

### Module Structure
Generated modules always produce: `main.tf`, `variables.tf`, `outputs.tf`, `providers.tf`, `README.md`

Generated output is saved to `output/<module-name>/` by default.
