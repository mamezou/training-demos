# blob-data-protection-bicep

共有キー認証を無効にしたStorage AccountをBicepで作り、誤って上書き・削除したBlobの復旧、ライフサイクル管理によるアクセス層の移行、期限付きのユーザー委任SASでの共有を試すハンズオンです。AZ-104の「ストレージの実装と管理」の範囲を、1つの業務シナリオに沿って練習します。

教材・検証用の構成です。ネットワークの制限、監視、地理冗長などを省いているため、本番環境には使わないでください。

> テンプレートと手順は、公式ドキュメントとファイル同士の整合をもとに作っています。Azureへの実際のデプロイは行っていません。待ち時間、出力の形、エラーの文言は、実際と異なることがあります。

所要時間の目安は75分です。

## 学習目標

- 共有キー認証と匿名アクセスを止め、Microsoft Entra IDの認証だけでBlobを操作する
- バージョニング、Blobの論理削除、コンテナーの論理削除が、それぞれ何を守るかを使い分ける
- 上書きと削除の前の内容に戻す。`undelete`だけでは戻らない場合がある理由を説明する
- ライフサイクル管理ルールの条件を読み取り、ホット・クール・アーカイブの違いを確かめる
- 読み取りだけの期限付きユーザー委任SASを発行し、期限切れと権限不足で拒否されることを確かめる

## シナリオ

あなたは、ある会社のストレージ管理者です。経理部門が月次報告書をBlob Storageに保存することになり、次の要件を受け取りました。

1. アカウントキーは漏えいの影響が大きいので、使えないようにする
2. 担当者が報告書を誤って上書き・削除しても、7日以内なら戻せるようにする
3. 古い報告書は、自動で安いアクセス層に移す
4. Azureのアカウントを持たない社外の会計事務所に、報告書を1つだけ、短い時間だけ見せる

## 構成

```mermaid
flowchart LR
  user["受講者<br>(ストレージ管理者)"]
  partner["会計事務所<br>(社外)"]
  entra["Microsoft Entra ID<br>Storage Blob Data Owner"]
  subgraph rg["リソースグループ rg-lab-az104-blob-protection"]
    subgraph sa["Storage Account(共有キー認証は無効)"]
      docs["コンテナー documents"]
      project["コンテナー project-2026"]
      protect["バージョニング・論理削除 7日"]
      lifecycle["ライフサイクル管理"]
    end
  end
  user -- "① サインイン" --> entra
  entra -- "② 読み書き・復元" --> docs
  user -. "③ SASのURLを渡す" .-> partner
  partner -- "④ HTTPSで読み取りだけ" --> docs
  docs <--> protect
  project <--> protect
  lifecycle --> docs
```

