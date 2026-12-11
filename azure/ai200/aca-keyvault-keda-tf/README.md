# aca-keyvault-keda-tf

Azure Container Apps上で動くAIアプリケーションが、APIキーをコードやコンテナ定義に平文で書かずに扱う構成を、Terraformで作るハンズオンです。ユーザー割り当てマネージドIDに`Key Vault Secrets User`ロールだけを与え、Container Appの`secret`ブロックがKey Vaultを直接参照して環境変数`AI_API_KEY`に注入します。あわせて、HTTPの同時リクエスト数をトリガーに0〜5レプリカで増減するKEDAスケーリングと、Log Analyticsへのコンテナログ収集を確かめます。

## 構成

![aca-keyvault-keda-tf の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| リソースグループ(`azurerm_resource_group`) | すべてのリソースの入れ物。`rg-<prefix>-aca-kv-keda` |
| Log Analyticsワークスペース(`azurerm_log_analytics_workspace`) | Container Appsのコンソールログとシステムログの置き場。`ContainerAppConsoleLogs_CL`テーブルをKQLで読む |
| ユーザー割り当てマネージドID(`azurerm_user_assigned_identity`) | Container AppにアタッチするID。アプリ側はこれ1つでKey Vaultに認証するため、接続文字列やキーをコードに持たない |
| Key Vault(`azurerm_key_vault`) | `rbac_authorization_enabled = true`でアクセス制御をAzure RBACに一本化。`purge_protection_enabled = false`なので検証後に完全削除できる。サンプルのAIエンドポイント用APIキー(`random_password`で生成)を`ai-api-key`というシークレットとして格納する |
| ロール割り当て(`azurerm_role_assignment`) | マネージドIDには`Key Vault Secrets User`(読み取り専用)、`terraform apply`を実行するユーザーには`Key Vault Secrets Officer`(シークレットの書き込み用)を付与する |
| Container Apps環境(`azurerm_container_app_environment`) | KEDAでスケーリングする実行基盤。ログ出力先に上のワークスペースを指定する |
| Container App(`azurerm_container_app`) | `secret`ブロックの`key_vault_secret_id`(バージョンなしID)と`identity`(マネージドIDのリソースID)でKey Vaultを参照し、`env`の`secret_name`経由で`AI_API_KEY`に注入する。`min_replicas = 0`、`max_replicas = 5`で`http_scale_rule`によるゼロスケールを有効にする。イメージは公開サンプルの`mcr.microsoft.com/k8se/quickstart:latest` |

## 前提

- Azureサブスクリプション(従量課金。Container Apps・Log Analyticsは使用量に応じた課金、Key Vaultはシークレット操作ごとの少額課金)
- サインインするユーザーに、リソースグループを作れる`共同作成者`以上と`ロールの割り当て`ができる権限(`所有者`または`ユーザー アクセス管理者`との組み合わせ)があること
- **Azure Cloud Shell**(ブラウザのみで実行でき、TerraformとAzure CLIが最初から入っている)または手元のPCに以下が入っていること
  - Terraform 1.6以上
  - Azure CLI
  - Git

## 手順

以降のコマンドは、Azure Cloud Shell(Bash)または手元のターミナルで実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/ai200/aca-keyvault-keda-tf
```

### 2. Azureにログインする

手元のPCで実行するときだけ、`az login`でサインインする(Azure Cloud Shellではすでにログイン済みのため不要)。

```bash
az login
az account set --subscription "<使うサブスクリプションのIDまたは名前>"
```

### 3. デプロイする

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

`Enter a value:`と聞かれたら`yes`を入力する。出力に`container_app_fqdn`、`key_vault_name`、`log_analytics_workspace_name`が表示されたら完了。Key Vault名はグローバルで一意にするため、末尾にランダムな6文字が付く。

### 4. 平文を定義に残していないことを確かめる

Container Appの`secrets`設定には、シークレットの値ではなくKey VaultのURLと使うIDだけが入っていることを確かめる。

```bash
az containerapp show \
  -n ca-lab-ai200-demo \
  -g rg-lab-ai200-aca-kv-keda \
  --query "properties.configuration.secrets" -o json
```

`keyVaultUrl`にKey VaultのシークレットURI、`identity`にマネージドIDのリソースIDが表示され、`value`(平文)は存在しないことが分かる。環境変数`AI_API_KEY`の値も`az containerapp show`では`secretRef`として隠されたままになる。

### 5. アプリにアクセスしてリビジョンを確かめる

```bash
curl -s "https://$(terraform output -raw container_app_fqdn)" | head -5

az containerapp revision list \
  -n ca-lab-ai200-demo \
  -g rg-lab-ai200-aca-kv-keda \
  --query "[].{name:name, active:properties.active, replicas:properties.replicas, created:properties.createdTime}" \
  -o table
```

ブラウザで`https://<container_app_fqdn>`を開くと、クイックスタートのサンプルページが表示される。`curl`でアクセスした直後は`replicas`が1になっている。

### 6. ゼロスケールを確かめる

`min_replicas = 0`なので、しばらく(数分)アクセスしないでからもう一度手順5の`revision list`を実行すると、`replicas`が0になっている。再起動が必要な初回アクセスでは数秒のコールドスタートが起き、レスポンスが返るまで待たされることも合わせて確かめる。

### 7. コンテナのログをKQLで読む

AzureポータルでLog Analyticsワークスペース(`terraform output -raw log_analytics_workspace_name`の名前)を開き、[ログ]から次のクエリを実行する。

```kusto
ContainerAppConsoleLogs_CL
| where ContainerAppName_s == "ca-lab-ai200-demo"
| order by TimeGenerated desc
| project TimeGenerated, RevisionName_s, Log_s
| take 50
```

スケーリングの様子はシステムログ側の`ContainerAppSystemLogs_CL`でも追える。

## うまくいかないとき

- `terraform apply`の途中で`azurerm_key_vault_secret`の作成が403で失敗するときは、実行ユーザーへの`Key Vault Secrets Officer`の割り当てがまだ反映されていない。RBACの伝播には数分かかるので、少し待ってからもう一度`terraform apply`を実行する。
- リビジョンが`ProvisioningFailed`になる、またはリビジョンのシステムログにKey Vaultのシークレット解決失敗が出るときは、次の2点を見る。`secret`ブロックの`identity`にマネージドIDの「リソースID」(`/subscriptions/.../userAssignedIdentities/...`)を指定したか(クライアントIDのUUIDではない)、マネージドIDへの`Key Vault Secrets User`の伝播が済んでいるか。伝播待ちの場合は`az containerapp revision restart -n ca-lab-ai200-demo -g rg-lab-ai200-aca-kv-keda --revision <リビジョン名>`で再起動する。
- アプリは起動するのに環境変数`AI_API_KEY`が空のときは、`env`ブロックの`secret_name`と`secret`ブロックの`name`が一致しているかを見る。
- Key Vaultの作成が`VaultAlreadyExists`で失敗するときは、名前のグローバル一意制約にぶつかっている。`prefix`を変えるか、同名の論理削除済みボールトが残っていないか(`az keyvault list-deleted`)を確かめる。

## 削除

Container AppsとLog Analyticsは使用量課金、Key Vaultは操作課金なので放置しても大きな料金にはならないが、使い終わったら削除する。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。AzureRMプロバイダーの既定設定(`purge_soft_delete_on_destroy = true`)により、Terraformはボールト削除後にパージまで試みる(`purge_protection_enabled = false`かつ実行者にパージ権限があれば完了する)。パージに失敗して論理削除のボールトが残ったときは、次のコマンドでパージする。

```bash
az keyvault list-deleted --query "[?contains(name, 'kv-lab-ai200')].name" -o tsv
az keyvault purge -n <表示された名前>
```

Log Analyticsワークスペースは、削除後も14日間は論理削除の状態で残る。

## 改善の候補

| 候補 | 理由 |
|---|---|
| Azure Container Registryにイメージを置き、`AcrPull`ロールをマネージドIDに付与する | 今はパブリックのMCRイメージを匿名で取っている。自作のAIアプリのイメージをACRに置く構成では、レジストリの資格情報も`secret`に書かずマネージドIDで引ける |
| `revision_mode = "Multiple"`にして`traffic_weight`を複数リビジョンに分ける | 新しいプロンプトやモデル設定を載せたリビジョンに10%だけ流す、といったカナリアリリースができる |
| Azure App Configurationのセンチネルキーと組み合わせる | モデル名や温度などの設定値をApp Configurationに置き、センチネルキーの更新をトリガーにリビジョンを作り直さずアプリ側で再読込させられる |
