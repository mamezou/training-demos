variable "aws_region" {
  description = "S3バケットを作るリージョン"
  type        = string
  default     = "ap-northeast-1"
}

variable "github_owner" {
  description = "デプロイ元リポジトリの所有者名(ユーザー名または組織名)。大文字と小文字を区別する"
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9][A-Za-z0-9-]*$", var.github_owner))
    error_message = "github_owner には所有者名だけを、英数字とハイフンで指定してください(URL、ワイルドカード、アンダースコアは不可)。"
  }
}

variable "github_repo" {
  description = "デプロイ元のリポジトリ名(所有者名は含めない)。大文字と小文字を区別する"
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9._-]+$", var.github_repo))
    error_message = "github_repo にはリポジトリ名だけを指定してください(所有者名やワイルドカードは不可)。"
  }
}

variable "github_owner_id" {
  description = "所有者の数値ID。gh api repos/<所有者>/<リポジトリ> --jq .owner.id で調べられる"
  type        = string

  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "github_owner_id は数字だけで指定してください。"
  }
}

variable "github_repo_id" {
  description = "リポジトリの数値ID。gh api repos/<所有者>/<リポジトリ> --jq .id で調べられる"
  type        = string

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repo_id))
    error_message = "github_repo_id は数字だけで指定してください。"
  }
}

variable "deploy_branch" {
  description = "デプロイを許可するブランチ名"
  type        = string
  default     = "main"

  validation {
    condition     = can(regex("^[A-Za-z0-9._/-]+$", var.deploy_branch))
    error_message = "deploy_branch にはブランチ名を1つだけ指定してください(ワイルドカードは不可)。"
  }
}

variable "use_immutable_subject" {
  description = "subクレームが数値ID入りの新形式ならtrue。2026-07-15より前に作り、新形式に切り替えていないリポジトリではfalseにする"
  type        = bool
  default     = true
}

variable "create_oidc_provider" {
  description = "GitHubのOIDCプロバイダーを新しく作るならtrue。AWSアカウントにすでにある場合はfalseにして既存のものを参照する"
  type        = bool
  default     = true
}
