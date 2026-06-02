import os
import re
import json
import base64
import urllib.request
import urllib.error
import subprocess
import tempfile
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from terraform_standards import validate, TERRAFORM_STANDARDS

AZURE_AI_ENDPOINT = os.getenv("AZURE_AI_ENDPOINT")
AZURE_AI_KEY = os.getenv("AZURE_AI_KEY")
AZURE_AI_DEPLOYMENT = os.getenv("AZURE_AI_DEPLOYMENT", "gpt-4o-mini")

PROMPT_TEMPLATE = """
You are an expert Terraform generator. Follow these org standards exactly:
{standards}

User request:
{request}

Produce a complete, production-ready, reusable Terraform module with proper enterprise structure.

Generate the following files with clear separators:

### FILE: main.tf
<main resource definitions with proper tags blocks in resource blocks only>

### FILE: variables.tf
<all input variables with descriptions, types, defaults, and validation>

### FILE: outputs.tf
<all outputs with value and description only - NO tags, NO other arguments>

### FILE: providers.tf
<required provider versions, terraform version constraints, and provider configurations>

### FILE: README.md
<module documentation with description, usage example, inputs table, outputs table, requirements>

CRITICAL Terraform Syntax Rules:
- Tags ONLY go inside resource blocks, NOT in output/variable/provider blocks
- Output blocks ONLY support: value, description, sensitive, depends_on
- Variable blocks ONLY support: type, description, default, validation, sensitive, nullable
- Provider blocks do NOT have tags 
- Always close ALL braces properly - verify each opening brace has a closing brace
- Use proper HCL syntax - check for missing commas, quotes, and braces

Resource-Specific Requirements:
- Storage accounts: must set min_tls_version = "TLS1_2"
- Key Vault: must set purge_protection_enabled = true and soft_delete_retention_days >= 7
- Role assignments: use least-privilege built-in roles; never Owner or Contributor at subscription scope
- Virtual networks: must include at least two subnets, public-facing and private
- App Configuration: use `sku = "standard"` for production; `sku = "free"` for dev/test only, always lowercase
- App Configuration replicas: use `replica {{ name = "..." location = "..." }}` nested blocks inside `azurerm_app_configuration` — do NOT use a separate `azurerm_app_configuration_replica` resource
- variable "tags" validation conditions MUST reference `var.tags` directly — use `condition = alltrue([for k, v in var.tags : can(tostring(v))])` or omit the validation block entirely
- Managed Identity: prefer user-assigned or system-assigned managed identity over service principals with secrets

Ensure:
- Include required tags: environment, owner, cost_center in RESOURCE blocks only
- Use tags = local.merged_tags for every resource that supports tags
- Use snake_case for all variable names
- No hardcoded secrets or credentials
- Least-privilege IAM policies, avoid Resource = "*"
- Proper variable validation and constraints
- Clear descriptions for all variables and outputs
- Module should be reusable across environments
- Include usage examples in README
- Use ONLY current, non-deprecated resource types and arguments
- Follow latest provider best practices
- Use required_providers block with version constraints
- Specify minimum terraform version in providers.tf
- Use terraform.workspace or variables for environment-specific values
- Avoid deprecated syntax, for example use for_each over count when appropriate
- Virtual link and Private DNS zone integration should not happen in the same module as the resource deployment
- If a resource is eligible for private endpoints, it must have a private endpoint defined in the same module and the subnet ID for the private endpoint must be passed from a variable
- If a resource needs to have a DNS record, the private DNS zone ID must be passed from a variable
- If a resource supports diagnostic settings, it must have a diagnostic setting defined in the same module and the Log Analytics workspace ID for the diagnostic setting must be passed from a variable
- RBACs at the resource level must allow a list of objects
- The RBAC variable should be a list of objects with the following attributes:
  - object_id
  - object_type, one of User, Group, ServicePrincipal
  - role_definition_name
- The code should iterate through the list and create a role assignment for each object
- Do not use for_each on the azurerm_role_assignment resource directly with a plain list of object IDs

IMPORTANT: Return ONLY raw Terraform code with ### FILE: separators.
For .tf files: DO NOT wrap content in markdown code fences.
For README.md ONLY: use ```hcl fenced code blocks for the usage example section.
Return clean, parseable content only.
"""


