data "azuread_client_config" "current" {}

resource "azuread_application" "github_oidc" {
  display_name     = "${var.prefix}-github-oidc-app"
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.current.object_id]
  notes            = "SC-300 hands-on: Secretless Workload Identity Federation for GitHub Actions"
}

resource "azuread_service_principal" "github_oidc" {
  client_id                    = azuread_application.github_oidc.client_id
  app_role_assignment_required = true
  owners                       = [data.azuread_client_config.current.object_id]
  notes                        = "Enterprise Application instance for ${azuread_application.github_oidc.display_name}"
}

resource "azuread_application_federated_identity_credential" "main_branch" {
  application_id = azuread_application.github_oidc.id
  display_name   = "github-branch-${var.github_branch}"
  description    = "GitHub Actions workflows on ${var.github_branch} branch (without job environment)"
  audiences      = ["api://AzureADTokenExchange"]
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "repo:${var.github_org}/${var.github_repo}:ref:refs/heads/${var.github_branch}"
}

resource "azuread_application_federated_identity_credential" "production_env" {
  application_id = azuread_application.github_oidc.id
  display_name   = "github-env-${var.github_environment}"
  description    = "GitHub Actions jobs targeting the ${var.github_environment} environment"
  audiences      = ["api://AzureADTokenExchange"]
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "repo:${var.github_org}/${var.github_repo}:environment:${var.github_environment}"
}
