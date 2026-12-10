output "tenant_id" {
  description = "Microsoft Entra テナント ID"
  value       = data.azuread_client_config.current.tenant_id
}

output "client_id" {
  description = "アプリケーション(クライアント) ID"
  value       = azuread_application.github_oidc.client_id
}

output "application_object_id" {
  description = "アプリの登録(Application Object)の Object ID"
  value       = azuread_application.github_oidc.object_id
}

output "service_principal_object_id" {
  description = "エンタープライズアプリケーション(Service Principal)の Object ID"
  value       = azuread_service_principal.github_oidc.object_id
}

output "trusted_oidc_subjects" {
  description = "登録した2種類の OIDC subject クレーム"
  value = {
    branch_workflow = azuread_application_federated_identity_credential.main_branch.subject
    env_workflow    = azuread_application_federated_identity_credential.production_env.subject
  }
}
