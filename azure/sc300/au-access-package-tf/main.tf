data "azuread_client_config" "current" {}

data "azuread_domains" "initial" {
  only_initial = true
}

locals {
  domain_name = data.azuread_domains.initial.domains[0].domain_name
}

resource "random_password" "lab_users" {
  length           = 20
  special          = true
  min_upper        = 2
  min_lower        = 2
  min_numeric      = 2
  min_special      = 2
  override_special = "!@#$%&*?"
}

resource "azuread_user" "soc_analyst" {
  user_principal_name   = "${var.prefix}-soc-analyst@${local.domain_name}"
  display_name          = "${var.prefix} SOC Analyst (Tokyo)"
  mail_nickname         = "${var.prefix}-soc-analyst"
  password              = random_password.lab_users.result
  force_password_change = true
  account_enabled       = true
  department            = "Security-SOC"
  usage_location        = "JP"
}

resource "azuread_user" "branch_helpdesk" {
  user_principal_name   = "${var.prefix}-tokyo-helpdesk@${local.domain_name}"
  display_name          = "${var.prefix} Tokyo Helpdesk Admin"
  mail_nickname         = "${var.prefix}-tokyo-helpdesk"
  password              = random_password.lab_users.result
  force_password_change = true
  account_enabled       = true
  department            = "IT-Helpdesk"
  usage_location        = "JP"
}

resource "azuread_user" "osaka_employee" {
  user_principal_name   = "${var.prefix}-osaka-user@${local.domain_name}"
  display_name          = "${var.prefix} Osaka Employee (Outside AU)"
  mail_nickname         = "${var.prefix}-osaka-user"
  password              = random_password.lab_users.result
  force_password_change = true
  account_enabled       = true
  department            = "Sales-Osaka"
  usage_location        = "JP"
}

resource "azuread_group" "soc_dynamic" {
  display_name     = "${var.prefix}-dynamic-soc-members"
  description      = "Dynamic group matching enabled users in Security-SOC department"
  security_enabled = true
  types            = ["DynamicMembership"]

  dynamic_membership {
    enabled = true
    rule    = "(user.department -eq \"Security-SOC\") -and (user.accountEnabled -eq true)"
  }
}

resource "azuread_administrative_unit" "tokyo_branch" {
  display_name              = "${var.prefix}-AU-Tokyo-Branch"
  description               = "Scoped management boundary for Tokyo branch users"
  hidden_membership_enabled = false
}

resource "azuread_administrative_unit_member" "soc_in_tokyo_au" {
  administrative_unit_object_id = azuread_administrative_unit.tokyo_branch.object_id
  member_object_id              = azuread_user.soc_analyst.object_id
}

resource "azuread_directory_role" "helpdesk_admin" {
  display_name = "Helpdesk Administrator"
}

resource "azuread_administrative_unit_role_member" "scoped_tokyo_helpdesk" {
  administrative_unit_object_id = azuread_administrative_unit.tokyo_branch.object_id
  role_object_id                = azuread_directory_role.helpdesk_admin.object_id
  member_object_id              = azuread_user.branch_helpdesk.object_id
}

resource "azuread_group" "project_alpha_resource" {
  display_name     = "${var.prefix}-project-alpha-resource-grp"
  description      = "Target security group granted via Entitlement Management Access Package"
  security_enabled = true
  owners           = [data.azuread_client_config.current.object_id]
}

resource "azuread_access_package_catalog" "project_alpha" {
  display_name       = "${var.prefix}-Project-Alpha-Catalog"
  description        = "Catalog for Project Alpha resources"
  published          = true
  externally_visible = false
}

resource "azuread_access_package_resource_catalog_association" "group_in_catalog" {
  catalog_id             = azuread_access_package_catalog.project_alpha.id
  resource_origin_id     = azuread_group.project_alpha_resource.object_id
  resource_origin_system = "AadGroup"
}

resource "azuread_access_package" "project_alpha_member" {
  catalog_id   = azuread_access_package_catalog.project_alpha.id
  display_name = "${var.prefix}-Project-Alpha-Workspace"
  description  = "Grants time-bound membership (30 days) to Project Alpha security group with approval"
  hidden       = false
}

resource "azuread_access_package_resource_package_association" "group_in_package" {
  access_package_id               = azuread_access_package.project_alpha_member.id
  catalog_resource_association_id = azuread_access_package_resource_catalog_association.group_in_catalog.id
  access_type                     = "Member"
}

resource "azuread_access_package_assignment_policy" "internal_30d_approval" {
  access_package_id = azuread_access_package.project_alpha_member.id
  display_name      = "${var.prefix}-Internal-Members-30d-Approval"
  description       = "All internal member users can request; requires 1-stage approval and expires after 30 days"
  duration_in_days  = var.access_package_duration_days

  requestor_settings {
    requests_accepted = true
    scope_type        = "AllExistingDirectoryMemberUsers"
  }

  approval_settings {
    approval_required                = true
    approval_required_for_extension  = true
    requestor_justification_required = true

    approval_stage {
      approval_timeout_in_days        = 7
      approver_justification_required = true
      alternative_approval_enabled    = false

      primary_approver {
        object_id    = data.azuread_client_config.current.object_id
        subject_type = "singleUser"
        backup       = false
      }
    }
  }
}
