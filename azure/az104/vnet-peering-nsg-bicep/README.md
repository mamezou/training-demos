# vnet-peering-nsg-bicep

2つの仮想ネットワーク(VNet)を2つの拠点に見立ててピアリングでつなぎ、ネットワークセキュリティグループ(NSG)とユーザー定義ルート(UDR)で通信を必要なものだけに絞る構成を、Bicepで作るハンズオンです。動くことを確かめたあと、NSGの規則を外す、UDRを足すという2つの変更をわざと行い、**通信できない原因がNSGなのかルートなのかを切り分ける**練習をします。

教材・検証用の構成です。監視・冗長化・ファイアウォールなどを省いているため、本番環境には使わないでください。

> このハンズオンのテンプレートと手順は、2026年12月時点の公式ドキュメントをもとに作成しました。**Azureへの実際のデプロイは行っていません。** 手順中の出力例は想定する表示、待ち時間は見積もりで、実際と異なることがあります。講義で使う前に、[実機での確認状況](#実機での確認状況)の項目を一度通して確かめてください。

所要時間の目安は60分です。

## 学習目標

- VNetピアリングを両方向に作り、状態が`Connected`になることを確かめる
- NSGの既定の規則`AllowVnetInBound`が、ピアリング先のVNetからの受信も許可することを説明する
- UDRがピアリングのルートより優先される条件を説明する
- Network WatcherのIPフロー検証と次ホップを使い分けて、通信できない原因を切り分ける

## 構成

```mermaid
flowchart LR
  user["受講者<br>Cloud Shell・手元のPC"]
  subgraph rg["リソースグループ rg-lab-az104-vnet-peering"]
    subgraph a["拠点A VNet 10.10.0.0/16"]
      subgraph app["snet-app 10.10.1.0/24"]
        vma["vm-site-a<br>10.10.1.4"]
      end
      rt["ルートテーブル<br>10.20.2.0/24 → None"]
    end
    subgraph b["拠点B VNet 10.20.0.0/16"]
      subgraph web["snet-web 10.20.1.0/24"]
        vmb["vm-site-b<br>10.20.1.4"]
      end
      mgmt["snet-mgmt 10.20.2.0/24<br>VMなし"]
    end
  end
  user -. "① Run Command" .-> vma
  vma -- "② HTTP 80 は許可" --> vmb
  vma -. "③ SSH 22 はNSGで拒否" .-x vmb
  vma -- "④ 管理用サブネット宛て" --> rt
  rt -. "⑤ UDRで破棄" .-x mgmt
```

詳しい図は[architecture.drawio](architecture.drawio)([draw.io](https://app.diagrams.net/)で開く)。

| 要素 | 内容 |
|---|---|
| 拠点AのVNet | `vnet-lab-az104-site-a`(10.10.0.0/16)。`snet-app`にVMを置く |
| 拠点BのVNet | `vnet-lab-az104-site-b`(10.20.0.0/16)。VMを置く`snet-web`と、拠点Aから届かせない`snet-mgmt`に分ける |
| ピアリング | `peer-a-to-b`と`peer-b-to-a`。片方向ずつのリソースで、両側に作る。転送された通信とゲートウェイの共有は許可しない |
| 拠点AのNSG | `nsg-lab-az104-site-a`。`Deny-VNet-InBound`で、拠点Bから始まる通信を拒否する |
| 拠点BのNSG | `nsg-lab-az104-site-b`。`Allow-HTTP-From-Site-A`で`snet-app`からのTCP 80だけを許可し、`Deny-VNet-InBound`で残りを拒否する |
| ルートテーブル | `rt-lab-az104-site-a`。`snet-app`に関連付ける。`drop-site-b-mgmt`で10.20.2.0/24宛てを破棄する |
| 検証用VM | `vm-site-a`と`vm-site-b`(Ubuntu 24.04、`Standard_B2ats_v2`)。`vm-site-b`は[cloud-init.yaml](cloud-init.yaml)でWebサーバーを起動する |
| パブリックIP | `pip-lab-az104-site-a`。`vm-site-a`から外への送信にだけ使う。`vm-site-b`には付けない |

VMにはSSHでログインせず、`vm-site-a`でRun Commandを使ってスクリプトを実行する。Run Commandは、結果を返すためにVMからAzureのパブリックIPへの443の送信が必要になる([Run Commandの制限](https://learn.microsoft.com/azure/virtual-machines/linux/run-command))。そのため`vm-site-a`にだけパブリックIPを付けている。インターネットからの受信は、NSGの既定の規則で拒否される。

サブネットは`defaultOutboundAccess: false`(プライベートサブネット)にしている。これで無効になるのは、Azureが暗黙に割り当てるIPアドレスでの送信だけになる。NICに直接付けたStandardのパブリックIPは、NAT Gatewayやロードバランサーの送信規則と並ぶ「明示的な送信方法」なので、`vm-site-a`はNAT Gatewayがなくても443を送信できる([既定の送信アクセス](https://learn.microsoft.com/azure/virtual-network/ip-services/default-outbound-access))。パブリックIPのない`vm-site-b`は、インターネットへ送信できない。

NSGはステートフルなので、拠点AからBへの通信を許可すれば、その応答は拠点AのNSGの拒否の規則に関係なく戻ってくる。

## 前提

- Azureサブスクリプション(従量課金)
- サブスクリプションの`共同作成者`以上の権限
- **Azure Cloud Shell(Bash)**、または以下が入った手元のPC
  - Azure CLIとBicep(`az bicep install`で入る)
  - Git
  - OpenSSH(`ssh-keygen`)

### 課金の目安

作成している間、次の料金がかかる。合計は1時間あたり約0.034ドル、1日つけたままにすると約0.81ドルになる。2026年12月時点の目安で、東日本リージョンの価格(USD)を使った。VMの単価は**従量課金(オンデマンド)のLinuxの価格で、スポット価格ではない**。テンプレートもスポットVMを使わない。単価はリージョンや時期で変わるので、実際の料金は[料金計算ツール](https://azure.microsoft.com/pricing/calculator/)で確かめる。

| リソース | 単価 | 数 |
|---|---|---|
| VM `Standard_B2ats_v2`(Linux) | 0.0123ドル/時間 | 2台 |
| Standard 静的パブリックIP | 0.005ドル/時間 | 1 |
| OSディスク Standard HDD S4(32 GiBの枠) | 1.536ドル/月 | 2本 |
| VNetピアリング(同じリージョン) | 送信・受信それぞれ約0.01ドル/GB | この演習の通信量ではほぼ0ドル |
| VNet、NSG、ルートテーブル | 無料 | - |

内訳は、VM 0.0123 × 2 + パブリックIP 0.005 + ディスク 1.536 × 2 ÷ 730時間 ≒ 0.034ドル/時間になる。

OSディスクは、Ubuntuのイメージの既定の30 GiBで作られる。マネージドディスクは、確保したサイズを一段上の枠に切り上げて課金されるので、32 GiBのS4の料金になる([ディスクの課金](https://learn.microsoft.com/azure/virtual-machines/disks-understand-billing))。Standard HDDでは、このほかに読み書きの回数に応じた料金が少しかかる。上の合計には含めていない。

VMを停止しても、パブリックIPとディスクの料金はかかる。終わったら[削除](#削除)まで行う。

異なるリージョンのVNetをつなぐグローバルピアリングは、同じリージョンの場合より単価が高い。

## 手順

以降のコマンドは、すべて同じターミナルで実行する。途中でCloud Shellが切断されたら、手順3の変数と関数の設定からやり直す。

### 1. クローンしてログインする

```bash
git clone https://github.com/mamezou/training-demos.git
cd training-demos/azure/az104/vnet-peering-nsg-bicep
```

手元のPCで実行するときだけ、サインインする(Azure Cloud Shellでは不要)。

```bash
az login
az account set --subscription "<使うサブスクリプションのIDまたは名前>"
```

### 2. デプロイする

専用のリソースグループを新しく作る。最後にリソースグループごと削除するので、既存のものは使わない。

```bash
RG=rg-lab-az104-vnet-peering
az group create -n "$RG" -l japaneast
```

VMに登録するSSH公開鍵を作る。パスワード認証を無効にしたLinux VMの作成には公開鍵が必要だが、このハンズオンではログインしないので、秘密鍵は要らない。一時ディレクトリで鍵を作り、公開鍵だけを取り出して、秘密鍵はその場で捨てる。

```bash
(
  KEY_DIR=$(mktemp -d) || exit 1
  trap 'rm -rf "$KEY_DIR"' EXIT
  ssh-keygen -q -t rsa -b 4096 -N "" -C az104-lab -f "$KEY_DIR/key" &&
    cp "$KEY_DIR/key.pub" lab_ssh_key.pub
)
ssh-keygen -l -f lab_ssh_key.pub
```

最後のコマンドで公開鍵の指紋が表示されれば、できている。`( )`の中が終わると、`ssh-keygen`が失敗したときも含めて、秘密鍵は一時ディレクトリごと削除される。以降の手順を途中でやめても、手元に残るのは公開鍵だけになる。ただし、この処理の最中にターミナルが強制終了されると、パスフレーズのない秘密鍵が一時ディレクトリに残ることがある。そのときは残ったディレクトリを削除し、公開鍵を作り直してからデプロイする。

Bicepの構文を確かめてから、デプロイする。

```bash
az bicep build --file main.bicep --stdout > /dev/null && echo OK
az deployment group create -g "$RG" -n main \
  --template-file main.bicep \
  --parameters sshPublicKey="$(cat lab_ssh_key.pub)"
```

完了まで数分を見込む。成功すると`"provisioningState": "Succeeded"`と表示される。

### 3. ピアリングの状態を確かめる

以降の手順で使う値を変数に入れ、接続を確かめる関数を定義する。

```bash
RG=rg-lab-az104-vnet-peering
output() { az deployment group show -g "$RG" -n main --query "properties.outputs.$1.value" -o tsv; }
VNET_A=$(output siteAVnetName)
VNET_B=$(output siteBVnetName)
NSG_B=$(output siteBNsgName)
RT=$(output routeTableName)
VM_A=$(output siteAVmName)
VM_B=$(output siteBVmName)
NIC_A=$(output siteANicName)
IP_A=$(output siteAVmIp)
IP_B=$(output siteBVmIp)

# vm-site-aの中で、vm-site-bの80番と22番への接続を試す
verify() {
  az vm run-command invoke -g "$RG" -n "$VM_A" --command-id RunShellScript \
    --scripts @verify.sh --parameters "$IP_B" --query "value[0].message" -o tsv
}

# IPフロー検証: vm-site-bのNSGが、vm-site-aからの受信を許可するかを調べる。引数はポート番号
flow() {
  az network watcher test-ip-flow -g "$RG" --vm "$VM_B" --direction Inbound --protocol TCP \
    --local "$IP_B:$1" --remote "$IP_A:50000" -o table
}

# 次ホップ: vm-site-aから出た通信がどこへ送られるかを調べる。引数は宛先のIPアドレス
hop() {
  az network watcher show-next-hop -g "$RG" --vm "$VM_A" \
    --source-ip "$IP_A" --dest-ip "$1" --query nextHopType -o tsv
}

echo "$VNET_A $VNET_B $NSG_B $RT $VM_A $VM_B $NIC_A $IP_A $IP_B"
```

両側のピアリングが`Connected`であることを確かめる。

```bash
az network vnet peering list -g "$RG" --vnet-name "$VNET_A" \
  --query "[].{name:name, state:peeringState}" -o table
az network vnet peering list -g "$RG" --vnet-name "$VNET_B" \
  --query "[].{name:name, state:peeringState}" -o table
```

片側だけを作った状態では`Initiated`になり、通信できない。相手の側にも作ると、両方が`Connected`になる。

### 4. 許可した通信だけが通ることを確かめる

```bash
verify
```

結果が返るまで1分ほどを見込む。80番に接続でき、22番が応答なしになれば成功している。想定する表示は次のとおり。

```text
接続元: vm-site-a / 接続先: 10.20.1.4
HTTP 80: 接続できた (hello from vm-site-b)
SSH 22: 応答なし (途中で破棄された)
```

接続先は`vm-site-b`のプライベートIPで、パブリックIPもVPNも使っていない。

NSGの判定を、IPフロー検証で確かめる。

```bash
flow 80
flow 22
```

80番は`Allow`で規則名に`Allow-HTTP-From-Site-A`、22番は`Deny`で規則名に`Deny-VNet-InBound`が表示される。IPフロー検証は、VMの中で通信を起こさずに、どの規則で決まったかを教えてくれる。

### 5. ルートを確かめる

`vm-site-a`のNICで有効なルートを表示する。

```bash
az network nic show-effective-route-table -g "$RG" -n "$NIC_A" \
  --query "value[].{source:source, state:state, prefix:addressPrefix[0], nextHop:nextHopType}" -o table
```

一覧の中に、次の3つがあることを確かめる。

| 送信元 | プレフィックス | 次ホップ | 意味 |
|---|---|---|---|
| `Default` | 10.10.0.0/16 | `VnetLocal` | 自分のVNetの中 |
| `Default` | 10.20.0.0/16 | `VNetPeering` | ピアリングでAzureが自動で追加したルート |
| `User` | 10.20.2.0/24 | `None` | ルートテーブルの`drop-site-b-mgmt` |

ピアリングの次ホップの表記は、コマンドやバージョンによって`VNetPeering`や`VirtualNetworkPeering`のように違うことがある。表記が違っても、10.20.0.0/16の次ホップがピアリングを表していればよい。

次ホップを、Webサーバー宛てと、管理用サブネット宛てで比べる。

```bash
hop "$IP_B"
hop 10.20.2.4
```

1つ目は`VirtualNetworkPeering`、2つ目は`None`になる。Azureは、宛先に一致するルートのうち**プレフィックスが最も長いもの**を選ぶ。10.20.2.4には/16と/24の両方が一致するので、/24の`None`が選ばれ、パケットは`vm-site-a`を出たところで破棄される。10.20.2.4にVMはないが、次ホップはルートだけを見て判定するので確かめられる。

### 6. 実験1: NSGの拒否の規則を外す

拠点BのNSGから`Deny-VNet-InBound`を削除する。22番を許可する規則は**追加しない**。

```bash
az network nsg rule delete -g "$RG" --nsg-name "$NSG_B" -n Deny-VNet-InBound
```

1分ほど待ってから確かめる。

```bash
verify
flow 22
```

```text
接続元: vm-site-a / 接続先: 10.20.1.4
HTTP 80: 接続できた (hello from vm-site-b)
SSH 22: 接続できた
```

許可していないはずの22番につながり、IPフロー検証の規則名は`AllowVnetInBound`に変わる。この既定の規則は、送信元がサービスタグ`VirtualNetwork`の通信を許可する。`VirtualNetwork`には、自分のVNetだけでなく**ピアリング先のVNetのアドレス空間も含まれる**。ピアリングした拠点からの通信を絞るには、明示的な拒否の規則が必要になる。

規則を戻す。

```bash
az network nsg rule create -g "$RG" --nsg-name "$NSG_B" -n Deny-VNet-InBound \
  --priority 4000 --direction Inbound --access Deny --protocol '*' \
  --source-address-prefixes VirtualNetwork --source-port-ranges '*' \
  --destination-address-prefixes '*' --destination-port-ranges '*' -o none
```

1分ほど待って`verify`を実行し、22番が`応答なし`に戻ったことを確かめてから次へ進む。

### 7. 実験2: UDRでWebサーバー宛てを破棄する

NSGは変えずに、`snet-web`宛てを破棄するルートを足す。

```bash
az network route-table route create -g "$RG" --route-table-name "$RT" -n drop-site-b-web \
  --address-prefix 10.20.1.0/24 --next-hop-type None -o none
```

1分ほど待ってから確かめる。

```bash
verify
flow 80
hop "$IP_B"
```

```text
接続元: vm-site-a / 接続先: 10.20.1.4
HTTP 80: 応答なし (途中で破棄された)
SSH 22: 応答なし (途中で破棄された)
```

HTTPもつながらなくなったが、IPフロー検証の80番は`Allow`のままで、ピアリングも`Connected`のまま変わらない。変わったのは次ホップで、`None`になる。VMの中から見た症状は、NSGで拒否されたときと同じ「応答なし」なので、症状だけでは区別できない。

| 道具 | 調べるもの | 実験1の前の22番 | 実験2の80番 |
|---|---|---|---|
| IPフロー検証(`flow`) | NSGの規則 | `Deny` ← 原因 | `Allow` |
| 次ホップ(`hop`) | ルート | `VirtualNetworkPeering` | `None` ← 原因 |

足したルートを削除して、復旧する。

```bash
az network route-table route delete -g "$RG" --route-table-name "$RT" -n drop-site-b-web
```

1分ほど待って`verify`を実行し、手順4と同じ結果に戻ることを確かめる。

## 理解度確認

<details>
<summary>問1. VNet AとB、BとCをピアリングしました。AのVMからCのVMへ通信できますか。</summary>

できない。ピアリングは推移的ではないため、AとCを直接ピアリングするか、Bに中継役を置く。中継には次の設定が必要になる。

- AとCのサブネットに、相手のVNet宛ての次ホップを中継役のプライベートIPにするUDRを付ける(行きと戻りの両方)
- AとCの側のピアリングで「転送されたトラフィックを許可する」を有効にする。Bから届く通信の送信元が、B以外のVNetになるため
- 中継役がVMのネットワーク仮想アプライアンス(NVA)なら、**NICのIP転送(IP forwarding)を有効にし**、ゲストOSでも転送を有効にする。NICのIP転送が無効だと、Azureは自分宛てでない通信をそのNICに通さない

中継役がAzure Firewallなら、IP転送の設定は要らない。どちらの場合も、中継役とNSGの規則で通信を許可しておく。

</details>

<details>
<summary>問2. 10.10.0.0/16のVNetと、10.10.128.0/17のVNetをピアリングできますか。</summary>

できない。アドレス空間が重なっているVNetはピアリングできない。どちらかのアドレス空間を変える必要がある。

</details>

<details>
<summary>問3. 10.20.0.0/16のピアリングのルートがあるサブネットに、同じ10.20.0.0/16を<code>None</code>に向けるUDRを足しました。どちらが使われますか。</summary>

UDRが使われる。プレフィックスの長さが同じときは、ユーザー定義ルート、BGPのルート、システムルートの順に優先される。

</details>

## うまくいかないとき

| 症状 | 原因と対処 |
|---|---|
| デプロイが`SkuNotAvailable`やクォータの超過で失敗する | `az vm list-skus -l japaneast --size Standard_B2 -o table`で制限のないv2世代のサイズを探し、手順2のデプロイの`--parameters`に`vmSize=Standard_B2ts_v2`や`vmSize=Standard_B2s_v2`を追加する(`--parameters sshPublicKey="$(cat lab_ssh_key.pub)" vmSize=Standard_B2ts_v2`のように、値を空白で区切って並べる) |
| 再デプロイが、`linuxConfiguration.ssh.publicKeys`を変更できないというエラーになる | 作成済みのVMの公開鍵は変更できない。公開鍵を作り直したときは、[削除](#削除)してから手順2をやり直す |
| ピアリングの状態が`Initiated`になる | 片側しか作られていない。手順3の2つのコマンドで、ない側を確かめる |
| ピアリングの状態が`Disconnected`になる | 片側が削除された。残った側も削除してから、両側を作り直す |
| 手順4で80番が`接続を拒否された`になる | VMには届いているが、Webサーバーがまだ起動していない。デプロイの直後なら2〜3分待つ |
| 手順4で80番が`応答なし`になる | `flow 80`が`Deny`ならNSG、`hop "$IP_B"`が`None`ならルートを直す。どちらも正常なら、ピアリングの状態と`vm-site-b`が起動中であることを確かめる |
| 実験で変更したのに結果が変わらない | NSGやルートの反映に時間がかかっている。1〜2分待って再実行する |
| `flow`や`hop`が、Network Watcherが有効でないというエラーになる | 自動の有効化を止めているサブスクリプションの可能性がある。管理者に確認したうえで、`az network watcher configure -g NetworkWatcherRG -l japaneast --enabled true`で有効にする(`NetworkWatcherRG`がなければ先に作る) |
| `verify`の結果が返らない | VMの起動直後か、`vm-site-a`から443の送信ができない。数分待ち、`vm-site-a`が起動中であることとパブリックIPが付いていることを確かめる |
| `verify.sh`が見つからないというエラーになる | 手順1で移動したディレクトリで実行する |

## 削除

使い終わったら、必ず削除する。すべてのリソースが1つのリソースグループに入っているので、リソースグループごと削除する。ピアリングやルートテーブルの関連付けを先に外す必要はない。

まず、削除する対象を確かめる。このハンズオンで作ったもの以外が表示されたら、削除を実行しない。

```bash
RG=rg-lab-az104-vnet-peering
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
```

削除する。5〜10分ほどを見込む。終わるまでコマンドは戻らない。

```bash
az group delete -n "$RG" --yes
```

残っていないことを確かめる。`false`と表示されれば、VM・ディスク・パブリックIP・VNetを含むすべてのリソースが削除されている。

```bash
az group exists -n "$RG"
```

`true`と表示されたときや、削除が失敗したときは、何が残っているかと、削除ロックが付いていないかを確かめる。

```bash
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
az lock list -g "$RG" -o table
```

ロックがあれば外してから、`az group delete -n "$RG" --yes`をもう一度実行する。特に、VMのディスク(`Microsoft.Compute/disks`)とパブリックIP(`Microsoft.Network/publicIPAddresses`)は、残っていると課金が続く。

最後に、手元の公開鍵を削除する。

```bash
rm -f lab_ssh_key.pub
```

VNetを初めて作ったサブスクリプションでは、Azureが`NetworkWatcherRG`リソースグループを自動で作ることがある。このハンズオンの削除では消えない。ほかのリージョンや既存の環境と共用されることがあるため、機械的に削除せず、消すかどうかは中身と利用状況を確かめて判断する。

## 実機での確認状況

次の項目は、Azureへデプロイしないと確かめられない。2026年12月26日の時点では、すべて未実施になっている。確かめたら、結果の列に実施日・リージョン・実際の表示や所要時間を書き、本文と違うところは本文を直す。サブスクリプションIDやパブリックIPは書かない。

| 手順 | 確かめること | 結果 |
|---|---|---|
| 2 | デプロイが成功する。所要時間 | 未実施 |
| 3 | ピアリングが両側とも`Connected`になる | 未実施 |
| 4 | Run Commandの結果が返る(`vm-site-a`から443を送信できる) | 未実施 |
| 4 | cloud-initのWebサーバーが、一般ユーザーの権限と`CAP_NET_BIND_SERVICE`で80番を使える | 未実施 |
| 4 | `flow`が、80番は`Allow-HTTP-From-Site-A`、22番は`Deny-VNet-InBound`を示す | 未実施 |
| 5 | 有効なルートと次ホップの表記 | 未実施 |
| 6 | 規則を外すと22番につながり、戻すと応答なしになる。反映までの時間 | 未実施 |
| 7 | ルートを足すと80番が応答なしになり、消すと復旧する。反映までの時間 | 未実施 |
| 削除 | `az group exists`が`false`になる。所要時間 | 未実施 |

## 参考

- [仮想ネットワークピアリング](https://learn.microsoft.com/azure/virtual-network/virtual-network-peering-overview)
- [ネットワークセキュリティグループの概要](https://learn.microsoft.com/azure/virtual-network/network-security-groups-overview)
- [仮想ネットワークトラフィックのルーティング](https://learn.microsoft.com/azure/virtual-network/virtual-networks-udr-overview)
- [Network Watcherの次ホップの概要](https://learn.microsoft.com/azure/network-watcher/next-hop-overview)
- [Azure CLIでVMのトラフィックフィルターの問題を診断する](https://learn.microsoft.com/azure/network-watcher/diagnose-vm-network-traffic-filtering-problem-cli)
- [Virtual Networkの料金](https://azure.microsoft.com/pricing/details/virtual-network/)
