variable "prefix" {
  description = "リソース名の先頭に付けるプレフィックス"
  type        = string
  default     = "lab-sc300"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.prefix))
    error_message = "prefix は 3〜20 文字の半角英小文字・数字・ハイフンで指定してください。"
  }
}

variable "github_org" {
  description = "OIDC で信頼する GitHub オーナー名(Organization 名またはユーザー名)"
  type        = string
  default     = "example-org"
}

variable "github_repo" {
  description = "OIDC で信頼する GitHub リポジトリ名"
  type        = string
  default     = "sample-deploy-app"
}

variable "github_branch" {
  description = "ブランチ基準のフェデレーション資格情報で許可するブランチ名"
  type        = string
  default     = "main"
}

variable "github_environment" {
  description = "GitHub Environment 基準のフェデレーション資格情報で許可する環境名"
  type        = string
  default     = "production"
}
