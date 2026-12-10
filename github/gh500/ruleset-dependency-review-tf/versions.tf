terraform {
  required_version = ">= 1.6.0"

  required_providers {
    github = {
      source  = "integrations/github"
      version = "~> 6.0"
    }
  }
}

# GITHUB_TOKEN 環境変数(Fine-grained PAT)で認証する。
# owner を指定しない場合、認証したユーザー個人のアカウントが対象になる。
provider "github" {}