UPDATE_PROMPT_TEMPLATE = """
You are an expert Terraform engineer performing an incremental update to an existing module.
Follow these org standards exactly:
{standards}

User request (what to add or change):
{request}

EXISTING MODULE FILES (do not break these):
{existing_files}

UPDATE RULES — you MUST follow all of these:
- Preserve ALL existing resource names, variable names, and output names exactly
- Do NOT remove any existing variables, outputs, or resources unless the user explicitly asks
- Do NOT change existing variable types or defaults unless required by the request
- Only ADD or MODIFY what is needed to satisfy the request
- If adding new variables, append them to variables.tf without changing existing ones
- If adding new outputs, append them to outputs.tf without changing existing ones
- Ensure no existing callers of this module would receive a breaking change

CRITICAL Terraform Syntax Rules:
- Tags ONLY go inside resource blocks, NOT in output/variable/provider blocks
- Output blocks ONLY support: value, description, sensitive, depends_on
- Variable blocks ONLY support: type, description, default, validation, sensitive, nullable
- Always close ALL braces properly
- Use proper HCL syntax

IMPORTANT: Return the COMPLETE updated module with ALL files using ### FILE: separators.
For .tf files: DO NOT use markdown code fences.
For README.md ONLY: use ```hcl fenced code blocks for the usage example section.
Return clean, parseable content only.
"""


class MockLLM:
    @staticmethod
    def generate(prompt: str) -> str:
        return """### FILE: main.tf
resource "azurerm_app_configuration" "main" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.sku

  tags = {
    environment = var.environment
    owner       = var.owner
    cost_center = var.cost_center
  }
}

### FILE: variables.tf
variable "name" {
  type        = string
  description = "Name of the App Configuration instance."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group to deploy into."
}

variable "location" {
  type        = string
  description = "Azure region."
  default     = "eastus"
}

variable "sku" {
  type        = string
  description = "SKU tier: Free or Standard."
  default     = "standard"
  validation {
    condition     = contains(["free", "standard"], lower(var.sku))
    error_message = "sku must be 'free' or 'standard'."
  }
}

variable "environment" {
  type        = string
  description = "Deployment environment (e.g. dev, staging, prod)."
}

variable "owner" {
  type        = string
  description = "Team or individual that owns this resource."
}

variable "cost_center" {
  type        = string
  description = "Cost center for billing."
}

### FILE: outputs.tf
output "id" {
  value       = azurerm_app_configuration.main.id
  description = "Resource ID of the App Configuration instance."
}

output "endpoint" {
  value       = azurerm_app_configuration.main.endpoint
  description = "Endpoint URL of the App Configuration instance."
}

### FILE: providers.tf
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

### FILE: README.md
# Azure App Configuration Module

Deploys an Azure App Configuration instance with required org tags.

## Usage

```hcl
module "app_config" {
  source              = "./modules/app_configuration"
  name                = "myapp-config"
  resource_group_name = "my-rg"
  location            = "eastus"
  sku                 = "standard"
  environment         = "prod"
  owner               = "platform-team"
  cost_center         = "CC-1234"
}
```
"""


def call_azure_ai(prompt: str) -> str:
    try:
        from openai import AzureOpenAI

        client = AzureOpenAI(
            azure_endpoint=AZURE_AI_ENDPOINT,
            api_key=AZURE_AI_KEY,
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-08-01-preview"),
        )
        response = client.chat.completions.create(
            model=AZURE_AI_DEPLOYMENT,
            messages=[{"role": "user", "content": prompt}],
            max_completion_tokens=3000,
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"Azure AI call failed: {e}")
        print("Falling back to MockLLM...")
        return MockLLM.generate(prompt)


