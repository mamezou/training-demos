terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

# 認証情報はここに書かない。AWS CLI のプロファイルや環境変数の設定が使われる。
provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project = "lab-gh300-oidc-deploy"
    }
  }
}
