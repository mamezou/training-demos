variable "repo_name" {
  description = "検証用に新規作成するパブリックリポジトリ名"
  type        = string
  default     = "lab-gh500-dependency-review"
}

variable "required_approving_review_count" {
  description = "デフォルトブランチのRulesetで要求する承認レビュー数。1人で試すハンズオンでは0(自分のPRを自分で承認できないため)。複数人の演習では1以上にする"
  type        = number
  default     = 0

  validation {
    condition     = var.required_approving_review_count >= 0 && var.required_approving_review_count <= 6
    error_message = "required_approving_review_count は 0〜6 で指定してください。"
  }
}

variable "environment_reviewer_ids" {
  description = "production環境の必須レビュアーにするユーザーのID(数値)の一覧。空の場合はレビュアーを設定しない。自分のIDは gh api user --jq .id で調べられる"
  type        = list(number)
  default     = []
}