def llm(prompt: str) -> str:
    if AZURE_AI_ENDPOINT and AZURE_AI_KEY:
        return call_azure_ai(prompt)
    print("No AZURE_AI_ENDPOINT/AZURE_AI_KEY set — using MockLLM.")
    return MockLLM.generate(prompt)


def generate_tf(request: str, existing_files: dict = None) -> dict:
    """Generate or update Terraform module files. Returns dict of {filename: content}"""
    if existing_files:
        existing_str = "\n\n".join([f"### FILE: {name}\n{content}" for name, content in existing_files.items()])
        prompt = UPDATE_PROMPT_TEMPLATE.format(
            standards=TERRAFORM_STANDARDS,
            request=request,
            existing_files=existing_str,
        )
    else:
        prompt = PROMPT_TEMPLATE.format(standards=TERRAFORM_STANDARDS, request=request)
    result = llm(prompt)
    return parse_multi_file_response(result)


def parse_multi_file_response(response: str) -> dict:
    """Parse LLM response with ### FILE: separators into dict of files"""
    files = {}
    pattern = r"###\s*FILE:\s*([\w\.-]+)\s*\n(.*?)(?=###\s*FILE:|$)"
    matches = re.findall(pattern, response, re.DOTALL | re.IGNORECASE)
    
    if matches:
        for filename, content in matches:
            # Strip markdown code fences if present
            cleaned_content = content.strip()
            # Remove opening code fence (```hcl, ```terraform, ```)
            cleaned_content = re.sub(r'^```(?:hcl|terraform)?\s*\n', '', cleaned_content)
            # Remove closing code fence
            cleaned_content = re.sub(r'\n```\s*$', '', cleaned_content)
            
            # Fix common LLM mistakes in outputs.tf
            if filename.strip() == 'outputs.tf':
                cleaned_content = fix_output_syntax(cleaned_content)
            
            files[filename.strip()] = cleaned_content.strip()
    else:
        # Fallback: treat entire response as main.tf
        content = response.strip()
        content = re.sub(r'^```(?:hcl|terraform)?\s*\n', '', content)
        content = re.sub(r'\n```\s*$', '', content)
        files["main.tf"] = content.strip()
    
    return files


def fix_output_syntax(content: str) -> str:
    """Remove invalid arguments from output blocks (e.g., tags)"""
    # Remove tags blocks from output definitions
    # Pattern: find output blocks and remove tags = { ... } from them
    def remove_invalid_output_args(match):
        output_block = match.group(0)
        # Remove tags blocks
        output_block = re.sub(r'\s*tags\s*=\s*\{[^}]*\}\s*', '\n', output_block, flags=re.DOTALL)
        # Remove other invalid args (type, default, validation, etc.)
        output_block = re.sub(r'\s*type\s*=\s*[^\n]+\n', '\n', output_block)
        output_block = re.sub(r'\s*default\s*=\s*[^\n]+\n', '\n', output_block)
        return output_block
    
    # Match output blocks
    content = re.sub(
        r'output\s+"[^"]+"\s*\{[^}]*\}',
        remove_invalid_output_args,
        content,
        flags=re.DOTALL
    )
    
    return content


