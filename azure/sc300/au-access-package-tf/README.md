# au-access-package-tf

部署属性に基づく動的セキュリティグループ、東京支社の管理単位(Administrative Unit)にスコープを絞ったヘルプデスク管理者の委任、および承認必須・30日有効期限付きのエンタイトルメント管理アクセスパッケージを、Terraformで作るハンズオンです。テナントの初期ドメイン(`*.onmicrosoft.com`)は自動で取得するため、変数の書き換えなしでそのままデプロイできます。

## 構成

![au-access-package-tf の構成図](architecture.png)

図の元データは[architecture.drawio](architecture.drawio)。

| 要素 | 内容 |
|---|---|
| 検証ユーザー3名(`azuread_user`) | 東京AUに入れる`soc-analyst`(`department = "Security-SOC"`)、東京AU限定のヘルプデスク担当者`tokyo-helpdesk`、AUの外に置く比較用ユーザー`osaka-user`(`department = "Sales-Osaka"`) |
| 動的セキュリティグループ(`azuread_group`) | `(user.department -eq "Security-SOC") -and (user.accountEnabled -eq true)`に一致するユーザーだけを自動でメンバーにする。手動でのメンバー追加・削除はできない |
| 管理単位とスコープ委任(`azuread_administrative_unit`) | `AU-Tokyo-Branch`に`soc-analyst`だけを入れ、`tokyo-helpdesk`にこの管理単位スコープ限定の`Helpdesk Administrator`を割り当てる |
| エンタイトルメント管理(`azuread_access_package`) | カタログ(`Project-Alpha-Catalog`)にセキュリティグループをリソース登録し、アクセスパッケージに関連付けたうえで、社内メンバー申請可・承認必須・30日失効の割り当てポリシーを付ける |

## 前提

- Microsoft Entra ID P2ライセンスが有効な検証用テナント(動的グループはP1以上、エンタイトルメント管理のアクセスパッケージはP2が必要。30日試用版で動作する)
- サインインするユーザーに`グローバル管理者`(または`特権ロール管理者` + `ID ガバナンス管理者` + `ユーザー管理者`)があること
- **Azure Cloud Shell**、またはTerraform 1.6以上・Azure CLI・Gitが入った手元のPC

## 手順

以降のコマンドは、Azure Cloud Shell(Bash)または手元のターミナルで実行する。

### 1. クローンする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/sc300/au-access-package-tf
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

`Enter a value:`と聞かれたら`yes`を入力する。

### 4. 動的グループ・管理単位・アクセスパッケージを確かめる

1. **動的メンバーシップの「ルールの検証」を見る**:
   Microsoft Entra管理センター(`https://entra.microsoft.com`)で **[ID] > [グループ] > [すべてのグループ]** から`lab-sc300-dynamic-soc-members`を開き、**[動的メンバーシップ ルール] > [ルールの検証]** タブで`soc-analyst`と`osaka-user`を追加する。`soc-analyst`だけ条件一致になり、`osaka-user`は`department`不一致の理由が表示される。
2. **管理単位(AU)のスコープ境界を見る**:
   **[ID] > [ロールと管理者] > [管理単位]** から`lab-sc300-AU-Tokyo-Branch`を開き、[ロールと管理者]の[ヘルプデスク管理者]に`tokyo-helpdesk`が「スコープ: この管理単位」として入っていることを確かめる。`tokyo-helpdesk`はAU内の`soc-analyst`のパスワードだけをリセットでき、AU外の`osaka-user`はリセットできない。
3. **My Accessポータルから申請画面を見る**:
   Terraformを実行したユーザーのまま`https://myaccess.microsoft.com` を開くと、[アクセス パッケージ]の一覧に`lab-sc300-Project-Alpha-Workspace`が出る。[要求]を押すと業務上の理由の入力欄が出て、承認者(Terraformを実行したユーザー)への承認待ちになることを確かめられる。承認者は自分の要求を承認できないため、この要求は7日後に自動で却下される。

## うまくいかないとき

- `terraform apply`の直後に`az ad group member list`で動的グループのメンバーを見ても空の場合は、Entra側のバックグラウンド評価がまだ走っていない。1〜2分待つか、管理センターの[ルールの検証]タブで即時に式評価を確かめる。
- `azuread_access_package_catalog`の作成で権限またはライセンスエラーが出る場合は、テナントでMicrosoft Entra ID P2(試用版を含む)が有効になっているかを見る。

## 削除

このハンズオンで作るリソースに時間課金はかからないが、検証ユーザーやアクセスパッケージを残さないよう使い終わったら削除する。

```bash
terraform destroy
```

確認を求められたら`yes`を入力する。削除されたことは次のコマンドが空になることで確かめられる。

```bash
az ad user list --filter "startswith(displayName,'lab-sc300')" --query "[].userPrincipalName" -o tsv
```

削除した検証ユーザー・グループ・管理単位は、論理削除の状態で30日間残り、その後自動で完全に削除される。

## 改善の候補

| 候補 | 理由 |
|---|---|
| 役員や特権ユーザー保護には制限付き管理単位(`isMemberManagementRestricted`)を使う | 通常のAUは下位管理者にスコープを絞って権限を渡す仕組みなので、テナント全体のユーザー管理者はAU内のユーザーも操作できる。上位のテナント管理者からの操作自体をブロックしたい場合は、作成時に制限付き管理単位を有効にする(作成後に後から無効へ戻すことはできず、動的グループも入れられない) |
| アクセスパッケージに定期的なアクセスレビューを組み合わせる | 30日の有効期限延長を許可する場合でも、四半期ごとのアクセスレビューを付けて不要なメンバーシップが残らないようにできる |
| 接続されている組織(Connected organizations)を追加して外部パートナー向けポリシーを分ける | 社内メンバー用ポリシーとは別に、提携先ドメインのゲスト用ポリシーを作って外部スポンサー承認と短い有効期限を強制できる |
