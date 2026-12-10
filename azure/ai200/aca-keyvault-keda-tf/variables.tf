variable "prefix" {
  description = "リソース名の先頭に付けるプレフィックス"
  type        = string
  default     = "lab-ai200"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.prefix))
    error_message = "prefix は 3〜20 文字の半角英小文字・数字・ハイフンで指定してください。"
  }
}

variable "location" {
  description = "リソースを作るリージョン"
  type        = string
  default     = "japaneast"
}

variable "concurrent_requests" {
  description = "http_scale_rule がレプリカを増やし始める同時 HTTP リクエスト数のしきい値"
  type        = number
  default     = 10
}