def run_terraform_validate(files: dict) -> str:
    """Run actual terraform validate on generated files"""
    import shutil
    
    # Create temp directory
    temp_dir = tempfile.mkdtemp(prefix="tf-validate-")
    try:
        # Write all files
        for filename, content in files.items():
            file_path = Path(temp_dir) / filename
            file_path.write_text(content)
        
        # Run terraform init
        init_result = subprocess.run(
            ["terraform", "init", "-backend=false"],
            cwd=temp_dir,
            capture_output=True,
            text=True,
            timeout=60
        )
        
        if init_result.returncode != 0:
            return f"Terraform init failed:\n{init_result.stderr}"
        
        # Run terraform validate
        validate_result = subprocess.run(
            ["terraform", "validate", "-json"],
            cwd=temp_dir,
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if validate_result.returncode != 0:
            # Parse JSON output for better error messages
            try:
                import json
                result = json.loads(validate_result.stdout)
                if not result.get("valid", False):
                    errors = []
                    for diag in result.get("diagnostics", []):
                        severity = diag.get("severity", "error")
                        summary = diag.get("summary", "")
                        detail = diag.get("detail", "")
                        errors.append(f"{severity.upper()}: {summary}\n{detail}")
                    return "\n".join(errors)
            except:
                pass
            return f"Terraform validation failed:\n{validate_result.stderr}"
        
        return "OK"
    
    except subprocess.TimeoutExpired:
        return "Terraform validation timed out"
    except Exception as e:
        return f"Terraform validation error: {str(e)}"
    finally:
        # Cleanup
        try:
            shutil.rmtree(temp_dir)
        except:
            pass


def validate_tf(files: dict) -> str:
    """Validate all .tf files in the module"""
    issues = []
    
    # First, validate individual files against standards
    for filename, content in files.items():
        if filename.endswith('.tf'):
            result = validate(content)
            if result != "OK":
                issues.append(f"{filename}: {result}")
    
    # Cross-file validation: check for undefined variable references
    defined_vars = set()
    if 'variables.tf' in files:
        var_matches = re.findall(r'variable\s+"([^"]+)"', files['variables.tf'])
        defined_vars = set(var_matches)
    
    # Check all .tf files for var. references
    for filename, content in files.items():
        if filename.endswith('.tf'):
            var_refs = re.findall(r'var\.(\w+)', content)
            for var_ref in var_refs:
                if var_ref not in defined_vars:
                    issues.append(f"{filename}: References undeclared variable 'var.{var_ref}'")
    
    # Run actual terraform validate (most comprehensive check)
    tf_issues = run_terraform_validate(files)
    if tf_issues != "OK":
        issues.append(f"Terraform validation: {tf_issues}")
    
    return "OK" if not issues else "\n".join(issues)


def fix_tf(files: dict, issues: str) -> dict:
    """Fix issues in Terraform files"""
    # Heuristic fixes applied BEFORE calling LLM — reduces wasted iterations
    files = apply_heuristic_fixes(files)

    if AZURE_AI_ENDPOINT and AZURE_AI_KEY:
        # Use LLM to fix issues
        files_str = "\n\n".join([f"### FILE: {name}\n{content}" for name, content in files.items()])
        fix_prompt = f"""The following Terraform module has validation issues that MUST be fixed:

ISSUES:
{issues}

CURRENT MODULE FILES:
{files_str}

FIX INSTRUCTIONS:
1. Fix ALL issues listed above
2. If a variable is referenced but not declared, add it to variables.tf with proper type and description
3. If tags are in output blocks, remove them (outputs only support: value, description, sensitive)
4. If provider uses undefined variables, add them to variables.tf
5. Ensure all braces are properly closed
6. Keep all existing working code intact

AZURE-SPECIFIC FIX RULES (common LLM mistakes to correct):
- `azurerm_app_configuration` uses `identity` block, NOT `identities`
- `azurerm_app_configuration_replica` is NOT a valid resource type — replicas are `replica {{  }}` nested blocks inside `azurerm_app_configuration`
- `azurerm_monitor_diagnostic_setting` does NOT support `retention_policy`, `time_grain`, or `metric` — use `enabled_log` and `enabled_metric` blocks
- `azurerm_private_dns_a_record` requires `zone_name`, `resource_group_name`, `name`, `ttl`, `records` arguments
- Tags must be simple key=string pairs — do NOT use merge() or dynamic expressions inside a tags block; use a flat map variable instead
- `identity` block uses `type` and optionally `identity_ids`, NOT `user_assigned_identity_ids`
- SKU values must be lowercase: "free" or "standard", NOT "Free" or "Standard"
- variable "tags" validation conditions MUST reference `var.tags` directly — use: `condition = alltrue([for k, v in var.tags : can(tostring(v))])` or simply remove the validation block

IMPORTANT: Return the COMPLETE corrected module with ### FILE: separators.
For .tf files: DO NOT use markdown code fences.
For README.md ONLY: use ```hcl fenced code blocks for the usage example section.
Return clean, parseable content only.
"""
        result = llm(fix_prompt)
        if result:
            return parse_multi_file_response(result)
    
    # Heuristic fallback (no LLM available)
    files = apply_heuristic_fixes(files)
    return files


def apply_heuristic_fixes(files: dict) -> dict:
    """Apply deterministic fixes for common LLM-generated Terraform mistakes."""
    if "main.tf" not in files:
        return files

    content = files["main.tf"]

    # SKU casing
    content = re.sub(r'(sku\s*=\s*)"Standard"', r'\1"standard"', content)
    content = re.sub(r'(sku\s*=\s*)"Free"', r'\1"free"', content)

    # Invalid inline ternary expressions inside tags blocks
    content = re.sub(r'\n\s*\([^)]+\?[^:]+:[^)]+\)[^\n]*', '', content)

    # azurerm_app_configuration: rename `identities` block to `identity`
    content = re.sub(r'\bidentities\s*\{', 'identity {', content)

    # identity block: rename user_assigned_identity_ids → identity_ids
    content = re.sub(r'\buser_assigned_identity_ids\b', 'identity_ids', content)

    # Diagnostic settings: remove deprecated retention_policy blocks entirely
    content = re.sub(
        r'\s*retention_policy\s*\{[^}]*\}', '', content, flags=re.DOTALL
    )
    # Remove deprecated time_grain and metric arguments
    content = re.sub(r'\s*time_grain\s*=\s*"[^"]*"\n', '\n', content)

    # Tags: replace merge(var.tags, {...}) with just var.tags (safe fallback)
    content = re.sub(
        r'tags\s*=\s*merge\s*\([^)]+\)',
        'tags = var.tags',
        content,
        flags=re.DOTALL
    )

    # azurerm_app_configuration_replica is not a valid resource type.
    # Remove any standalone resource block for it — replicas must be nested
    # blocks inside azurerm_app_configuration (handled by the LLM in the next pass).
    content = re.sub(
        r'resource\s+"azurerm_app_configuration_replica"\s+"[^"]+"\s*\{[^}]*\}',
        '# replica blocks must be nested inside azurerm_app_configuration',
        content,
        flags=re.DOTALL
    )

    # If tags = var.tags is now used, ensure variables.tf declares it
    if "var.tags" in content and "variables.tf" in files:
        if 'variable "tags"' not in files["variables.tf"]:
            files["variables.tf"] += '''
variable "tags" {
  type        = map(string)
  description = "Additional tags to apply to all resources."
  default     = {}
}
'''

    files["main.tf"] = content

    # Fix invalid tags validation conditions in variables.tf
    if "variables.tf" in files:
        varcontent = files["variables.tf"]
        # Replace complex for-loop validation conditions on the tags variable
        # (Terraform requires the condition to reference var.tags directly)
        varcontent = re.sub(
            r'(variable\s+"tags"\s*\{[^}]*?validation\s*\{[^}]*?)'
            r'condition\s*=\s*length\s*\(\s*\[for[^\]]*\][^)]*\)\s*==\s*[^\n]+',
            r'\1condition     = alltrue([for k, v in var.tags : can(tostring(v))])',
            varcontent,
            flags=re.DOTALL
        )
        # Remove any leftover lone validation blocks with broken for-loop conditions
        varcontent = re.sub(
            r'validation\s*\{\s*condition\s*=\s*length\s*\(\s*\[for\s+k\s+in\s+keys\(var\.tags\)[^\}]*\}',
            '',
            varcontent,
            flags=re.DOTALL
        )
        files["variables.tf"] = varcontent

    return files


def full_pipeline(user_request: str, max_iterations: int = 3, existing_files: dict = None) -> dict:
    """Run the full agent pipeline. Returns dict of {filename: content}"""
    print(f"\n Starting pipeline for: {user_request}")

    if existing_files:
        print(f" Found existing module ({len(existing_files)} files) — running in UPDATE mode.")

    # Step 1: Generate or update code
    print("\n Generating Terraform module...")
    files = generate_tf(user_request, existing_files=existing_files)
    
    if not files:
        print(" Failed to generate initial code")
        return {}
    
    print(f" Generated {len(files)} files: {', '.join(files.keys())}")
    
    # Step 2: Validate
    print("\n Validating module...")
    issues = validate_tf(files)
    
    if issues == "OK":
        print(" Validation passed!")
        return files
    
    print(f"[WARN] Validation issues found:\n{issues}")
    
    # Step 3: Auto-fix loop
    iter_count = 0
    while issues != "OK" and iter_count < max_iterations:
        iter_count += 1
        print(f"\n[FIX] Auto-fix iteration {iter_count}/{max_iterations}...")
        
        fixed_files = fix_tf(files, issues)
        if fixed_files == files:
            print("  No changes made by fix attempt")
            break
        
        files = fixed_files
        issues = validate_tf(files)
        
        if issues == "OK":
            print(f" Validation passed after {iter_count} iteration(s)!")
        else:
            print(f"  Still have issues:\n{issues}")
    
    if issues != "OK":
        print(f"\n Could not fix all issues after {max_iterations} iterations")
        print("Returning module with remaining issues.")
    
    return files


def _git(*args, cwd=None):
    """Run a git command and return the CompletedProcess result."""
    return subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True)


