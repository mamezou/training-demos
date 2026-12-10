output "repository_name" {
  description = "作成した検証用リポジトリ名"
  value       = github_repository.sandbox.name
}

output "repository_url" {
  description = "作成した検証用リポジトリの URL"
  value       = github_repository.sandbox.html_url
}

output "ruleset_name" {
  description = "デフォルトブランチに適用したRuleset名"
  value       = github_repository_ruleset.default_branch.name
}

output "required_status_check_context" {
  description = "Rulesetが必須にしているステータスチェックの context 名(= ワークフローのジョブ名)"
  value       = local.dependency_review_context
}

output "environment_name" {
  description = "作成したデプロイ環境名"
  value       = github_repository_environment.production.environment
}
