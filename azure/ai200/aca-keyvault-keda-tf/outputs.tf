output "resource_group_name" {
  description = "作成したリソースグループ名"
  value       = azurerm_resource_group.main.name
}

output "key_vault_name" {
  description = "作成した Key Vault 名"
  value       = azurerm_key_vault.main.name
}

output "key_vault_secret_id" {
  description = "Container App が参照するシークレットのバージョンなし ID(最新版を追跡する)"
  value       = azurerm_key_vault_secret.ai_api_key.versionless_id
}

output "user_assigned_identity" {
  description = "Container App にアタッチしたユーザー割り当てマネージド ID のクライアント ID とプリンシパル ID"
  value = {
    client_id    = azurerm_user_assigned_identity.app.client_id
    principal_id = azurerm_user_assigned_identity.app.principal_id
  }
}

output "container_app_fqdn" {
  description = "Container App の公開 FQDN"
  value       = azurerm_container_app.main.ingress[0].fqdn
}

output "log_analytics_workspace_name" {
  description = "ContainerAppConsoleLogs_CL などのカスタムログが入る Log Analytics ワークスペース名"
  value       = azurerm_log_analytics_workspace.main.name
}