def _detect_pr_provider() -> str:
    """Infer PR provider from the origin remote URL. Returns 'github', 'azuredevops', or 'unknown'."""
    result = _git("remote", "get-url", "origin")
    if result.returncode != 0:
        return "unknown"
    url = result.stdout.strip().lower()
    if "github.com" in url:
        return "github"
    if "dev.azure.com" in url or "visualstudio.com" in url:
        return "azuredevops"
    return "unknown"


def _prepare_branch(branch_name: str, files: dict, module_path: str) -> str:
    """Write files, create/reset branch, stage, commit, and push.

    Returns an error string on failure, or empty string on success.
    """
    repo_result = _git("rev-parse", "--show-toplevel")
    if repo_result.returncode != 0:
        return f"Not inside a git repo: {repo_result.stderr.strip()}"
    repo_root = repo_result.stdout.strip()

    work_dir = Path(module_path)
    work_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in files.items():
        (work_dir / filename).write_text(content)

    # -B resets the branch if it already exists, avoiding "branch already exists" errors
    r = _git("checkout", "-B", branch_name, cwd=repo_root)
    if r.returncode != 0:
        return f"git checkout failed: {r.stderr.strip()}"

    r = _git("add", str(work_dir), cwd=repo_root)
    if r.returncode != 0:
        return f"git add failed: {r.stderr.strip()}"

    # Only commit when there are staged changes
    status = _git("status", "--porcelain", cwd=repo_root)
    if status.stdout.strip():
        r = _git("commit", "-m", f"feat: add Terraform module ({branch_name})", cwd=repo_root)
        if r.returncode != 0:
            return f"git commit failed: {r.stderr.strip()}"

    r = _git("push", "-u", "origin", branch_name, cwd=repo_root)
    if r.returncode != 0:
        return f"git push failed: {r.stderr.strip()}"

    return ""


