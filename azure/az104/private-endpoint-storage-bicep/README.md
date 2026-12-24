# private-endpoint-storage-bicep

Storage Accountのパブリックアクセスを無効にし、VNetの中のVMからPrivate Endpoint経由でだけBlobを読み書きできる構成を、Bicepで作るハンズオンです。接続できることを確かめたあと、Private DNS ZoneとVNetのリンクをわざと外し、**権限が同じでも名前解決が変わるだけで接続できなくなる**ことを見ます。

教材・検証用の構成です。監視・バックアップ・冗長化などを省いているため、本番環境には使わないでください。

所要時間の目安は45分です。

## 構成

```mermaid
flowchart LR
  user["受講者<br>Cloud Shell・手元のPC"]
  subgraph rg["リソースグループ rg-lab-az104-private-endpoint"]
    subgraph vnet["VNet 10.10.0.0/16"]
      subgraph client["snet-client 10.10.1.0/24"]
        vm["vm-client"]
      end
      subgraph endpoint["snet-pe 10.10.2.0/24"]
        pe["Private Endpoint<br>10.10.2.x"]
      end
    end
    dns["Private DNS Zone<br>privatelink.blob.core.windows.net"]
    st["Storage Account<br>パブリックアクセス無効"]
  end
  user -. "① Run Command" .-> vm
  vm -- "② 名前解決" --> dns
  vm -- "③ HTTPS 443" --> pe
  pe -- "④ Private Link" --> st
  user -. "⑤ パブリック経由は403" .-x st
```

