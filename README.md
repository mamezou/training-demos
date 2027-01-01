# 研修のデモの構成図、ハンズオン、配布資料

研修の授業で使ったデモの構成図、自分で試せるハンズオン、配布資料を、受講者が後から見返せるようにまとめました。

## コース一覧

### AWS

- [Architecting on AWSのデモの構成図とハンズオン](aws/architecting-on-aws/)
- [Advanced Architecting on AWSのデモの構成図とハンズオン](aws/advanced-architecting-on-aws/)
- [Developing Generative AI Applications on AWSのデモの構成図とハンズオン](aws/developing-genai/)
- [Advanced Generative AI Development on AWSのデモの構成図とハンズオン](aws/advanced-developing-genai/)
- [AWS初級コース(Cloud Practitioner Essentials・Technical Essentials)のデモの構成図と配布資料](aws/aws-fundamentals/)
- [GuardDutyの有効化と検出結果の読み方を学ぶハンズオン(サービス別教材)](aws/guardduty-lab/)
- [IAM Access Analyzerで外部共有と権限過剰を検出するハンズオン(サービス別教材)](aws/iam-access-analyzer-lab/)
- [CloudTrailの監査ログをS3へ暗号化して保存するハンズオン(サービス別教材)](aws/cloudtrail-s3-logging-lab/)
- [Secrets ManagerでRDSのパスワードを自動ローテーションするハンズオン(サービス別教材)](aws/secrets-manager-rotation/)
- [AWS Configで危険な設定を検出し自動修復するハンズオン(サービス別教材)](aws/config-remediation-lab/)
- [Bedrock Guardrailsで生成AIの入出力を保護するハンズオン(サービス別教材)](aws/bedrock-guardrails-lab/)

### Azure

- [AZ-104のデモの構成図とハンズオン](azure/az104/)
- [AZ-900 Azure Fundamentalsの配布資料とハンズオン](azure/az900/)
- [MS-4018の配布資料](azure/ms4018/)
- [SC-300のデモの構成図とハンズオン](azure/sc300/)
- [AI-200のデモの構成図とハンズオン](azure/ai200/)

### GitHub

- [GH-900 GitHub Foundationsの配布資料](github/gh900/)
- [GH-300のハンズオン](github/gh300/)
- [GH-500・GH-200のデモの構成図とハンズオン](github/gh500/)

### セキュリティ

- [セキュリティ研修のデモ](security/)

ほかのコースは、今後足します。

## ハンズオン一覧(横断カタログ)

このリポジトリにあるハンズオン、デモ、配布資料をまとめた表です。始める前に、各手順の前提と削除の手順を確認してください。料金は条件や時期で変わります。

課金の目安は次のとおりです。

- **要削除**: 起動や保存を続けると料金がかかります。使い終わったら必ず削除してください。
- **低額**: 主に使った量に応じて料金がかかります。使い終わったら削除してください。
- **無料**: 記載の前提を満たせば、リソースの料金はかかりません。

構成図の欄の「あり」は、draw.ioで開く`.drawio`ファイルがあることを表します。「あり(SVG)」の教材には、ブラウザでそのまま見られるSVGもあります。

