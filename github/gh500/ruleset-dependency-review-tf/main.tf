locals {
  # ワークフローのジョブ名(= ステータスチェックの context 名)とRulesetの必須チェックを一致させる
  dependency_review_context = "dependency-review"
}

resource "github_repository" "sandbox" {
  name        = var.repo_name
  description = "GH-500/GH-200 hands-on: Ruleset + Dependency Review + Push Protection (Terraform)"
  visibility  = "public"
  auto_init   = true

  # パブリックリポジトリでは advanced_security は常に有効のため指定できない。
  # シークレットスキャンとプッシュプロテクションはパブリックリポジトリでは無料で有効化できる。
  security_and_analysis {
    secret_scanning {
      status = "enabled"
    }
    secret_scanning_push_protection {
      status = "enabled"
    }
  }
}

# Dependabot alerts(脆弱性アラート)を有効化
resource "github_repository_vulnerability_alerts" "sandbox" {
  repository = github_repository.sandbox.name
}

resource "github_repository_file" "security_policy" {
  repository          = github_repository.sandbox.name
  branch              = "main"
  file                = "SECURITY.md"
  content             = file("${path.module}/templates/SECURITY.md")
  commit_message      = "Add vulnerability reporting policy (SECURITY.md)"
  overwrite_on_create = true
}

resource "github_repository_file" "dependabot" {
  repository          = github_repository.sandbox.name
  branch              = "main"
  file                = ".github/dependabot.yml"
  content             = file("${path.module}/templates/dependabot.yml")
  commit_message      = "Add Dependabot configuration"
  overwrite_on_create = true
}

resource "github_repository_file" "dependency_review_workflow" {
  repository = github_repository.sandbox.name
  branch     = "main"
  file       = ".github/workflows/dependency-review.yml"
  content = templatefile("${path.module}/templates/dependency-review.yml.tftpl", {
    job_name = local.dependency_review_context
  })
  commit_message      = "Add Dependency Review workflow"
  overwrite_on_create = true
}

resource "github_repository_environment" "production" {
  repository  = github_repository.sandbox.name
  environment = "production"

  # 必須レビュアー(省略可)。environment_reviewer_ids にユーザーIDを入れると承認ゲートになる
  dynamic "reviewers" {
    for_each = length(var.environment_reviewer_ids) > 0 ? [1] : []
    content {
      users = var.environment_reviewer_ids
    }
  }

  # 保護ブランチからのみデプロイを許可する
  deployment_branch_policy {
    protected_branches     = true
    custom_branch_policies = false
  }
}

resource "github_repository_ruleset" "default_branch" {
  repository  = github_repository.sandbox.name
  name        = "default-branch-protection"
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  rules {
    # ブランチの削除とフォースプッシュを禁止
    deletion         = true
    non_fast_forward = true

    # プルリクエスト経由の変更を必須にする
    pull_request {
      required_approving_review_count = var.required_approving_review_count
    }

    # dependency-review ジョブの成功をマージの必須条件にする
    required_status_checks {
      required_check {
        context = local.dependency_review_context
      }
      strict_required_status_checks_policy = false
      do_not_enforce_on_create             = true
    }
  }

  depends_on = [
    github_repository_file.security_policy,
    github_repository_file.dependabot,
    github_repository_file.dependency_review_workflow,
  ]
}
