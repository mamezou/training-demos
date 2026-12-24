output "role_arn" {
  description = "GitHub Actionsが引き受けるIAMロールのARN"
  value       = aws_iam_role.deploy.arn
}

output "role_name" {
  description = "IAMロールの名前(削除の確認で使う)"
  value       = aws_iam_role.deploy.name
}

output "bucket_name" {
  description = "デプロイ先のS3バケット名"
  value       = aws_s3_bucket.site.id
}

output "aws_region" {
  description = "S3バケットのリージョン"
  value       = var.aws_region
}

output "website_url" {
  description = "公開したサイトのURL"
  value       = "http://${aws_s3_bucket_website_configuration.site.website_endpoint}"
}

output "expected_subject" {
  description = "信頼ポリシーで許可したsubクレーム。ワークフローのログに出るsubと一致する必要がある"
  value       = local.subject
}
