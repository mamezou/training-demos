variable "prefix" {
  description = "リソース名の先頭に付けるプレフィックス"
  type        = string
  default     = "lab-sc300"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.prefix))
    error_message = "prefix は 3〜20 文字の半角英小文字・数字・ハイフンで指定してください。"
  }
}

variable "policy_state" {
  description = "条件付きアクセスポリシーの状態。締め出しを防ぐため既定はレポート専用(enabledForReportingButNotEnforced)"
  type        = string
  default     = "enabledForReportingButNotEnforced"

  validation {
    condition     = contains(["enabledForReportingButNotEnforced", "disabled", "enabled"], var.policy_state)
    error_message = "policy_state は enabledForReportingButNotEnforced / disabled / enabled のいずれかを指定してください。"
  }
}

variable "trusted_public_cidrs" {
  description = "信頼済み名前付き場所に登録するパブリックCIDR(Entra仕様上プライベートIPは登録不可のため、既定はRFC 5737のドキュメント用パブリック範囲)"
  type        = list(string)
  default     = ["203.0.113.0/24"]
}

variable "exclude_trusted_location" {
  description = "特権ロール向けポリシーから信頼済み名前付き場所を除外するかどうか"
  type        = bool
  default     = false
}

variable "admin_sign_in_frequency_hours" {
  description = "特権ロールに適用するサインイン頻度(時間)"
  type        = number
  default     = 4
}