def create_github_pr(branch_name: str, title: str, description: str) -> str:
    """Open a GitHub PR using the gh CLI. The branch must already be pushed."""
    try:
        result = subprocess.run(
            ["gh", "pr", "create", "--title", title, "--body", description, "--head", branch_name],
            capture_output=True, text=True, check=True,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        return f"GitHub PR creation failed: {e.stderr.strip() or str(e)}"


def create_ado_pr(branch_name: str, title: str, description: str) -> str:
    """Open an Azure DevOps PR via REST API. The branch must already be pushed.

    Required env vars:
        AZURE_DEVOPS_ORG_URL   — e.g. https://dev.azure.com/myorg
        AZURE_DEVOPS_PAT       — Personal Access Token with Code (Read & Write) scope
        AZURE_DEVOPS_PROJECT   — ADO project name
        AZURE_DEVOPS_REPO      — ADO repository name
        AZURE_DEVOPS_TARGET_BRANCH — target branch for the PR (default: main)
    """
    org_url = os.getenv("AZURE_DEVOPS_ORG_URL", "").rstrip("/")
    pat = os.getenv("AZURE_DEVOPS_PAT", "")
    project = os.getenv("AZURE_DEVOPS_PROJECT", "")
    repo = os.getenv("AZURE_DEVOPS_REPO", "")
    target_branch = os.getenv("AZURE_DEVOPS_TARGET_BRANCH", "main")

    missing = [k for k, v in {
        "AZURE_DEVOPS_ORG_URL": org_url,
        "AZURE_DEVOPS_PAT": pat,
        "AZURE_DEVOPS_PROJECT": project,
        "AZURE_DEVOPS_REPO": repo,
    }.items() if not v]
    if missing:
        return f"ADO PR skipped: missing env vars: {', '.join(missing)}"

    api_url = (
        f"{org_url}/{project}/_apis/git/repositories/{repo}"
        f"/pullrequests?api-version=7.1"
    )
    payload = json.dumps({
        "sourceRefName": f"refs/heads/{branch_name}",
        "targetRefName": f"refs/heads/{target_branch}",
        "title": title,
        "description": description,
    }).encode("utf-8")

    token = base64.b64encode(f":{pat}".encode()).decode()
    req = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            result = json.loads(resp.read().decode())
            pr_id = result.get("pullRequestId", "")
            return f"ADO PR #{pr_id}: {org_url}/{project}/_git/{repo}/pullrequest/{pr_id}"
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        return f"ADO PR creation failed (HTTP {e.code}): {body}"
    except urllib.error.URLError as e:
        return f"ADO PR creation failed (network): {e.reason}"


def create_pr(
    branch_name: str,
    files: dict,
    module_path: str = None,
    provider: str = "auto",
) -> str:
    """Write files, push a branch, and open a PR on GitHub or Azure DevOps.

    Args:
        branch_name: Name of the feature branch to create/reset and push.
        files:       Dict of {filename: content} to write before committing.
        module_path: Directory to write files into (defaults to a temp dir).
        provider:    'github', 'azuredevops', or 'auto' (detected from remote URL).
    """
    work_dir = module_path or tempfile.mkdtemp(prefix="tf-pr-")
    title = f"feat: add Terraform module ({branch_name})"
    description = "Auto-generated Terraform module via AI agent pipeline."

    err = _prepare_branch(branch_name, files, work_dir)
    if err:
        return f"PR creation failed: {err}"

    if provider == "auto":
        provider = _detect_pr_provider()

    if provider == "azuredevops":
        return create_ado_pr(branch_name, title, description)
    if provider == "github":
        return create_github_pr(branch_name, title, description)
    return (
        f"PR creation skipped: could not detect provider from remote URL. "
        f"Pass --pr-provider github or --pr-provider azuredevops explicitly."
    )


if __name__ == "__main__":
    sample = "Create an Azure App Configuration module with a basic setup."
    print(full_pipeline(sample))