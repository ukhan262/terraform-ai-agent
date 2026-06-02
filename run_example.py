"""
run_example.py — Demonstrates the full Terraform agent pipeline.

Usage:
    python run_example.py                                              # Run all examples
    python run_example.py --prompt "Create an Azure Storage Account module"
    python run_example.py --prompt "Create a GCP Cloud Run module" --create-pr

Requires:
    pip install openai python-dotenv
    OPENAI_API_KEY in .env or environment (optional — uses mock fallback if absent)
    terraform CLI on PATH (for validation step)
"""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from agent_real import full_pipeline, create_pr


TF_EXTENSIONS = {".tf", ".md"}


def load_existing_files(output_dir: str) -> dict:
    """Load existing Terraform module files from output_dir, if any."""
    out = Path(output_dir)
    if not out.exists():
        return {}
    files = {}
    for f in out.iterdir():
        if f.is_file() and f.suffix in TF_EXTENSIONS:
            files[f.name] = f.read_text(encoding="utf-8", errors="replace")
    return files


EXAMPLES = [
    "Create an Azure App Configuration module with private endpoint and RBAC access policies.",
    "Create an AWS S3 bucket module with versioning, encryption, and lifecycle rules.",
    "Create an Azure Key Vault module with soft delete, purge protection, and access policies.",
]


def save_files(files: dict, output_dir: str) -> None:
    """Write generated module files to disk."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for filename, content in files.items():
        (out / filename).write_text(content)
        print(f"  Wrote {output_dir}/{filename}")


def run_single(request: str, output_dir: str, create_github_pr: bool = False, max_iterations: int = 5, pr_provider: str = "auto") -> dict:
    print(f"\n{'='*60}")
    print(f"REQUEST: {request}")
    print("=" * 60)

    existing_files = load_existing_files(output_dir)
    if existing_files:
        print(f" Existing module detected in '{output_dir}' ({', '.join(existing_files.keys())})")
        print(" Running in UPDATE mode — existing code will be preserved.")
    else:
        print(" No existing module found — running in CREATE mode.")

    files = full_pipeline(request, max_iterations=max_iterations, existing_files=existing_files or None)

    if not files:
        print("  Pipeline returned no files.")
        return {}

    save_files(files, output_dir)
    print(f"\n  Module written to: {output_dir}/")

    if create_github_pr:
        branch = output_dir.replace("/", "-").replace("\\", "-").replace(" ", "_")
        result = create_pr(branch_name=branch, files=files, module_path=output_dir, provider=pr_provider)
        print(f"\n  PR result: {result}")

    return files


def main():
    parser = argparse.ArgumentParser(description="Terraform AI Agent — run examples")
    parser.add_argument("--prompt", type=str, help="Custom Terraform module request")
    parser.add_argument(
        "--create-pr",
        nargs="?",
        const="true",
        default="false",
        metavar="true|false",
        help="Create a GitHub PR after generation (flag or --create-pr true/false)",
    )
    parser.add_argument(
        "--pr-provider",
        choices=["auto", "github", "azuredevops"],
        default="auto",
        help="PR provider: 'github' (requires gh CLI), 'azuredevops' (requires AZURE_DEVOPS_* env vars), or 'auto' (detected from remote URL)",
    )
    parser.add_argument("--output-dir", type=str, default=None, help="Output directory for generated files")
    parser.add_argument("--max-iterations", type=int, default=5, help="Max auto-fix iterations (default: 5)")
    args = parser.parse_args()

    create_pr_flag = str(args.create_pr).lower() not in ("false", "0", "no", "none")
    if args.prompt:
        out_dir = args.output_dir or "output/custom_module"
        run_single(args.prompt, out_dir, create_github_pr=create_pr_flag, max_iterations=args.max_iterations, pr_provider=args.pr_provider)
    else:
        for i, example in enumerate(EXAMPLES, start=1):
            out_dir = args.output_dir or f"output/example_{i:02d}"
            run_single(example, out_dir, create_github_pr=create_pr_flag, max_iterations=args.max_iterations, pr_provider=args.pr_provider)

    print("\nDone.")


if __name__ == "__main__":
    main()