| クラウド / 分野 | コース | ハンズオン | 種別 | 構成図 | 課金・削除の注意 |
| --- | --- | --- | --- | --- | --- |
| AWS | [Architecting on AWS](aws/architecting-on-aws/) | [scalable-website-cfn](aws/architecting-on-aws/scalable-website-cfn/) | ハンズオン(CloudFormation) | あり | **要削除**(EC2、RDS など) |
| AWS | [Architecting on AWS](aws/architecting-on-aws/) | [multi-template-stack](aws/architecting-on-aws/scalable-website-cfn/multi-template-stack/) | ハンズオン(CloudFormation) | なし | **要削除**(NAT ゲートウェイ、ALB、EC2、RDS、EFS) |
| AWS | [Architecting on AWS](aws/architecting-on-aws/) | [fargate-wordpress-cdk](aws/architecting-on-aws/fargate-wordpress-cdk/) | ハンズオン(CDK) | あり | **要削除**(NAT ゲートウェイ、ALB、RDS、Fargate など) |
| AWS | [Architecting on AWS](aws/architecting-on-aws/) | [redis-demo](aws/architecting-on-aws/redis-demo/) | ハンズオン(CDK、Docker Compose) | あり | **要削除**(AWS 版は東京で 1 時間約 0.08 USD の概算) |
| AWS | [Advanced Architecting on AWS](aws/advanced-architecting-on-aws/) | [tgw-demo-share](aws/advanced-architecting-on-aws/tgw-demo-share/) | ハンズオン(CDK) | テキスト図 | **要削除**(Transit Gateway、EC2) |
| AWS | [Advanced Architecting on AWS](aws/advanced-architecting-on-aws/) | [ecs-cicd-cdk](aws/advanced-architecting-on-aws/ecs-cicd-cdk/) | ハンズオン(CDK) | あり | **要削除**(ALB、Fargate)。削除後に残るリソースも確認 |
| AWS | [Developing Generative AI Applications on AWS](aws/developing-genai/) | [bedrock-kb-rag-cdk](aws/developing-genai/bedrock-kb-rag-cdk/) | ハンズオン(CDK) | あり | **低額**(保存、検索、モデル呼び出し) |
| AWS | [Developing Generative AI Applications on AWS](aws/developing-genai/) | [bedrock-agents-inventory-cfn](aws/developing-genai/bedrock-agents-inventory-cfn/) | ハンズオン(CloudFormation) | あり(README に簡略図。詳しい図は `.drawio` のみで、[diagrams.net](https://app.diagrams.net/) などで開く) | **低額**(モデル推論、Lambda、DynamoDB など)。Bedrock Agents の利用実績がないアカウントではローカル実行のみ |
| AWS | [Advanced Generative AI Development on AWS](aws/advanced-developing-genai/) | [bedrock-guardrails-cdk](aws/advanced-developing-genai/bedrock-guardrails-cdk/) | ハンズオン(CDK) | あり | **低額**(ガードレールの評価、モデル推論) |
| AWS | [AWS初級コース](aws/aws-fundamentals/) | [Technical Essentials の追加課題](aws/aws-fundamentals/technical-essentials-handout/) | 配布資料(演習) | なし | 研修のラボの追加課題(ラボ本体の手順は研修ポータル) |
| AWS / セキュリティ | サービス別教材 | [guardduty-lab](aws/guardduty-lab/) | ハンズオン(CloudFormation) | あり(SVG) | **低額**(GuardDutyの分析量。無料試用中は教材操作が0円の見込み)。使用後はスタック削除と検出器の残存確認 |
| AWS / セキュリティ | サービス別教材 | [iam-access-analyzer-lab](aws/iam-access-analyzer-lab/) | ハンズオン(CloudFormation) | あり | **低額**(S3 の保存とリクエスト)。任意の手順の未使用アクセスアナライザーは、アカウント内のロールとユーザーの数に応じて、作成時と毎月 1 日に課金されるため**要削除** |
| AWS / セキュリティ | サービス別教材 | [cloudtrail-s3-logging-lab](aws/cloudtrail-s3-logging-lab/) | ハンズオン(CloudFormation) | あり(SVG) | **低額**(KMS キー、S3 の保存とリクエスト。ほかに証跡があると管理イベントの追加コピーも課金)。使用後はバケットの全バージョンとスタックを削除し、KMS キーの削除待機を確認 |
| AWS / セキュリティ | サービス別教材 | [secrets-manager-rotation](aws/secrets-manager-rotation/) | ハンズオン(CloudFormation) | あり | **要削除**(RDS、インターフェイスエンドポイントなど。東京で 1 時間約 0.045 USD の概算)。使用後はスタックと Lambda レイヤーを削除し、KMS キーの削除待機を確認 |
| AWS / セキュリティ | サービス別教材 | [config-remediation-lab](aws/config-remediation-lab/) | ハンズオン(CloudFormation) | あり | **要削除**(AWS Config の記録と評価、SSM Automation。ラボ分は 0.1 USD 程度の概算)。レコーダーを新しく作ると、同じリージョンの既存のセキュリティグループと S3 バケットの記録も課金 |
| AWS / セキュリティ | サービス別教材 | [bedrock-guardrails-lab](aws/bedrock-guardrails-lab/) | ハンズオン(CloudFormation) | あり(`.drawio`。README に簡略図もあり) | **低額**(ガードレールの評価、モデル推論、Lambda など。30 回の質問で 0.05 USD 程度の概算)。使用後はスタックとコード用の S3 バケットを削除 |
| Azure | [AZ-104](azure/az104/) | [blob-data-protection-bicep](azure/az104/blob-data-protection-bicep/) | ハンズオン(Bicep) | あり | **低額**(Blob Storage の保存と操作。合計 0.01 USD 未満の概算)。使用後はリソースグループを削除 |
| Azure | [AZ-104](azure/az104/) | [lb-nsg-vm-tf](azure/az104/lb-nsg-vm-tf/) | ハンズオン(Terraform) | あり | **要削除**(VM 2 台、Standard Load Balancer) |
| Azure | [AZ-104](azure/az104/) | [monitor-alerts-lab](azure/az104/monitor-alerts-lab/) | ハンズオン(Bicep) | あり | **要削除**(VM、パブリック IP、Log Analytics。基盤は 1 時間約 0.06 USD の概算で、監視データとアラートは別) |
| Azure | [AZ-104](azure/az104/) | [monitor-backup-bicep](azure/az104/monitor-backup-bicep/) | ハンズオン(Bicep) | あり | **要削除**(VM、ディスク、Azure Backup)。バックアップデータは削除後も既定で 14 日間残る |
| Azure | [AZ-104](azure/az104/) | [private-endpoint-storage-bicep](azure/az104/private-endpoint-storage-bicep/) | ハンズオン(Bicep) | あり | **要削除**(Private Endpoint、VM、パブリック IP。1 時間約 0.030 USD の概算) |
| Azure | [AZ-104](azure/az104/) | [vnet-peering-nsg-bicep](azure/az104/vnet-peering-nsg-bicep/) | ハンズオン(Bicep) | あり | **要削除**(VM 2 台、ディスク、パブリック IP。1 時間約 0.034 USD の概算) |
| Azure | [AZ-900](azure/az900/) | [AZ-900 のラボ](azure/az900/handout/) | 配布資料(演習) | なし | 研修環境向け。自分で作成した VM などは削除 |
| Azure | [AZ-900](azure/az900/) | [policy-governance-bicep](azure/az900/policy-governance-bicep/) | ハンズオン(Bicep) | あり | **低額**(空の Storage 2 個。操作量のみごく少額)。ロック解除後にリソースグループとポリシー定義を削除 |
| Azure / Microsoft 365 | [MS-4018](azure/ms4018/) | [MS-4018 のラボ](azure/ms4018/handout/) | 配布資料(演習) | なし | 全手順の実施には Microsoft 365 Copilot ライセンスが必要 |
| Azure / Microsoft Entra | [SC-300](azure/sc300/) | [au-access-package-tf](azure/sc300/au-access-package-tf/) | ハンズオン(Terraform) | あり | **無料**(Entra ID P2 または試用版が必要)。使用後は削除 |
| Azure / Microsoft Entra | [SC-300](azure/sc300/) | [ca-auth-strength-tf](azure/sc300/ca-auth-strength-tf/) | ハンズオン(Terraform) | あり | **無料**(Entra ID P1・P2 または試用版が必要)。使用後は削除 |
| Azure / Microsoft Entra | [SC-300](azure/sc300/) | [oidc-federation-tf](azure/sc300/oidc-federation-tf/) | ハンズオン(Terraform) | あり | **無料**。使用後は削除 |
| Azure | [AI-200](azure/ai200/) | [aca-keyvault-keda-tf](azure/ai200/aca-keyvault-keda-tf/) | ハンズオン(Terraform) | あり | **低額**(Container Apps、Log Analytics、Key Vault) |
| GitHub | [GH-900](github/gh900/) | [GH-900 の演習](github/gh900/handout/) | 配布資料(演習) | なし | Codespaces は停止し、研修後に使わないものは削除 |
| GitHub / AWS | [GH-300](github/gh300/) | [oidc-aws-deploy](github/gh300/oidc-aws-deploy/) | ハンズオン(Terraform、GitHub Actions) | あり | **低額**(S3 の保存とリクエスト)。サイトが公開されるため、使用後は AWS のリソースとリポジトリを削除 |
| GitHub | [GH-500・GH-200](github/gh500/) | [ruleset-dependency-review-tf](github/gh500/ruleset-dependency-review-tf/) | ハンズオン(Terraform) | あり | **無料**(パブリックリポジトリ)。使用後はリポジトリとトークンを削除 |
| セキュリティ | [セキュリティ研修](security/) | [web-sec-demo](security/web-sec-demo/) | デモ(Docker) | なし | **無料**(自分の PC で実行)。インターネットに公開しない |

## ライセンス

内容の種類ごとに、次のライセンスで提供します。著作権者は Yuki Tanaka です。

| 対象 | ライセンス | ファイル |
| --- | --- | --- |
| コード類(IaC テンプレート、CDK、スクリプト、アプリケーションコード) | Apache License 2.0 | [LICENSE-APACHE](LICENSE-APACHE) |
| ドキュメント・資料・構成図(Markdown、`.drawio`、PNG などの画像、テキスト教材) | CC BY-NC-SA 4.0 | [LICENSE-CC-BY-NC-SA](LICENSE-CC-BY-NC-SA) |

- サブディレクトリに個別の `LICENSE` ファイル(例: [azure/ms4018/handout/LICENSE](azure/ms4018/handout/LICENSE)、[github/gh900/handout/LICENSE](github/gh900/handout/LICENSE))や出典・ライセンス表記がある場合は、その対象についてはそちらを優先します。
- Microsoft Learn や GitHub Skills の演習をもとにした資料は、元のライセンスと出典表記に従います。
- 全体の概要は [LICENSE](LICENSE) にあります。
- CC BY-NC-SA 4.0 の資料は、出典の表示(Yuki Tanaka)が必要で、営利目的では使えません。改変物を共有・配布する場合は、同じライセンス(後継版や互換ライセンスを含む)で公開してください。

## 免責事項(利用上の注意)

このリポジトリは研修・学習・検証用の教材です。本番環境での利用は想定していません。内容は無保証(AS IS)で提供し、利用によって生じた損害や、作成したクラウドリソースの課金について責任を負いません。ハンズオンで作ったリソースは、各手順の削除の手順で片付けてください。