詳しい図は[architecture.drawio](architecture.drawio)([draw.io](https://app.diagrams.net/)で開く)。

| 要素 | 内容 |
|---|---|
| 仮想ネットワーク | `vnet-lab-az104`(10.10.0.0/16)。VMを置く`snet-client`と、Private Endpointを置く`snet-pe`に分ける |
| Storage Account | `stlab`で始まる名前。`publicNetworkAccess`は`Disabled`。アカウントキーの認証も無効にし、Microsoft Entra IDの認証だけを使う。コンテナー`lab`を持つ |
| Private Endpoint | `pe-lab-az104-blob`。`snet-pe`のプライベートIPを1つ使い、Storage AccountのBlobサービスにつなぐ |
| Private DNS Zone | `privatelink.blob.core.windows.net`。`link-vnet`でVNetにリンクする。DNSゾーングループにより、Private EndpointのIPがAレコードに自動で登録される |
| 検証用VM | `vm-client`(Ubuntu 24.04、`Standard_B2ats_v2`)。マネージドIDに、BlobコンテナーとBlobの読み書き・削除ができる`Storage Blob Data Contributor`を、このStorage Accountのスコープだけに割り当てる |
| NSG | `nsg-lab-az104-client`。規則を追加しないので、インターネットからの受信は既定の規則で拒否される |
| パブリックIP | `pip-lab-az104-client`。VMから外への送信にだけ使う |

VMにはSSHでログインせず、AzureのRun Commandでスクリプトを実行する。Run Commandは、結果を返すためにVMからAzureのパブリックIPへの443の送信が必要になる([Run Commandの制限](https://learn.microsoft.com/azure/virtual-machines/linux/run-command))。そのため、送信の経路としてVMにパブリックIPを付けている。Blobへの通信はこのパブリックIPを使わず、Private Endpointを通る。

## 前提

- Azureサブスクリプション(従量課金)
- サインインするユーザーが、サブスクリプションの`所有者`であること。または、`共同作成者`と`ロールベースのアクセス制御管理者`の両方を持つこと(テンプレートでロールを割り当てるため、`共同作成者`だけでは失敗する)
- **Azure Cloud Shell(Bash)**、または以下が入った手元のPC
  - Azure CLIとBicep(`az bicep install`で入る)
  - Git
  - OpenSSH(`ssh-keygen`)
  - `nslookup`

### 課金の目安

作成している間、次の料金がかかる。合計は1時間あたり約0.030ドル、1日つけたままにすると約0.72ドルになる。2026年12月時点の目安で、Private EndpointとPrivate DNS Zoneは米国の公開価格、それ以外は東日本リージョンの価格(USD)を使った。実際の料金は[料金計算ツール](https://azure.microsoft.com/pricing/calculator/)で確かめる。

| リソース | 単価 | 数 |
|---|---|---|
| Private Endpoint | 0.01ドル/時間 + 処理データ 0.01ドル/GB | 1 |
| VM `Standard_B2ats_v2`(Linux) | 0.0123ドル/時間 | 1台 |
| Standard 静的パブリックIP | 0.005ドル/時間 | 1 |
| OSディスク Standard HDD S4(30 GiB) | 1.536ドル/月 | 1本 |
| Private DNS Zone | 0.50ドル/月 + クエリ 0.40ドル/100万件 | 1 |
| Storage Account(数十バイトのBlob 1個) | ほぼ0ドル | 1 |

VMを停止しても、Private Endpoint・パブリックIP・ディスクの料金はかかる。終わったら[削除](#削除)まで行う。

## 手順

以降のコマンドは、すべて同じターミナルで実行する。途中でCloud Shellが切断されたら、手順3の変数の設定からやり直す。

### 1. クローンしてログインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/private-endpoint-storage-bicep
```

手元のPCで実行するときだけ、サインインする(Azure Cloud Shellでは不要)。

```bash
az login
az account set --subscription "<使うサブスクリプションのIDまたは名前>"
```

### 2. デプロイする

専用のリソースグループを新しく作る。最後にリソースグループごと削除するので、既存のものは使わない。

```bash
RG=rg-lab-az104-private-endpoint
az group create -n "$RG" -l japaneast
```

VMに登録するSSH鍵を作る。ログインには使わないが、パスワード認証を無効にしたLinux VMの作成に公開鍵が必要になる。

```bash
ssh-keygen -t rsa -b 4096 -f ./lab_ssh_key -N ""
```

Bicepの構文を確かめてから、デプロイする。

```bash
az bicep build --file main.bicep --stdout > /dev/null && echo OK
az deployment group create -g "$RG" -n main \
  --template-file main.bicep \
  --parameters sshPublicKey="$(cat lab_ssh_key.pub)"
```

数分で完了し、`"provisioningState": "Succeeded"`と表示される。

### 3. 作られたものを確かめる

以降の手順で使う値を変数に入れる。

```bash
RG=rg-lab-az104-private-endpoint
output() { az deployment group show -g "$RG" -n main --query "properties.outputs.$1.value" -o tsv; }
SA=$(output storageAccountName)
PE=$(output privateEndpointName)
ZONE=$(output privateDnsZoneName)
VNET=$(output vnetName)
VM=$(output vmName)
echo "$SA $PE $ZONE $VNET $VM"
```

Storage Accountのパブリックアクセスが`Disabled`であること、Private Endpointの接続が`Approved`であることを確かめる。

```bash
az storage account show -g "$RG" -n "$SA" --query publicNetworkAccess -o tsv
az network private-endpoint show -g "$RG" -n "$PE" \
  --query "privateLinkServiceConnections[0].privateLinkServiceConnectionState.status" -o tsv
```

Private DNS Zoneに、Storage Accountの名前のAレコードが`10.10.2.x`で登録されていることを確かめる。自分では作っていないこのレコードは、DNSゾーングループが登録したものになる。

```bash
az network private-dns record-set a list -g "$RG" -z "$ZONE" \
  --query "[].{name:name, ip:aRecords[0].ipv4Address}" -o table
```

### 4. VNetの外から名前解決する

Cloud Shellまたは手元のPCで名前解決する。

```bash
nslookup "$SA.blob.core.windows.net"
```

`<アカウント名>.privatelink.blob.core.windows.net`への別名(CNAME)が見え、最後は**パブリックIP**になる。Private DNS ZoneはリンクしたVNetの中からしか参照されないため、外からはPrivate EndpointのIPがわからない。

### 5. VNetの中から接続する

同じ名前を、VMの中から解決して読み書きする。[verify.sh](verify.sh)は、名前解決の結果を表示し、VMのマネージドIDのトークンでBlobの書き込みと読み取りをするスクリプトになる。

```bash
az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript \
  --scripts @verify.sh --parameters "$SA" --query "value[0].message" -o tsv
```

30秒〜1分ほどで結果が返る。次のように表示されれば、プライベート接続に成功している(IPアドレスの末尾は変わることがある)。

```text
名前解決: 10.10.2.4 (プライベート IP)
書き込み: HTTP 201
読み取り: HTTP 200
内容: hello from vm-client
```

`HTTP 403 AuthorizationPermissionMismatch`と表示されたときは、ロールの割り当てがまだ反映されていない。最大10分ほど待って再実行する。**201と200になってから**次へ進む。

接続先の名前は`<アカウント名>.blob.core.windows.net`のままで、`privatelink`を付けていない。アプリの接続先を変えずにプライベート接続へ切り替えられる。

### 6. DNSのリンクを外して、接続できなくなることを確かめる

Private DNS ZoneとVNetのリンクだけを削除する。Private Endpoint・ロール・VMは変えない。

```bash
az network private-dns link vnet delete -g "$RG" -z "$ZONE" -n link-vnet --yes
```

1〜2分待ってから、手順5の`az vm run-command invoke`をもう一度実行する。

```text
名前解決: 20.x.x.x (パブリック IP)
書き込み: HTTP 403 AuthorizationFailure
読み取り: HTTP 403 AuthorizationFailure
```

VMがパブリックDNSの答えを使い、閉じてあるパブリックエンドポイントへ向かったため、拒否された。Private Endpointが正常でも、名前がプライベートIPに解決されなければ使われない。

2つの403は、エラーコードで見分けられる。

| エラーコード | 意味 | 見る場所 |
|---|---|---|
| `AuthorizationFailure` | ネットワークの制限で拒否された | 名前解決、`publicNetworkAccess`、ファイアウォール |
| `AuthorizationPermissionMismatch` | ストレージには届いたが、権限が足りない | ロールの割り当て |

### 7. リンクを戻して復旧する

```bash
az network private-dns link vnet create -g "$RG" -z "$ZONE" -n link-vnet \
  --virtual-network "$VNET" --registration-enabled false
```

1〜2分待ってから手順5のコマンドを実行し、プライベートIPと201・200に戻ることを確かめる。

## うまくいかないとき

| 症状 | 原因と対処 |
|---|---|
| デプロイが`AuthorizationFailed`で失敗し、`roleAssignments/write`と表示される | ロールを割り当てる権限がない。[前提](#前提)の権限を確かめる |
| デプロイが`SkuNotAvailable`やクォータの超過で失敗する | `az vm list-skus -l japaneast --size Standard_B2 -o table`で制限のないv2世代のサイズを探し、手順2のデプロイの`--parameters`に`vmSize=Standard_B2ts_v2`や`vmSize=Standard_B2s_v2`を追加する(`--parameters sshPublicKey="$(cat lab_ssh_key.pub)" vmSize=Standard_B2ts_v2`のように、値を空白で区切って並べる) |
| 手順5でパブリックIPになる | VNetのリンクがない、またはAレコードがない。`az network private-dns link vnet list -g "$RG" -z "$ZONE" -o table`と手順3の`record-set a list`で確かめる。変更した直後なら1〜2分待つ |
| 手順5で`名前解決: 失敗`になる | リンクはあるがAレコードがない。手順2のデプロイを再実行すると、DNSゾーングループが作り直される |
| `AuthorizationPermissionMismatch`が10分以上続く | `az role assignment list --scope "$(az storage account show -g "$RG" -n "$SA" --query id -o tsv)" -o table`で、割り当てがあるか確かめる |
| `HTTP 000`になる | HTTPSの接続ができていない。NSGに送信の拒否規則を追加していないか、手順3でPrivate Endpointが`Approved`になっているかを確かめる |
| Run Commandの結果が返らない | VMの起動直後か、VMから443の送信ができない。数分待ち、VMが起動中であることとパブリックIPが付いていることを確かめる |
| AzureポータルでBlobの一覧が開けない | パブリックアクセスを閉じているので正しい動作。ポータルの操作も、手元のブラウザーからStorage Accountに接続する |

## 削除

使い終わったら、必ず削除する。すべてのリソースが1つのリソースグループに入っているので、リソースグループごと削除する。削除の順番を考えたり、Blobを先に消したりする必要はない。

まず、削除する対象を確かめる。このハンズオンで作ったもの以外が表示されたら、削除を実行しない。

```bash
RG=rg-lab-az104-private-endpoint
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
```

削除する。5〜10分ほどかかり、終わるまでコマンドは戻らない。

```bash
az group delete -n "$RG" --yes
```

残っていないことを確かめる。`false`と表示されれば、VM・ディスク・Private Endpoint・Private DNS Zone・Storage Accountを含むすべてのリソースが削除されている。

```bash
az group exists -n "$RG"
```

`true`と表示されたときや、削除が失敗したときは、何が残っているかを確かめる。

```bash
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
az lock list -g "$RG" -o table
```

VMのディスク(`Microsoft.Compute/disks`)、Private Endpoint(`Microsoft.Network/privateEndpoints`)、Private DNS Zone(`Microsoft.Network/privateDnsZones`)などが残っていたら、削除ロックが付いていないかを確かめる。ロックを外してから、`az group delete -n "$RG" --yes`をもう一度実行する。

最後に、手元のSSH鍵を削除する。

```bash
rm -f lab_ssh_key lab_ssh_key.pub
```

VNetを初めて作ったサブスクリプションでは、Azureが`NetworkWatcherRG`リソースグループを自動で作ることがある。Network Watcher自体に料金はかからず、このハンズオンの削除では消えない。残っているかどうかと中身は、次のコマンドで確かめられる。

```bash
if [ "$(az group exists -n NetworkWatcherRG)" = "true" ]; then
  az resource list -g NetworkWatcherRG \
    --query "[].{name:name, type:type, location:location}" -o table
fi
```

`NetworkWatcherRG`は、同じサブスクリプションの他リージョンや既存環境のNetwork Watcherと共用されることがある。このハンズオンで自動作成された可能性があっても機械的に削除せず、消すかどうかは中身と利用状況を確かめて判断する。

## 参考

- [Azure Storageのプライベートエンドポイントを使用する](https://learn.microsoft.com/azure/storage/common/storage-private-endpoints)
- [AzureプライベートエンドポイントのプライベートDNSゾーンの値](https://learn.microsoft.com/azure/private-link/private-endpoint-dns)
- [プライベートエンドポイント経由の403エラーのトラブルシューティング](https://learn.microsoft.com/troubleshoot/azure/private-link/troubleshoot-403-access-denied-private-endpoint)
- [Azure Private Linkの料金](https://azure.microsoft.com/pricing/details/private-link/)
