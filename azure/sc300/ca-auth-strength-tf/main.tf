data "azuread_client_config" "current" {}

resource "azuread_group" "break_glass_exclusion" {
  display_name     = "${var.prefix}-break-glass-exclusion"
  description      = "Emergency access accounts excluded from Conditional Access policies"
  security_enabled = true
  owners           = [data.azuread_client_config.current.object_id]
}

resource "azuread_named_location" "corp_hq_ip" {
  display_name = "${var.prefix}-corp-hq-trusted-ip"

  ip {
    ip_ranges = var.trusted_public_cidrs
    trusted   = true
  }
}

resource "azuread_authentication_strength_policy" "phishing_resistant_custom" {
  display_name = "${var.prefix}-phishing-resistant-mfa"
  description  = "Allows only FIDO2/Passkey, Windows Hello for Business, and X.509 Multi-Factor"

  allowed_combinations = [
    "fido2",
    "windowsHelloForBusiness",
    "x509CertificateMultiFactor",
  ]
}

resource "azuread_conditional_access_policy" "privileged_roles_phishing_resistant" {
  display_name = "${var.prefix}-CA01-Admins-PhishingResistant-4h"
  state        = var.policy_state

  conditions {
    client_app_types = ["all"]

    applications {
      included_applications = ["All"]
    }

    users {
      included_roles = [
        "62e90394-69f5-4237-9190-012177145e10", # Global Administrator
        "194ae4cb-b126-40b2-bd5b-6091b380977d", # Security Administrator
        "729827e3-9c14-49f7-bb1b-9608f156bbb8", # Helpdesk Administrator
      ]
      excluded_groups = [azuread_group.break_glass_exclusion.object_id]
      excluded_users  = [data.azuread_client_config.current.object_id]
    }

    locations {
      included_locations = ["All"]
      excluded_locations = var.exclude_trusted_location ? [azuread_named_location.corp_hq_ip.id] : []
    }
  }

  grant_controls {
    operator                          = "OR"
    authentication_strength_policy_id = azuread_authentication_strength_policy.phishing_resistant_custom.id
  }

  session_controls {
    sign_in_frequency        = var.admin_sign_in_frequency_hours
    sign_in_frequency_period = "hours"
  }
}

resource "azuread_conditional_access_policy" "block_legacy_auth" {
  display_name = "${var.prefix}-CA02-AllUsers-BlockLegacyAuth"
  state        = var.policy_state

  conditions {
    client_app_types = [
      "exchangeActiveSync",
      "other",
    ]

    applications {
      included_applications = ["All"]
    }

    users {
      included_users  = ["All"]
      excluded_groups = [azuread_group.break_glass_exclusion.object_id]
      excluded_users  = [data.azuread_client_config.current.object_id]
    }
  }

  grant_controls {
    operator          = "OR"
    built_in_controls = ["block"]
  }
}
