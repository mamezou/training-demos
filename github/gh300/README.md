# GH-300のハンズオン

GH-300(GitHub Copilot)の学習用に、自分のアカウントで試せるハンズオンをまとめました。

## 自分のアカウントで試せるハンズオン

| 対象コース | ハンズオン | 内容 | 所要時間の目安 |
|---|---|---|---|
| GH-300(関連: GH-200) | [oidc-aws-deploy](oidc-aws-deploy/) | 長期アクセスキーを使わず、GitHub ActionsのOIDCでAWSに認証し、静的サイトをS3へデプロイします。許可していないブランチからの認証が拒否されることも確かめます。最後に、IAMの信頼ポリシーをCopilotにレビューさせ、その回答を実機の結果と公式ドキュメントで検証します。 | 40〜60分 |

## 試験範囲との関係

GH-300はGitHub Copilotの試験です。GitHub ActionsとOIDCそのものは、GH-200(GitHub Actions)の範囲にあたります。このハンズオンでは、OIDCのデプロイ環境を題材にして、GH-300の「AIの出力を検証する」考え方を練習します。

参考: [GH-300の学習ガイド(英語)](https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/gh-300)
