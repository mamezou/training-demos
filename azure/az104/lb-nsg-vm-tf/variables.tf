variable "prefix" {
  description = "リソース名の先頭に付けるプレフィックス"
  type        = string
  default     = "lab-az104"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,18}[a-z0-9]$", var.prefix))
    error_message = "prefix は 3〜20 文字の半角英小文字・数字・ハイフンで、先頭と末尾を英小文字または数字にしてください。"
  }
}

variable "location" {
  description = "リソースを作るリージョン"
  type        = string
  default     = "japaneast"
}

variable "vm_size" {
  description = "Web サーバー VM のサイズ。japaneast で作成を確かめた最小の Standard_B1ls(1 vCPU・メモリ 0.5 GiB)を既定にする"
  type        = string
  default     = "Standard_B1ls"
}

variable "admin_username" {
  description = "VM の管理者ユーザー名(SSH 公開鍵認証のみ。パスワード認証は無効)"
  type        = string
  default     = "azureuser"
}