詳しい図は[architecture.drawio](architecture.drawio)([draw.io](https://app.diagrams.net/)で開く)。

| 要素 | 内容 |
|---|---|
| Storage Account | `stblob`で始まる名前。Standard LRS、既定のアクセス層はホット。共有キー認証は無効、匿名アクセスは禁止、HTTPS必須、TLS 1.2以上 |
| コンテナー | `documents`(報告書など)と`project-2026`(コンテナーごとの誤削除に使う) |
| バージョニング | 上書きと削除の前の内容を、過去のバージョンとして残す |
| 論理削除 | Blobとコンテナーのどちらも7日間。別々の設定になっている |
| ルール`tier-reports` | `documents/reports/`のBlobを、最終変更から30日でクール、90日でコールド、180日でアーカイブに移し、2,555日(約7年)で削除する |
| ルール`delete-old-versions` | `documents`の過去のバージョンを、作成から90日で削除する |
| ロールの割り当て | 受講者に`Storage Blob Data Owner`を、このStorage Accountのスコープだけで割り当てる |

[AZ-104のREADME](../README.md)にあるSASのデモは、ポータルでの基本操作を扱います。[private-endpoint-storage-bicep](../private-endpoint-storage-bicep/)は、ネットワークの経路を扱います。このハンズオンはデータの保護、保存コスト、キーを使わない共有に絞っています。

## 前提条件

- Azureサブスクリプション(従量課金)
- **Azure Cloud Shell(Bash)**、または以下が入った手元のPC(Linux、macOS、WSL)
  - Azure CLIとBicep(`az bicep install`で入る)
  - Git、`curl`

### 必要なRBACロール

ロールは、リソースを作るためのものと、Blobの中身を扱うためのものに分かれます。サブスクリプションの`所有者`でも、データのロールがなければ、Microsoft Entra IDの認証ではBlobを読めません。

| 用途 | 必要なロール | スコープ | 用意の方法 |
|---|---|---|---|
| リソースの作成と削除 | `共同作成者` | サブスクリプション | 事前に必要 |
| テンプレートの中でのロールの割り当て | `ロールベースのアクセス制御管理者` | サブスクリプション | 事前に必要。`所有者`なら、上の`共同作成者`も兼ねる |
| Blobの読み書き、バージョンの削除、ユーザー委任キーの取得 | `Storage Blob Data Owner` | Storage Account | テンプレートが自分に割り当てる |

過去のバージョンを削除する操作(手順7)には、`deleteBlobVersion`の権限が必要です。`Storage Blob Data Contributor`には含まれないため、ここでは`Storage Blob Data Owner`を使います。実務では、日常の読み書きは`Storage Blob Data Contributor`にとどめ、バージョンを消せる人を絞ります。

### 課金の目安

このハンズオンだけなら、**合計0.01ドル未満**の見込みです。時間で課金されるリソースはありません。

次の仮定で計算しました。単価は実際の価格ではなく、計算のために高めに置いた値です。リージョンと時期で変わるため、実際の単価は[Blob Storageの料金](https://azure.microsoft.com/pricing/details/storage/blobs/)と[料金計算ツール](https://azure.microsoft.com/pricing/calculator/)で確かめてください。

| 項目 | 使う量の仮定 | 仮の単価 | 計算 |
|---|---|---|---|
| 保存容量(過去のバージョンと論理削除の分を含む) | 1 MB未満を1か月 | 0.05ドル/GB・月 | 0.00005ドル |
| 書き込み・一覧・読み取りなどの操作 | 300回 | 0.10ドル/1万回 | 0.003ドル |
| データ転送(アウト) | 1 MB未満 | 0.15ドル/GB | 0.00015ドル |

実務で見落としやすい点が3つあります。

- 過去のバージョンと論理削除されたデータにも、容量の料金がかかる。上書きの多いBlobでは、容量が何倍にもなる
- クールは30日、コールドは90日、アーカイブは180日より早く削除や移動をすると、早期削除の料金がかかる。このハンズオンで対象になるのは、数十バイトのBlob 1つだけ
- ライフサイクル管理の機能は無料だが、アクセス層の変更は操作として課金される

## 構築手順

以降のコマンドは、すべて同じターミナルで実行します。途中でCloud Shellが切断されたら、手順3の変数と関数の設定からやり直してください。

### 1. クローンしてサインインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/blob-data-protection-bicep
```

手元のPCで実行するときだけ、サインインします(Azure Cloud Shellでは不要)。

```bash
az login
az account set --subscription "<使うサブスクリプションの名前>"
```

**期待結果**: `az account show --query name -o tsv`で、使うサブスクリプションの名前が表示される。

### 2. デプロイする

専用のリソースグループを新しく作ります。最後にリソースグループごと削除するので、既存のものは使わないでください。タグは、削除のスクリプトが対象を確かめるために使います。

```bash
RG=rg-lab-az104-blob-protection
az group create -n "$RG" -l japaneast --tags lab=az104-blob-data-protection -o table
```

自分のオブジェクトIDを取得し、構文を確かめてからデプロイします。

```bash
LEARNER_ID=$(az ad signed-in-user show --query id -o tsv)
az bicep build --file main.bicep --stdout > /dev/null && echo OK
az deployment group create -g "$RG" -n main \
  --template-file main.bicep \
  --parameters learnerObjectId="$LEARNER_ID" \
  --query properties.provisioningState -o tsv
```

**期待結果**: `OK`と表示され、1〜2分後に`Succeeded`と表示される。

変えられるパラメーターは次のとおりです。

| パラメーター | 既定値 | 内容 |
|---|---|---|
| `learnerObjectId` | なし(必須) | Blobを操作するユーザーのオブジェクトID |
| `learnerPrincipalType` | `User` | サービスプリンシパルで実行するときは`ServicePrincipal` |
| `softDeleteRetentionDays` | `7` | 論理削除の保持日数(1〜365) |
| `location` | リソースグループのリージョン | リソースを作るリージョン |

### 3. 変数と関数を設定する

```bash
RG=rg-lab-az104-blob-protection
output() { az deployment group show -g "$RG" -n main --query "properties.outputs.$1.value" -o tsv; }
SA=$(output storageAccountName)
DOCS=$(output documentsContainerName)
PROJECT=$(output projectContainerName)
REPORT=reports/2026-12.csv
WORK=$(mktemp -d)
echo "$SA $DOCS $PROJECT"
```

繰り返し使う操作を関数にします。どれも`--auth-mode login`を付け、Microsoft Entra IDで認証します。

```bash
# 内容を指定してアップロードする: put <Blob名> <内容>
put() {
  printf '%s\n' "$2" > "$WORK/upload.txt"
  az storage blob upload --account-name "$SA" -c "$DOCS" -n "$1" -f "$WORK/upload.txt" \
    --overwrite --auth-mode login --no-progress -o none
}
# 内容を表示する: get <Blob名>
get() {
  az storage blob download --account-name "$SA" -c "$DOCS" -n "$1" -f "$WORK/download.txt" \
    --auth-mode login --no-progress -o none && cat "$WORK/download.txt"
}
# 論理削除されたものも含めて、バージョンの一覧を更新日時の古い順に表示する: versions <Blob名>
versions() {
  az storage blob list --account-name "$SA" -c "$DOCS" --prefix "$1" --include vd \
    --auth-mode login \
    --query 'sort_by(@, &properties.lastModified)[].{version:versionId, modified:properties.lastModified, current:isCurrentVersion, deleted:deleted, size:properties.contentLength}' \
    -o table
}
# 過去のバージョンをコピーして、現在のバージョンにする: promote <Blob名> <バージョンID>
# コピーは非同期なので、完了するまで最大60回、状態を確かめる
promote() {
  local status i
  az storage blob copy start --account-name "$SA" \
    --destination-container "$DOCS" --destination-blob "$1" \
    --source-uri "https://$SA.blob.core.windows.net/$DOCS/$1?versionid=$2" \
    --auth-mode login -o none || return 1
  for i in $(seq 60); do
    status=$(az storage blob show --account-name "$SA" -c "$DOCS" -n "$1" \
      --auth-mode login --query properties.copy.status -o tsv)
    case "$status" in
      success) echo "コピーが完了しました"; return 0 ;;
      failed | aborted) break ;;
    esac
    sleep 2
  done
  echo "コピーが完了していません(状態: ${status:-取得できない})" >&2
  return 1
}
```

**期待結果**: `stblob`で始まる名前と、`documents`、`project-2026`が表示される。関数の定義では何も表示されない。

以降の`versions`の一覧では、値のない欄は空になり、全部の行で値がない列は列ごと表示されないことがあります。`Current`や`Deleted`の列がないときは、`True`の行が1つもないという意味です。

### 4. 設定と、キーが使えないことを確かめる

```bash
az storage account show -g "$RG" -n "$SA" \
  --query "{sharedKey:allowSharedKeyAccess, anonymous:allowBlobPublicAccess, httpsOnly:enableHttpsTrafficOnly, tls:minimumTlsVersion}" \
  -o table
az storage account blob-service-properties show -g "$RG" -n "$SA" \
  --query "{versioning:isVersioningEnabled, blobDays:deleteRetentionPolicy.days, containerDays:containerDeleteRetentionPolicy.days}" \
  -o table
```

**期待結果**: `SharedKey`と`Anonymous`が`False`、`HttpsOnly`が`True`、`Tls`が`TLS1_2`。`Versioning`が`True`、2つの日数が`7`になる。

アカウントキーで一覧を取得してみます。

```bash
az storage blob list --account-name "$SA" -c "$DOCS" --auth-mode key -o table
```

**期待結果**: `Key based authentication is not permitted on this storage account`(`KeyBasedAuthenticationNotPermitted`)というエラーで失敗する。キーを取得できる権限があっても、キーではデータに触れない。

報告書を、Microsoft Entra IDの認証でアップロードします。

```bash
put "$REPORT" "2026-12,sales,1200000"
get "$REPORT"
```

**期待結果**: `2026-12,sales,1200000`と表示される。権限のエラーになったときは、ロールの割り当てがまだ反映されていない。最大10分ほど待って再実行する。

匿名でもアクセスしてみます。

```bash
curl -s -o /dev/null -w 'HTTP %{http_code}\n' "https://$SA.blob.core.windows.net/$DOCS/$REPORT"
```

**期待結果**: `HTTP 200`以外になる。

拒否のときのステータスコードは、リクエストのAPIバージョンなどで変わるため、番号は問いません。ただし`HTTP 000`は、拒否ではなく接続の失敗です。ネットワークを確かめて再実行してください。

設定、バージョニング、SASの動作をまとめて確かめるスクリプトもあります。確認用のBlobを`verify/`の下に1つ作り、終わると削除します(過去のバージョンは残ります)。

```bash
bash verify.sh "$RG"
```

**期待結果**: すべての行が`[OK]`で始まり、最後に`すべて成功しました`と表示される。

## 誤操作からの復旧

バージョニングと論理削除を両方有効にすると、操作ごとに残るものが変わります。手順5〜8で1行ずつ確かめます。

| 誤操作 | 残るもの | 戻し方 | 手順 |
|---|---|---|---|
| 上書きした | 上書き前の内容が過去のバージョンになる | 過去のバージョンを昇格する | 5 |
| Blobを削除した | 現在のバージョンが過去のバージョンになる。**論理削除の状態にはならない** | 過去のバージョンを昇格する | 6 |
| 過去のバージョンを削除した | 論理削除の状態になる | `undelete`で戻し、必要なら昇格する | 7 |
| コンテナーを削除した | コンテナーが中身ごと論理削除の状態になる | コンテナーを復元する | 8 |

### 5. 上書き前のバージョンに戻す

担当者が、誤った金額で報告書を上書きしたとします。

```bash
put "$REPORT" "2026-12,sales,0"
get "$REPORT"
versions "$REPORT"
```

**期待結果**: 内容が`2026-12,sales,0`に変わる。一覧には2行あり、新しい行だけ`Current`が`True`になる。

現在のバージョンを除いて、更新日時(`lastModified`)が最も新しいバージョンのIDを取り出し、現在のバージョンに昇格します。バージョンIDは中身を解釈せずに使う値なので、新しさの判断には更新日時を使います。

```bash
PREVIOUS=$(az storage blob list --account-name "$SA" -c "$DOCS" --prefix "$REPORT" \
  --include v --auth-mode login \
  --query 'sort_by([?isCurrentVersion!=`true`], &properties.lastModified)[-1].versionId' -o tsv)
echo "$PREVIOUS"
promote "$REPORT" "$PREVIOUS"
get "$REPORT"
versions "$REPORT"
```

**期待結果**: `コピーが完了しました`と表示され、内容が`2026-12,sales,1200000`に戻る。一覧は3行に増える。昇格はコピーなので、誤った金額のバージョンも履歴に残る。

### 6. 削除したBlobを戻す

```bash
az storage blob delete --account-name "$SA" -c "$DOCS" -n "$REPORT" --auth-mode login
get "$REPORT"
versions "$REPORT"
```

**期待結果**: `get`は`BlobNotFound`(404)のエラーになる。`versions`では3行とも残り、`Current`が`True`の行がない。`Deleted`も`True`にならない。

論理削除の復元コマンドを試します。

```bash
az storage blob undelete --account-name "$SA" -c "$DOCS" -n "$REPORT" --auth-mode login
get "$REPORT"
```

**期待結果**: `undelete`を実行しても、`get`は`BlobNotFound`のまま。`undelete`が戻すのは論理削除されたバージョンで、現在のバージョンは作らない。

最も新しいバージョンを昇格します。

```bash
LATEST=$(az storage blob list --account-name "$SA" -c "$DOCS" --prefix "$REPORT" \
  --include v --auth-mode login \
  --query 'sort_by(@, &properties.lastModified)[-1].versionId' -o tsv)
promote "$REPORT" "$LATEST"
get "$REPORT"
```

**期待結果**: `コピーが完了しました`に続いて、`2026-12,sales,1200000`と表示される。

### 7. 論理削除されたBlobを復元する

今度は、Blobを削除したうえに、残った過去のバージョンまで削除した場合です。議事録のBlobで試します。

```bash
MINUTES=minutes.txt
put "$MINUTES" "budget approved"
az storage blob delete --account-name "$SA" -c "$DOCS" -n "$MINUTES" --auth-mode login
MINUTES_VERSION=$(az storage blob list --account-name "$SA" -c "$DOCS" --prefix "$MINUTES" \
  --include v --auth-mode login \
  --query 'sort_by(@, &properties.lastModified)[-1].versionId' -o tsv)
echo "$MINUTES_VERSION"
```

過去のバージョンを削除します。CLIのバージョンによる引数の違いを避けるため、REST APIを`az rest`で呼びます。

- `versionid`: [Delete Blob](https://learn.microsoft.com/rest/api/storageservices/delete-blob)のリファレンスに、小文字で載っているパラメーター。APIバージョン`2019-12-12`以降で使える
- `x-ms-version`: APIバージョンの指定。`az rest`は自動で付けず、Microsoft Entra IDの認証では`2017-11-09`以降の指定が必要になる。ここでは、両方の条件を満たす`2023-11-03`に固定する

```bash
az rest --method delete \
  --url "https://$SA.blob.core.windows.net/$DOCS/$MINUTES?versionid=$MINUTES_VERSION" \
  --resource https://storage.azure.com/ \
  --headers x-ms-version=2023-11-03
versions "$MINUTES"
```

**期待結果**: `az rest`は何も表示せずに終わる。一覧は1行で、`Deleted`が`True`になる。これが論理削除の状態で、7日を過ぎると完全に消える。

`undelete`で論理削除を取り消し、バージョンを昇格します。

```bash
az storage blob undelete --account-name "$SA" -c "$DOCS" -n "$MINUTES" --auth-mode login
versions "$MINUTES"
promote "$MINUTES" "$MINUTES_VERSION"
get "$MINUTES"
```

**期待結果**: `undelete`の後、一覧の`Deleted`が`True`ではなくなる。昇格すると`コピーが完了しました`に続いて、`budget approved`と表示される。

### 8. 削除したコンテナーを復元する

プロジェクトのコンテナーに資料を置いてから、コンテナーごと削除します。

```bash
printf 'design document\n' > "$WORK/design.txt"
az storage blob upload --account-name "$SA" -c "$PROJECT" -n design.txt -f "$WORK/design.txt" \
  --overwrite --auth-mode login --no-progress -o none
az storage container delete --account-name "$SA" -n "$PROJECT" --auth-mode login
az storage container list --account-name "$SA" --include-deleted --auth-mode login \
  --query "[].{name:name, deleted:deleted, version:version}" -o table
```

**期待結果**: `project-2026`の行の`Deleted`が`True`になり、`Version`に値が入る。

削除の処理が終わるまで30秒ほど待ってから復元します。

```bash
sleep 30
DELETED_VERSION=$(az storage container list --account-name "$SA" --include-deleted \
  --auth-mode login --query "[?name=='$PROJECT' && deleted].version | [0]" -o tsv)
az storage container restore --account-name "$SA" -n "$PROJECT" \
  --deleted-version "$DELETED_VERSION" --auth-mode login
az storage blob list --account-name "$SA" -c "$PROJECT" --auth-mode login \
  --query "[].name" -o tsv
```

**期待結果**: `design.txt`と表示される。コンテナーが中身ごと戻っている。

コンテナーの論理削除で戻せるのは、コンテナー全体だけです。また、Storage Account自体の削除は、どちらの論理削除でも防げません。実務では、削除ロックと組み合わせます。

## ライフサイクル管理とアクセス層

### 9. ルールの設定を確かめる

**ライフサイクル管理のルールは、すぐには実行されません。** 追加や変更をしてから、反映されて最初の実行が始まるまで、最大24時間かかります。このルールは最も短い条件でも最終変更から30日後なので、ハンズオンの間にBlobが移ることはありません。ここでは待たずに、設定の内容を確かめます。

2つのルールは動作の対象が違うので、1つずつ表示します。まず、現在のBlobを移すルールです。

```bash
az storage account management-policy show -g "$RG" --account-name "$SA" \
  --query "policy.rules[?name=='tier-reports'] | [0].{name:name, enabled:enabled, prefix:definition.filters.prefixMatch[0], cool:definition.actions.baseBlob.tierToCool.daysAfterModificationGreaterThan, cold:definition.actions.baseBlob.tierToCold.daysAfterModificationGreaterThan, archive:definition.actions.baseBlob.tierToArchive.daysAfterModificationGreaterThan, delete:definition.actions.baseBlob.delete.daysAfterModificationGreaterThan}" \
  -o jsonc
```

**期待結果**: `enabled`が`true`、`prefix`が`documents/reports/`、`cool`・`cold`・`archive`・`delete`が30・90・180・2555。数値は`30.0`のように表示されることがある。

次に、過去のバージョンを削除するルールです。

```bash
az storage account management-policy show -g "$RG" --account-name "$SA" \
  --query "policy.rules[?name=='delete-old-versions'] | [0].{name:name, enabled:enabled, prefix:definition.filters.prefixMatch[0], oldVersionDelete:definition.actions.version.delete.daysAfterCreationGreaterThan}" \
  -o jsonc
```

**期待結果**: `enabled`が`true`、`prefix`が`documents/`、`oldVersionDelete`が90。

次の点を読み取ってください。

- `prefixMatch`は、コンテナー名から書く。`reports/`だけでは一致しない
- `tier-reports`の起点は最終変更日。上書きすると日数は数え直しになる
- `minutes.txt`は`documents/reports/`の外にあるので、アクセス層は移らない

### 10. アクセス層を手動で変えて、違いを確かめる

30日後や180日後に起こることを、手動で先に試します。ルールの対象にならない場所に、専用のBlobを作ります。

```bash
SAMPLE=tier-sample.txt
tier() {
  az storage blob show --account-name "$SA" -c "$DOCS" -n "$SAMPLE" --auth-mode login \
    --query properties.blobTier -o tsv
}
put "$SAMPLE" "access tier sample"
tier
```

**期待結果**: `Hot`と表示される。

クールに移します。

```bash
az storage blob set-tier --account-name "$SA" -c "$DOCS" -n "$SAMPLE" --tier Cool --auth-mode login
tier
get "$SAMPLE"
```

**期待結果**: `Cool`と表示され、内容もすぐに読める。クールはオンラインのアクセス層なので、変わるのは料金と最低保存期間で、読み方は変わらない。

アーカイブに移します。

```bash
az storage blob set-tier --account-name "$SA" -c "$DOCS" -n "$SAMPLE" --tier Archive --auth-mode login
tier
get "$SAMPLE"
```

**期待結果**: `Archive`と表示される。`get`は`BlobArchived`(409)のエラーになり、読めない。

| アクセス層 | 読み取り | 最低保存期間 | 保存の料金 | 読み取りの料金 |
|---|---|---|---|---|
| ホット | すぐに読める | なし | 高い | 安い |
| クール | すぐに読める | 30日 | ↓ | ↓ |
| コールド | すぐに読める | 90日 | ↓ | ↓ |
| アーカイブ | リハイドレートするまで読めない | 180日 | 安い | 高い |

アーカイブのBlobを読むには、ホットなどのオンラインの層に戻す(リハイドレートする)必要があり、標準の優先度では最大15時間かかります。ここでは行いません。監査などで急に読む可能性があるデータを、180日でアーカイブに移してよいかは、この時間をもとに決めます。

## ユーザー委任SASでの共有

### 11. 読み取りだけの期限付きSASを発行する

ユーザー委任SASは、アカウントキーではなく、Microsoft Entra IDの認証で取得したユーザー委任キーで署名します。そのため、共有キー認証を無効にしたStorage Accountでも使えます。期限は最長7日です。

会計事務所に渡す想定で、報告書1つの読み取りだけを30分間許可します。期限の計算は、Cloud ShellやLinuxのGNU版`date`を前提にしています。macOSの`date`では`-d`が失敗するので、`||`の後ろの書き方に切り替わります。

```bash
# 今から指定した分数の後の時刻(UTC): utc_after <分>
utc_after() {
  date -u -d "+$1 min" '+%Y-%m-%dT%H:%MZ' 2>/dev/null ||  # GNU(Cloud Shell、Linux、WSL)
    date -u -v "+${1}M" '+%Y-%m-%dT%H:%MZ'                # BSD(macOS)
}
sas() {
  az storage blob generate-sas --account-name "$SA" -c "$DOCS" -n "$REPORT" \
    --permissions r --expiry "$(utc_after "$1")" --https-only \
    --auth-mode login --as-user -o tsv
}
URL="https://$SA.blob.core.windows.net/$DOCS/$REPORT"
SAS=$(sas 30)
echo "$SAS" | tr '&' '\n' | grep -E '^(sp|se|spr|sr|ske)='
```

**期待結果**: 次の項目が表示される(順番は変わることがある)。

| 項目 | 値 | 意味 |
|---|---|---|
| `sp` | `r` | 読み取りだけを許可する |
| `se` | 30分後の時刻(UTC) | SASの期限 |
| `spr` | `https` | HTTPSだけを許可する |
| `sr` | `b` | 対象はBlob 1つ |
| `ske` | 時刻(UTC) | ユーザー委任キーの期限。この項目があればユーザー委任SAS |

SASを付けて読み取ります。`curl`はAzureにサインインしていないので、会計事務所の立場での確認になります。

```bash
curl -sS -w '\nHTTP %{http_code}\n' "$URL?$SAS"
```

**期待結果**: `2026-12,sales,1200000`と`HTTP 200`が表示される。

SASのURLは、知っている人なら誰でも使えます。パスワードと同じように扱い、チャットの履歴や手順書に残さないでください。

### 12. 権限不足で拒否されることを確かめる

同じSASで、上書きを試します。

```bash
curl -sS -w '\nHTTP %{http_code}\n' -X PUT -H 'x-ms-blob-type: BlockBlob' \
  --data 'tampered' "$URL?$SAS"
get "$REPORT"
```

**期待結果**: `HTTP 403`になり、応答のXMLに`AuthorizationPermissionMismatch`と表示される。報告書の内容は変わらない。自分が`Storage Blob Data Owner`を持っていても、SASでできるのは`sp`に書いた操作だけになる。

ユーザー委任SASで実際に許可されるのは、発行した人のロールと、SASに書いた権限の**両方**にある操作です。SASで自分の権限を超えることはできません。

### 13. 期限切れで拒否されることを確かめる

2分後に切れるSASを発行し、すぐに使います。

```bash
SHORT_SAS=$(sas 2)
curl -s -o /dev/null -w 'HTTP %{http_code}\n' "$URL?$SHORT_SAS"
```

**期待結果**: `HTTP 200`と表示される。秒を切り捨てるので、実際に使えるのは1〜2分になる。

期限が過ぎるまで待ち、同じURLを使います。

```bash
sleep 150
curl -sS -w '\nHTTP %{http_code}\n' "$URL?$SHORT_SAS"
```

**期待結果**: `HTTP 403`になり、応答のXMLに`AuthenticationFailed`と、署名の有効期間が正しくないという説明が表示される。

2つの403は、エラーコードで見分けます。

| エラーコード | 意味 | 見る場所 |
|---|---|---|
| `AuthenticationFailed` | SASそのものが無効。期限切れ、URLの欠け、署名の不一致など | `se`の時刻、URL全体 |
| `AuthorizationPermissionMismatch` | SASは有効だが、その操作の権限がない | `sp`の値、発行した人のロール |

### 14. 期限の前に失効させる

SASのURLを誤った相手に送ったときは、ユーザー委任キーを取り消します。このStorage Accountのユーザー委任SASが、まとめて無効になります。

手順11のSASは30分で切れるため、そのまま使うと失効と期限切れを区別できません。先に60分のSASを発行し直し、使えることを確かめます。

```bash
SAS=$(sas 60)
echo "$SAS" | tr '&' '\n' | grep '^se='
curl -s -o /dev/null -w 'HTTP %{http_code}\n' "$URL?$SAS"
```

**期待結果**: `se`に60分後の時刻(UTC)が表示され、`HTTP 200`になる。

ユーザー委任キーを取り消し、同じURLを使います。

```bash
az storage account revoke-delegation-keys -g "$RG" -n "$SA"
date -u
curl -s -o /dev/null -w 'HTTP %{http_code}\n' "$URL?$SAS"
```

**期待結果**: しばらくすると`HTTP 403`になる。ユーザー委任キーはキャッシュされるため、直後は`HTTP 200`のことがある。そのときは数分おいて、`date`と`curl`の行だけを再実行する。`date`の時刻が`se`より前なのに403になれば、期限切れではなく失効が原因だとわかる。

取り消しにも時間がかかるので、最初から期限を短くしておくことが一番の対策になります。

## 確認問題

AZ-104の出題形式に合わせた自作の問題です。答えは1つです。

### 問1

バージョニングとBlobの論理削除が有効なStorage Accountで、ユーザーがBlobを削除しました。元の名前で読めるようにするには、どうしますか。

- A. `az storage blob undelete`だけを実行する
- B. 最も新しい過去のバージョンを、元のBlobの名前にコピーする
- C. `az storage container restore`を実行する
- D. アーカイブからリハイドレートする

<details>
<summary>正解と解説</summary>

**正解: B**

- B: 削除すると、現在のバージョンが過去のバージョンになる。コピーで昇格すると元に戻る。
- A(誤り): 論理削除されたバージョンは戻すが、現在のバージョンは作らない。
- C(誤り): コンテナーごと削除したときの操作。
- D(誤り): アクセス層の話で、削除とは関係しない。

</details>

### 問2

共有キー認証を無効にしたStorage AccountのBlobを、社外の相手に1時間だけ見せます。何を使いますか。

- A. アカウントキーで署名したサービスSAS
- B. アカウントSAS
- C. ユーザー委任SAS
- D. コンテナーの匿名アクセス

<details>
<summary>正解と解説</summary>

**正解: C**

- C: Microsoft Entra IDの認証で取得したキーで署名するので、共有キー認証が無効でも使える。
- A、B(誤り): アカウントキーで署名するため、共有キー認証を無効にすると使えない。
- D(誤り): 期限を付けられず、URLを知る全員に公開される。

</details>

### 問3

ライフサイクル管理のルールを追加して1時間たちましたが、条件を満たすBlobのアクセス層が変わりません。まず何をしますか。

- A. Storage Accountを作り直す
- B. ルールの条件と対象を確かめ、最初の実行まで最大24時間待つ
- C. 共有キー認証を有効にする
- D. 論理削除を無効にする

<details>
<summary>正解と解説</summary>

**正解: B**

- B: ルールは追加してもすぐには実行されない。待つ間に`prefixMatch`と日数を確かめる。
- A、C、D(誤り): ルールが実行される時期には関係しない。

</details>

### 問4

法令で7年間の保存が必要で、ふだんは読まないデータがあります。監査で求められたら、1時間以内に読める必要があります。保存の料金を最も抑えられるアクセス層はどれですか。

- A. ホット
- B. クール
- C. コールド
- D. アーカイブ

<details>
<summary>正解と解説</summary>

**正解: C**

- C: オンラインの層の中で保存の料金が最も安く、すぐに読める。
- A、B(誤り): すぐに読めるが、保存の料金はコールドより高い。
- D(誤り): 保存の料金は最も安いが、標準の優先度のリハイドレートに最大15時間かかる。高い優先度でも、1時間以内に終わる保証はない。

</details>

### 問5

サブスクリプションの`所有者`が、`--auth-mode login`を付けてBlobをダウンロードすると、権限のエラーになりました。なぜですか。

- A. `所有者`には、Blobのデータを読む権限が含まれない
- B. Blobはポータルからしか読めない
- C. TLSのバージョンが古い
- D. バージョニングが有効になっている

<details>
<summary>正解と解説</summary>

**正解: A**

- A: `所有者`はリソースの管理のロール。データには`Storage Blob Data Reader`などのロールが必要になる。
- B(誤り): CLIやREST APIでも読める。
- C(誤り): TLSが古い場合は、権限ではなくTLSのバージョンのエラーになる。
- D(誤り): バージョニングは読み取りの権限に影響しない。

</details>

## トラブルシュート

| 症状 | 原因と対処 |
|---|---|
| デプロイが`AuthorizationFailed`で失敗し、`roleAssignments/write`と表示される | ロールを割り当てる権限がない。[必要なRBACロール](#必要なrbacロール)を確かめる |
| デプロイが`PrincipalNotFound`で失敗する | `LEARNER_ID`が空か、種類が違う。`echo "$LEARNER_ID"`で確かめる。サービスプリンシパルなら`learnerPrincipalType=ServicePrincipal`を足す |
| `az ad signed-in-user show`が失敗する | サービスプリンシパルでサインインしているか、ディレクトリを読む権限がない。ポータルの[Microsoft Entra ID] > [ユーザー]で自分のオブジェクトIDを調べ、`LEARNER_ID`に入れる |
| デプロイがポリシー違反(`RequestDisallowedByPolicy`)で失敗する | 組織のAzure Policyで、リージョンやパブリックアクセスが制限されている。検証用のサブスクリプションを使う |
| Blobの操作が`AuthorizationPermissionMismatch`や、必要な権限がないという表示で失敗する | ロールの反映を最大10分ほど待つ。続くときは`az role assignment list --scope "$(az storage account show -g "$RG" -n "$SA" --query id -o tsv)" -o table`で、`Storage Blob Data Owner`があるか確かめる |
| `KeyBasedAuthenticationNotPermitted`と表示される | `--auth-mode login`が抜けている。手順4の確認では、このエラーが正しい結果 |
| 変数や関数が見つからない、URLが`https://.blob...`になる | セッションが切れている。手順3からやり直す |
| `promote`が失敗する、または内容が変わらない | バージョンIDが空になっていないか、`echo`で確かめる。`コピーが完了していません`と表示され、状態が`pending`なら、`az storage blob show --account-name "$SA" -c "$DOCS" -n <Blob名> --auth-mode login --query properties.copy`で`success`になるのを待ってから`get`を実行する |
| コンテナーの復元が`ContainerBeingDeleted`などの409で失敗する | 削除の処理が終わっていない。30秒ほど待って再実行する |
| コンテナーの復元が`ContainerAlreadyExists`で失敗する | 同じ名前のコンテナーを作り直している。中身を確かめてから、新しいほうを削除して復元する |
| SASでの読み取りが、発行した直後から`AuthenticationFailed`になる | PCの時計がずれているか、URLの一部が欠けている。`date -u`で時刻を確かめ、URLを引用符で囲む |
| SASの発行が失敗する | `--as-user`には`--auth-mode login`と`--expiry`が必要。期限が7日を超えていないか、ロールが反映されているかも確かめる |
| ライフサイクル管理でBlobが移らない | すぐには実行されない。手順9を見て、24時間以上待つ。条件の日数と`prefixMatch`も確かめる |

## 削除

使い終わったら、必ず削除します。すべてのリソースが1つのリソースグループに入っています。過去のバージョン、論理削除されたデータ、アーカイブのBlobが残っていても、先に消す必要はありません。

[cleanup.sh](cleanup.sh)は、リソースグループのタグと中身を表示し、名前の入力を求めてから削除します。

```bash
RG=rg-lab-az104-blob-protection
bash cleanup.sh "$RG"
```

**期待結果**: `削除が完了しました`と表示される。数分かかることがある。

スクリプトを使わないときは、対象を確かめてから削除します。このハンズオンで作ったもの以外が表示されたら、削除を実行しないでください。

```bash
RG=rg-lab-az104-blob-protection
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
az group delete -n "$RG" --yes
az group exists -n "$RG"
```

**期待結果**: 最後に`false`と表示される。Storage Accountのスコープのロールの割り当ても、一緒に消える。

削除が失敗したときは、削除ロックが付いていないかを確かめます。ロックを外してから、もう一度削除します。

```bash
az lock list -g "$RG" -o table
```

最後に、手元の一時ファイルを消し、SASの入った変数を消します。

```bash
[ -n "${WORK:-}" ] && rm -rf "$WORK"
unset SAS SHORT_SAS
```

## 参考

- [AZ-104の学習ガイド](https://learn.microsoft.com/credentials/certifications/resources/study-guides/az-104)
- [Blobのバージョン管理](https://learn.microsoft.com/azure/storage/blobs/versioning-overview)
- [論理的に削除されたBlobの管理と復元](https://learn.microsoft.com/azure/storage/blobs/soft-delete-blob-manage)
- [コンテナーの論理的な削除](https://learn.microsoft.com/azure/storage/blobs/soft-delete-container-overview)
- [ライフサイクル管理の概要](https://learn.microsoft.com/azure/storage/blobs/lifecycle-management-overview)
- [Blobデータのアクセス層](https://learn.microsoft.com/azure/storage/blobs/access-tiers-overview)
- [Azure CLIでユーザー委任SASを作成する](https://learn.microsoft.com/azure/storage/blobs/storage-blob-user-delegation-sas-create-cli)
- [Delete Blob(REST API)](https://learn.microsoft.com/rest/api/storageservices/delete-blob)
