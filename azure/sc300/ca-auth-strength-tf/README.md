# ca-auth-strength-tf

フィッシング耐性MFAだけを許可するカスタム認証強度、パブリックIPの名前付き場所、緊急アクセス用の除外グループ、および2本の条件付きアクセスポリシー(特権ロール保護とレガシ認証ブロック)を、Terraformで作るハンズオンです。締め出し事故が起きないよう既定では**レポート専用モード**かつ実行者本人を除外してデプロイし、Entra管理センターのWhat Ifツールで複数ポリシーが同時に一致したときの評価ルールを確かめます。

## 構成

![ca-auth-strength-tf の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| 緊急アクセス除外グループ(`azuread_group`) | 条件付きアクセスの除外対象にするBreak-glassアカウント用グループ |
| 名前付き場所(`azuread_named_location`) | 信頼済み(`trusted = true`)のIP範囲。Microsoft Entraの仕様上、RFC 1918プライベートIPは登録できないためパブリックCIDR(既定はRFC 5737の`203.0.113.0/24`)を使う |
| カスタム認証強度(`azuread_authentication_strength_policy`) | `fido2`(パスキー/セキュリティキー)、`windowsHelloForBusiness`、`x509CertificateMultiFactor`(証明書ベースMFA)の3方式だけを許可し、SMSや音声通話・プッシュ通知を認めない定義 |
| 条件付きアクセス①(`CA01`) | グローバル管理者・セキュリティ管理者・ヘルプデスク管理者に対し、上のカスタム認証強度と4時間ごとのサインイン頻度を要求する |
| 条件付きアクセス②(`CA02`) | 全ユーザーに対し、`exchangeActiveSync`と`other`(レガシ認証クライアント)からのサインインをブロックする |

## 前提

- Microsoft Entra ID P1またはP2ライセンスが有効な検証用テナント(Entra管理センターから30日間の無料試用版を有効化できる)
- サインインするユーザーに`条件付きアクセス管理者`と`グループ管理者`(または`グローバル管理者`)があること
- **Azure Cloud Shell**、またはTerraform 1.6以上・Azure CLI・Gitが入った手元のPC

## 手順

以降のコマンドは、Azure Cloud Shell(Bash)または手元のターミナルで実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/sc300/ca-auth-strength-tf
```

### 2. Microsoft Entraにログインする

手元のPCで実行するときだけサインインする(Azure Cloud Shellでは不要)。

```bash
az login --allow-no-subscriptions
```

### 3. デプロイする

```bash
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
```

`Enter a value:`と聞かれたら`yes`を入力する。2本のポリシーが`enabledForReportingButNotEnforced`(レポート専用)で作られる。

### 4. What Ifツールで複数ポリシーの合成ルールを確かめる

1. Microsoft Entra管理センター(`https://entra.microsoft.com`)で **[保護] > [条件付きアクセス] > [ポリシー]** を開き、`lab-sc300-CA01...`と`lab-sc300-CA02...`がレポート専用で並んでいることを確認する。
2. 上部の **[What If]** を開き、検証用の別ユーザー(セキュリティ管理者またはヘルプデスク管理者ロールを持つユーザー)を選んで次の3通りを比べる。
   - クライアントアプリを **ブラウザー** にする: `CA01`だけが一致し、カスタム認証強度と4時間再認証が要求される
   - クライアントアプリを **その他クライアント** にする: `CA01`(認証強度要求)と`CA02`(ブロック)の両方が一致し、**ブロックが最優先で適用される**
   - そのユーザーを`lab-sc300-break-glass-exclusion`グループのメンバーに入れてもう一度試す: **包含(Include)と除外(Exclude)が重なったときは常に除外が優先**され、どちらのポリシーも適用対象外になる

## うまくいかないとき

- `trusted_public_cidrs`を`192.168.1.0/24`や`10.0.0.0/8`に書き換えて`terraform apply`すると、Microsoft Graphが`400 Bad Request`で拒否する。クラウド側のEntra IDにはローカルLANのプライベートIPは届かないため、会社のグローバル送信元IP(パブリックCIDR)を指定する必要がある。
- テナントにEntra ID Freeしか無い場合、条件付きアクセスポリシーの作成時にライセンス不足のエラーになる。検証テナントの[ライセンス]画面からMicrosoft Entra ID P2の無料試用版を開始してから再実行する。

## 削除

このハンズオンで作るリソースに時間課金はかからないが、検証用のポリシーを残さないよう使い終わったら削除する。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。削除後は次のコマンドが空になることで確かめられる。

```bash
az rest --method GET \
  --url "https://graph.microsoft.com/v1.0/identity/conditionalAccess/policies?\$filter=startswith(displayName,'lab-sc300')" \
  --query "value[].displayName" -o tsv
```

削除した条件付きアクセスポリシー・名前付き場所・グループは、論理削除の状態で30日間残り、その後自動で完全に削除される。

## 改善の候補

| 候補 | 理由 |
|---|---|
| 緊急アクセスアカウント自体にFIDO2キーを登録する | 条件付きアクセスからは除外しても、アカウント単体ではフィッシング耐性MFA(パスキー/FIDO2)を有効にして保護するのが現行の推奨運用 |
| 条件付きアクセスの変更を保護されたアクション(Protected actions)で守る | 条件付きアクセス管理者を持っていても、ポリシーの削除や無効化を行う瞬間だけ追加の認証強度を要求して改ざんを防げる |
| サインインログの[Report-only]タブで実トラフィックを数日間観察してから`enabled`に切り替える | What Ifだけでなく実際のユーザーの非対話型サインインへの影響を確認してから強制モードへ移行できる |
