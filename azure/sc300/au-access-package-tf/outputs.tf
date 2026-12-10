output "test_users" {
  description = "作成した検証ユーザー一覧(東京AU内・東京ヘルプデスク・AU外)"
  value = {
    soc_analyst_in_au     = azuread_user.soc_analyst.user_principal_name
    tokyo_scoped_helpdesk = azuread_user.branch_helpdesk.user_principal_name
    osaka_user_outside_au = azuread_user.osaka_employee.user_principal_name
  }
}

output "dynamic_group" {
  description = "動的セキュリティグループの情報"
  value = {
    object_id    = azuread_group.soc_dynamic.object_id
    display_name = azuread_group.soc_dynamic.display_name
  }
}

output "administrative_unit" {
  description = "東京支社 管理単位(AU)の情報"
  value = {
    object_id    = azuread_administrative_unit.tokyo_branch.object_id
    display_name = azuread_administrative_unit.tokyo_branch.display_name
  }
}

output "access_package" {
  description = "エンタイトルメント管理アクセスパッケージの情報"
  value = {
    catalog_id        = azuread_access_package_catalog.project_alpha.id
    access_package_id = azuread_access_package.project_alpha_member.id
    my_access_portal  = "https://myaccess.microsoft.com"
  }
}
