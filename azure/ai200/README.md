# AI-200のデモの構成図とハンズオン

AI-200(Developing AI Cloud Solutions on Azure)の授業で見せるデモと、自分のサブスクリプションで試せるハンズオンをまとめました。授業の後の見返しや試験前の動作確認に使ってください。

## 自分のサブスクリプションで試せるハンズオン

自分のAzureサブスクリプション(検証用推奨)で試せるTerraformのハンズオンです。手順は各フォルダのREADMEにあります。手元のPCにツールを入れなくても、ブラウザのAzure Cloud Shellだけでそのまま動かせます。リソースは従量課金なので、使い終わったら削除してください。

| モジュール | ハンズオン | 内容 | 所要時間の目安 |
|---|---|---|---|
| AIソリューションのデプロイと運用 | [aca-keyvault-keda-tf](aca-keyvault-keda-tf/) | ユーザー割り当てマネージドIDとKey Vault(RBACモード)を使い、APIキーを平文で持たないContainer Appsアプリを作ります。`secret`ブロックのKey Vault参照と`secret_name`による環境変数注入、HTTP同時リクエスト数によるKEDAゼロスケール、`ContainerAppConsoleLogs_CL`のKQL確認まで行います。 | 20〜30分 |

## 授業で見せるデモのポイント

### Azure AI Foundryのモデルカタログとデプロイ

Azure AI Foundryポータルでモデルカタログを開き、GPT系モデルをサーバーレスAPI(MaaS)とプロビジョンドスループットの違いと合わせてデプロイします。デプロイ後のエンドポイントとキーの確認場所、プレイグラウンドでの動作確認を見せます。

参考: [Azure AI Foundry とは](https://learn.microsoft.com/azure/ai-foundry/what-is-azure-ai-foundry)

### APIキーをコードに置かない構成(AI-200頻出)

AIサービスのエンドポイントキーをアプリの設定値として直書きするのではなく、Key Vaultに格納してマネージドIDで取り出す構成を比べます。Container Appsでは`secret`ブロックがKey Vaultを直接参照でき、`az containerapp show`にも値が出ないことを上のハンズオンで確かめます。

![Container Apps・Key Vault・KEDAの構成図](aca-keyvault-keda-tf/architecture.png)

参考: [Azure Container Apps でシークレットを管理する](https://learn.microsoft.com/azure/container-apps/manage-secrets)、[Azure RBAC を使用して Key Vault のキー、証明書、シークレットへのアクセスを提供する](https://learn.microsoft.com/azure/key-vault/general/rbac-guide)

### Container AppsのKEDAスケーリング

HTTP同時リクエスト数、Azure Queueの長さなどのイベントトリガーでレプリカが増減する仕組みを見せます。`min_replicas = 0`にすると待機中の課金がほぼゼロになる代わりに、初回アクセスでコールドスタートが起きることを確かめます。

参考: [Azure Container Apps でスケーリング ルールを設定する](https://learn.microsoft.com/azure/container-apps/scale-app)

### Azure AI Content SafetyとFoundry Agent Service

Content Safetyのテキスト・画像モデレーションをポータルで試し、カテゴリごとの重大度スコアを確かめます。あわせてFoundry Agent Serviceでツール呼び出しを伴うエージェントの作成画面を見せます。

参考: [Azure AI Content Safety とは](https://learn.microsoft.com/azure/ai-services/content-safety/overview)、[Azure AI Foundry Agent Service とは](https://learn.microsoft.com/azure/ai-foundry/agents/overview)
