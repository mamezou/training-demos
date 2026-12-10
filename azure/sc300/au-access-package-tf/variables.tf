variable "prefix" {
  description = "リソース名の先頭に付けるプレフィックス"
  type        = string
  default     = "lab-sc300"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.prefix))
    error_message = "prefix は 3〜20 文字の半角英小文字・数字・ハイフンで指定してください。"
  }
}

variable "access_package_duration_days" {
  description = "アクセスパッケージ割り当ての有効日数"
  type        = number
  default     = 30
}
