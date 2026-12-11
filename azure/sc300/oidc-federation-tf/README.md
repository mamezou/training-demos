# oidc-federation-tf

クライアントシークレットや証明書を1つも発行せず、GitHub ActionsのOIDCトークンでMicrosoft Entra IDに認証するワークロードIDフェデレーションの構成を、Terraformで作るハンズオンです。同じクライアントIDに対して「アプリの登録(Application Object)」と「エンタープライズアプリケーション(Service Principal)」が別々のオブジェクトとして作られることと、GitHub Actionsの`environment`指定で`subject`クレームが切り替わる挙動を確かめます。

## 構成

![oidc-federation-tf の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| アプリの登録(`azuread_application`) | テナント内のアプリケーション定義。クライアントシークレット(`passwordCredentials`)は空のままにする |
| エンタープライズアプリ(`azuread_service_principal`) | テナント内の実体。`app_role_assignment_required = true`(割り当て必須)をここに設定する。Azure RBACやワークロードID条件付きアクセスもこちらに紐づく |
| フェデレーション資格情報(ブランチ用) | `repo:<org>/<repo>:ref:refs/heads/main` の`subject`を信頼する設定。`environment`を指定しない通常のジョブからのトークン交換を許可する |
| フェデレーション資格情報(環境用) | `repo:<org>/<repo>:environment:production` の`subject`を信頼する設定。承認ゲート付きの`environment: production`ジョブからのトークン交換を許可する |

## 前提

- Microsoft Entraテナント(開発・検証用テナント推奨。Freeライセンスのみで動作し、Azureサブスクリプションは不要)
- サインインするユーザーに`アプリケーション管理者`または`クラウド アプリケーション管理者`以上のロールがあること
- **Azure Cloud Shell**(ブラウザのみで実行でき、TerraformとAzure CLIが最初から入っている)または手元のPCに以下が入っていること
  - Terraform 1.6以上
  - Azure CLI
  - Git

## 手順

以降のコマンドは、Azure Cloud Shell(Bash)または手元のターミナルで実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/sc300/oidc-federation-tf
```

### 2. Microsoft Entraにログインする

手元のPCで実行するときだけ、`az login`でサインインする(Azure Cloud Shellではすでにログイン済みのため不要)。

```bash
az login --allow-no-subscriptions
```

### 3. デプロイする

実際に自分のGitHubリポジトリから`azure/login@v2`まで試す場合は、`terraform.tfvars`の`github_org`と`github_repo`を自分のリポジトリ名に書き換える。Entra側のオブジェクト構造だけを確かめる場合は既定値のままでよい。

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

`Enter a value:`と聞かれたら`yes`を入力する。出力に`client_id`、`application_object_id`、`service_principal_object_id`が表示されたら完了。

### 4. オブジェクトの分離とシークレット0件を確かめる

1. `application_object_id`と`service_principal_object_id`が別のUUIDになっていることと、クライアントシークレットが1件も作られていないことをCLIで確かめる。

```bash
APP_ID=$(terraform output -raw client_id)
SP_OBJ_ID=$(terraform output -raw service_principal_object_id)

az ad app show --id "$APP_ID" --query "{displayName:displayName, passwordCredentials:passwordCredentials, keyCredentials:keyCredentials}" -o json
az ad app federated-credential list --id "$APP_ID" -o table
az ad sp show --id "$SP_OBJ_ID" --query "{displayName:displayName, appRoleAssignmentRequired:appRoleAssignmentRequired}" -o json
```

2. Microsoft Entra管理センター(`https://entra.microsoft.com`)を開き、**[ID] > [アプリケーション] > [アプリの登録]** と **[エンタープライズ アプリケーション]** の両方から`lab-sc300-github-oidc-app`を開く。
   - **フェデレーション資格情報**は「アプリの登録」の[証明書とシークレット]にだけ表示される
   - **ユーザーがサインインする必要がありますか?(割り当てが必要ですか?)** や **条件付きアクセス** は「エンタープライズ アプリケーション」側にだけ表示される

## うまくいかないとき

- GitHub Actions側から`azure/login@v2`を実行したときに`AADSTS70021: No matching federated identity record found`が出る場合は、エラー文に出ているトークンの`sub`と、Entraに登録した`subject`が一字一句一致しているかを見る。特にジョブに`environment: production`を足すと、`main`ブランチ上で動いていても`sub`が`ref:refs/heads/main`から`environment:production`へ丸ごと切り替わる。
- GitHub Actions側で`Unable to get ACTIONS_ID_TOKEN_REQUEST_URL env variable`が出る場合は、ワークフローまたはジョブに`permissions: { id-token: write }`が付いていない。

## 削除

このハンズオンで作るリソースに料金はかからないが、検証用のアプリ登録を残さないよう使い終わったら削除する。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。削除されたことは次のコマンドが空になることで確かめられる。

```bash
az ad app list --display-name "lab-sc300-github-oidc-app" --query "[].appId" -o tsv
```

削除したアプリの登録とエンタープライズアプリケーションは、論理削除の状態で30日間残り、その後自動で完全に削除される。

## 改善の候補

| 候補 | 理由 |
|---|---|
| ワークロードID向けの条件付きアクセスを足す | サービスプリンシパルからのトークン取得を許可する送信元IP範囲を縛ったり、Identity Protectionでリスクが検出されたサービスプリンシパルを自動ブロックしたりできる(Workload Identities Premiumライセンスが必要) |
| GitHub Environmentに必須レビュー担当者を設定する | `environment:production`用のフェデレーション資格情報と組み合わせることで、人間の承認を通過したジョブだけに本番用トークンを発行できる |
| Azure上で動くアプリならマネージドIDに置き換える | 実行基盤がGitHub Actionsなどの外部ではなくAzure Container AppsやFunctionsなら、アプリ登録自体を作らずマネージドIDを使うほうが管理対象が減る |
