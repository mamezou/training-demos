output "policy_state" {
  description = "条件付きアクセスポリシーの適用状態"
  value       = var.policy_state
}

output "break_glass_group_object_id" {
  description = "緊急アクセス除外グループの Object ID"
  value       = azuread_group.break_glass_exclusion.object_id
}

output "named_location_id" {
  description = "信頼済み名前付き場所の ID"
  value       = azuread_named_location.corp_hq_ip.id
}

output "custom_auth_strength_id" {
  description = "カスタム認証強度ポリシーの ID"
  value       = azuread_authentication_strength_policy.phishing_resistant_custom.id
}

output "conditional_access_policies" {
  description = "作成した2本の条件付きアクセスポリシー"
  value = {
    admin_phishing_resistant = azuread_conditional_access_policy.privileged_roles_phishing_resistant.display_name
    block_legacy_auth        = azuread_conditional_access_policy.block_legacy_auth.display_name
  }
}
