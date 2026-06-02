import re

TERRAFORM_STANDARDS = """
1. Required tags in every resource block: environment, owner, cost_center.
2. Azure RBAC role assignments must use least-privilege built-in roles; avoid Owner or Contributor at subscription scope.
3. Use snake_case for all variable names.
4. No hardcoded secrets, passwords, or connection strings — use Azure Key Vault references or variables marked sensitive.
5. Modules must be reusable across environments via input variables.
6. Azure Virtual Networks must include at least one public-facing and one private subnet (address_prefix).
7. All azurerm resources must use the azurerm provider with a version constraint >= 4.0.
8. Storage accounts must have min_tls_version = "TLS1_2" and public network access disabled unless explicitly required.
9. Key Vault must have soft_delete_retention_days >= 7 and purge_protection_enabled = true for production.
10. Use azurerm_resource_group data source or variable for resource group — do not hardcode resource group names.
11. Resource local name should be main not example
"""


def validate(code: str) -> str:
    issues = []

    # Only enforce tag rules on files that contain resource blocks
    has_resource_block = bool(re.search(r'^\s*resource\s+"', code, re.MULTILINE))
    if has_resource_block:
        # Accept tags = { ... } literal blocks OR tags = var.*/local.* references
        has_tags = bool(
            re.search(r"\btags\s*=\s*\{", code) or
            re.search(r"\btags\s*=\s*(var|local)\.", code)
        )
        if not has_tags:
            issues.append("Missing required tags block (environment, owner, cost_center).")
        elif re.search(r"\btags\s*=\s*\{", code):
            # Only validate key presence when tags are a literal inline block
            tags_blocks = re.findall(r"tags\s*=\s*\{([^}]*)\}", code, flags=re.S)
            for tb in tags_blocks:
                if "environment" not in tb or "owner" not in tb or "cost_center" not in tb:
                    issues.append("Tags block missing one of: environment, owner, cost_center.")
                    break

    # Hardcoded secret detection
    if re.search(r"(?i)(connection_string|primary_access_key|secondary_access_key|account_key)\s*=\s*\"[^\"]+\"", code):
        issues.append("Hardcoded secret or connection string detected; use Key Vault or sensitive variables.")
    if re.search(r"(?i)default\s*=\s*\".*(secret|password|passwd|key).*\"", code):
        issues.append("Hardcoded secret detected in variable default.")
    if re.search(r"(?i)variable\s+\".*(password|secret|passwd).*\"", code):
        issues.append("Sensitive variable name detected; add sensitive = true.")

    # Variable naming: flag CamelCase or uppercase
    if re.search(r'variable\s+"[^"]*[A-Z][^"]*"', code):
        issues.append("Variables should use snake_case (avoid CamelCase or uppercase).")

    # Azure RBAC: flag overly broad role assignments
    if re.search(r"azurerm_role_assignment", code):
        if re.search(r'role_definition_name\s*=\s*"(Owner|Contributor)"', code):
            issues.append("Role assignment uses Owner or Contributor; prefer least-privilege built-in roles.")

    # Storage account security
    if re.search(r'resource\s+"azurerm_storage_account"', code):
        if not re.search(r'min_tls_version\s*=\s*"TLS1_2"', code):
            issues.append("Storage account must set min_tls_version = \"TLS1_2\".")

    # Key Vault purge protection
    if re.search(r'resource\s+"azurerm_key_vault"', code):
        if not re.search(r"purge_protection_enabled\s*=\s*true", code):
            issues.append("Key Vault must have purge_protection_enabled = true.")

    # Virtual network subnet check
    if re.search(r'resource\s+"azurerm_virtual_network"', code):
        subnet_count = len(re.findall(r"address_prefix(?:es)?\s*=", code))
        if subnet_count < 2:
            issues.append("Virtual network should include at least two subnets (public and private).")

    return "OK" if not issues else "\n".join(issues)


if __name__ == "__main__":
    sample = '''
resource "azurerm_storage_account" "main" {
  name                     = "mystorageaccount"
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  account_replication_type = "LRS"

  tags = {
    environment = "dev"
    owner       = "platform-team"
    cost_center = "CC-1234"
  }
}
'''
    print(validate(sample))
