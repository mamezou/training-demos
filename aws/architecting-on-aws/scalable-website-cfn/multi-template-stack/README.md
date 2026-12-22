# **Scalable WordPress Deployment with AWS CloudFormation**

AWS CloudFormationを使用してスケーラブルなWordPress環境をデプロイするためのテンプレートとスクリプトを提供します。以下の手順に従って、必要なリソースを作成し、WordPressをデプロイしてください。

---

## **セットアップ手順**

### **1. パラメータの定義**
まず、`setup-parameters.yml`テンプレートを使用して、データベースユーザー名やパスワードなどの必要なパラメータをAWS Systems Manager Parameter Storeに登録します。

#### **実行手順**
1. `setup-parameters.yml` をCloudFormationにアップロードしてスタックを作成します。
2. スタック作成後、Parameter Storeに以下のキーが登録されます：
   - `WORDPRESS_DB_NAME`: データベース名
   - `WORDPRESS_DB_USER`: データベースユーザー名
   - `WORDPRESS_DB_PASS`: データベースパスワード

#### **CLIコマンド例**
```bash
aws cloudformation deploy \
  --template-file setup-parameters.yml \
  --stack-name setup-parameters-stack \
  --capabilities CAPABILITY_NAMED_IAM \
  --region ap-northeast-1
```

---

### **2. テンプレートファイルのS3アップロードとParameter Storeへの登録**
次に、`upload_and_register.sh`スクリプトを使用して、CloudFormationテンプレートファイルを指定したS3バケットにアップロードし、そのURLをParameter Storeに登録します。

#### **事前準備**
- スクリプト内のS3バケット名（例：`cfn-wordpress-multitemplate`）を適切なバケット名に書き換えてください。
- 名前付きプロファイルを使う場合は、実行前に `export AWS_PROFILE=<プロファイル名>` を設定してください（未設定なら既定の資格情報を使います）。

#### **実行手順**
1. `upload_and_register.sh` を実行します。
2. スクリプトは以下の処理を自動で行います：
   - `templates/`ディレクトリ内のテンプレートファイルを指定したS3バケットにアップロード。
   - 各テンプレートのS3 URLをParameter Storeに登録。

#### **CLIコマンド例**
```bash
./upload_and_register.sh
```

バケット作成、S3アップロード、Parameter Store登録のいずれかに失敗すると、終了コード1で直ちに停止します。アップロードに失敗したテンプレートのParameter Store登録と、後続テンプレートの処理は実行しません。全件成功メッセージと終了コード0は、すべての処理が成功した場合のみ返します。停止前に成功したアップロードや登録は元に戻しません。

#### **単体テスト（AWS接続不要）**
このディレクトリで以下を実行してください。

```bash
bash test_upload_and_register.sh
```

一時ディレクトリとPATH上の偽の`aws`コマンドを使用し、全件成功、バケット作成成功・失敗、アップロード失敗、Parameter Store登録失敗を検証します。`AWS_PROFILE`の指定有無とリージョン引数も確認します。実AWSへの接続や認証情報は不要です。一時ファイルはテスト終了時に削除します。

#### **出力例**
```
Uploading computing.yml to S3...
Registering computing-url in Parameter Store...
Uploaded and registered: computing.yml -> computing-url

Uploading database.yml to S3...
Registering database-url in Parameter Store...
Uploaded and registered: database.yml -> database-url

All templates have been uploaded and registered in Parameter Store.
```

---

### **3. メインテンプレートの実行**
最後に、`main.yml`テンプレートをCloudFormationにアップロードしてスタックを作成します。このテンプレートは、すべてのリソース（VPC, EC2, RDS, ALBなど）を統合してデプロイします。

#### **実行手順**
1. `main.yml` をCloudFormationにアップロードしてスタックを作成します。
2. スタック作成後、以下のリソースが生成されます：
   - VPC（サブネット、ルートテーブルなど）
   - Auto Scaling Group（EC2インスタンス）
   - RDS（MySQLデータベース）
   - Application Load Balancer（ALB）

#### **CLIコマンド例**
```bash
aws cloudformation deploy \
  --template-file main.yml \
  --stack-name wordpress-main-stack \
  --capabilities CAPABILITY_NAMED_IAM \
  --region ap-northeast-1
```

---

## **確認手順**

### **1. ELBのDNS名でアクセス確認**
スタック作成後、AWS Management ConsoleまたはCLIでELB（Application Load Balancer）のDNS名を取得し、ブラウザでアクセスしてください。

#### **CLIコマンド例**
```bash
aws elbv2 describe-load-balancers \
  --names <Your-ALB-Name> \
  --query "LoadBalancers[0].DNSName" \
  --region ap-northeast-1
```

期待される結果：
- WordPressのセットアップ画面が表示されます。

---

## **削除手順**

使い終わったら、作成と逆の順に削除します。NATゲートウェイ（2つ）、ALB、EC2、RDS、EFSは、削除するまで料金がかかります。

```bash
aws cloudformation delete-stack --stack-name wordpress-main-stack --region ap-northeast-1
aws cloudformation wait stack-delete-complete --stack-name wordpress-main-stack --region ap-northeast-1
aws s3 rb s3://<your-bucket-name> --force
aws ssm delete-parameters --names computing-url database-url filesystem-url firewall-url loadbalancer-url network-url --region ap-northeast-1
aws cloudformation delete-stack --stack-name setup-parameters-stack --region ap-northeast-1
```

---

## **注意事項**

1. **S3バケット名**
   - `upload_and_register.sh`スクリプト内で指定するS3バケット名は事前に作成し、適切な名前に書き換えてください。
   ```bash
   aws s3 mb s3://<your-bucket-name> --region ap-northeast-1
   ```

2. **IAMポリシー**
   - CloudFormationスタックやEC2インスタンスがParameter Storeやその他AWSリソースにアクセスできるよう、適切なIAMポリシーが設定されていることを確認してください。

3. **セキュリティグループ設定**
   - ELBおよびEC2インスタンス間の通信が許可されていること、およびインターネットからELBへのHTTPアクセスが許可されていることを確認してください。

---

## **教材・検証用途の注意**

このテンプレートはハンズオンでの検証用です。簡単に試せるよう、次のような簡易設定にしています。

- テンプレート内の既定のデータベースパスワード
- Parameter Storeへの`String`型での登録(パスワードを含む)

本番環境ではそのまま使わず、強固なパスワード、`SecureString`などに変更してください。

---

## **ディレクトリ構造**

```
.
├── templates/
│   ├── computing.yml
│   ├── database.yml
│   ├── filesystem.yml
│   ├── firewall.yml
│   ├── loadbalancer.yml
│   └── network.yml
├── setup-parameters.yml
├── main.yml
├── upload_and_register.sh
├── test_upload_and_register.sh
└── README.md
```

---
