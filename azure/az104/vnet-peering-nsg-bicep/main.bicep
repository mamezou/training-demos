// 2 つの VNet をピアリングでつなぎ、NSG とユーザー定義ルート (UDR) で通信を絞るハンズオン。
// リソースグループを先に作り、その中へデプロイする。

targetScope = 'resourceGroup'

@description('リソース名に付ける接頭辞')
@minLength(2)
@maxLength(20)
param prefix string = 'lab-az104'

@description('リージョン。既定はリソースグループと同じ')
param location string = resourceGroup().location

@description('検証用 VM のサイズ')
param vmSize string = 'Standard_B2ats_v2'

@description('検証用 VM の管理者ユーザー名')
param adminUsername string = 'azureuser'

@description('検証用 VM に登録する SSH 公開鍵。ログインには使わないが、パスワード認証を無効にすると必須')
param sshPublicKey string

// ピアリングする VNet のアドレス空間は、重なってはいけない
var siteAVnetPrefix = '10.10.0.0/16'
var siteAAppPrefix = '10.10.1.0/24'
var siteBVnetPrefix = '10.20.0.0/16'
var siteBWebPrefix = '10.20.1.0/24'
var siteBMgmtPrefix = '10.20.2.0/24'

// サブネットの先頭の 4 つは Azure が予約しているので、.4 が最初に使えるアドレスになる
var siteAVmIp = '10.10.1.4'
var siteBVmIp = '10.20.1.4'

// ---------------------------------------------------------------
// NSG
// ---------------------------------------------------------------
// 既定の規則 AllowVnetInBound (優先度 65000) の「VirtualNetwork」には、ピアリング先の VNet も含まれる。
// 何もしないと相手の拠点からの受信がすべて許可されるので、それより先に評価される拒否の規則を置く。
resource siteANsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${prefix}-site-a'
  location: location
  properties: {
    securityRules: [
      {
        name: 'Deny-VNet-InBound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

resource siteBNsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${prefix}-site-b'
  location: location
  properties: {
    securityRules: [
      {
        name: 'Allow-HTTP-From-Site-A'
        properties: {
          priority: 100
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: siteAAppPrefix
          sourcePortRange: '*'
          destinationAddressPrefix: siteBWebPrefix
          destinationPortRange: '80'
        }
      }
      {
        name: 'Deny-VNet-InBound'
        properties: {
          priority: 4000
          direction: 'Inbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '*'
        }
      }
    ]
  }
}

// ---------------------------------------------------------------
// ルートテーブル
// ---------------------------------------------------------------
// ピアリングのルートは、相手の VNet 全体 (/16) に向く。
// それより細かい /24 のルートを None に向けると、管理用サブネット宛てだけが送信元で破棄される。
resource siteARouteTable 'Microsoft.Network/routeTables@2024-05-01' = {
  name: 'rt-${prefix}-site-a'
  location: location
  properties: {
    routes: [
      {
        name: 'drop-site-b-mgmt'
        properties: {
          addressPrefix: siteBMgmtPrefix
          nextHopType: 'None'
        }
      }
    ]
  }
}

// ---------------------------------------------------------------
// VNet とピアリング
// ---------------------------------------------------------------
resource siteAVnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${prefix}-site-a'
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        siteAVnetPrefix
      ]
    }
    subnets: [
      {
        name: 'snet-app'
        properties: {
          addressPrefix: siteAAppPrefix
          defaultOutboundAccess: false
          networkSecurityGroup: {
            id: siteANsg.id
          }
          routeTable: {
            id: siteARouteTable.id
          }
        }
      }
    ]
  }

  resource appSubnet 'subnets' existing = {
    name: 'snet-app'
  }
}

resource siteBVnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${prefix}-site-b'
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        siteBVnetPrefix
      ]
    }
    subnets: [
      {
        name: 'snet-web'
        properties: {
          addressPrefix: siteBWebPrefix
          defaultOutboundAccess: false
          networkSecurityGroup: {
            id: siteBNsg.id
          }
        }
      }
      {
        // 拠点 A から届かせたくないサブネットの例。VM は置かない
        name: 'snet-mgmt'
        properties: {
          addressPrefix: siteBMgmtPrefix
          defaultOutboundAccess: false
          networkSecurityGroup: {
            id: siteBNsg.id
          }
        }
      }
    ]
  }

  resource webSubnet 'subnets' existing = {
    name: 'snet-web'
  }
}

// ピアリングは片方向ずつのリソース。両側に作ってはじめて Connected になる
resource peeringAToB 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: siteAVnet
  name: 'peer-a-to-b'
  properties: {
    remoteVirtualNetwork: {
      id: siteBVnet.id
    }
    allowVirtualNetworkAccess: true
    // 転送された通信とゲートウェイの共有は使わないので、許可しない
    allowForwardedTraffic: false
    allowGatewayTransit: false
    useRemoteGateways: false
  }
}

resource peeringBToA 'Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01' = {
  parent: siteBVnet
  name: 'peer-b-to-a'
  properties: {
    remoteVirtualNetwork: {
      id: siteAVnet.id
    }
    allowVirtualNetworkAccess: true
    allowForwardedTraffic: false
    allowGatewayTransit: false
    useRemoteGateways: false
  }
  // 同じ VNet への変更が重ならないように、1 つずつ作る
  dependsOn: [
    peeringAToB
  ]
}

// ---------------------------------------------------------------
// 検証用 VM
// ---------------------------------------------------------------
// Run Command は、結果を返すために VM から Azure のパブリック IP への 443 の送信が要る。
// コマンドを実行する拠点 A の VM にだけ、送信の経路としてパブリック IP を付ける。
// NIC に直接付けた Standard のパブリック IP は明示的な送信方法なので、
// サブネットが defaultOutboundAccess: false でも、NAT Gateway なしで送信できる。
resource siteAPublicIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-${prefix}-site-a'
  location: location
  sku: {
    name: 'Standard'
  }
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource siteANic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'nic-vm-site-a'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Static'
          privateIPAddress: siteAVmIp
          subnet: {
            id: siteAVnet::appSubnet.id
          }
          publicIPAddress: {
            id: siteAPublicIp.id
          }
        }
      }
    ]
  }
}

// 拠点 B の VM にはパブリック IP を付けない。届く経路はピアリングだけになる
resource siteBNic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'nic-vm-site-b'
  location: location
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Static'
          privateIPAddress: siteBVmIp
          subnet: {
            id: siteBVnet::webSubnet.id
          }
        }
      }
    ]
  }
}

var linuxConfiguration = {
  disablePasswordAuthentication: true
  ssh: {
    publicKeys: [
      {
        path: '/home/${adminUsername}/.ssh/authorized_keys'
        keyData: sshPublicKey
      }
    ]
  }
}

var ubuntuImage = {
  publisher: 'Canonical'
  offer: 'ubuntu-24_04-lts'
  sku: 'server'
  version: 'latest'
}

resource siteAVm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'vm-site-a'
  location: location
  properties: {
    hardwareProfile: {
      vmSize: vmSize
    }
    osProfile: {
      computerName: 'vm-site-a'
      adminUsername: adminUsername
      linuxConfiguration: linuxConfiguration
    }
    storageProfile: {
      imageReference: ubuntuImage
      osDisk: {
        createOption: 'FromImage'
        managedDisk: {
          storageAccountType: 'Standard_LRS'
        }
      }
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: siteANic.id
        }
      ]
    }
  }
}

resource siteBVm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'vm-site-b'
  location: location
  properties: {
    hardwareProfile: {
      vmSize: vmSize
    }
    osProfile: {
      computerName: 'vm-site-b'
      adminUsername: adminUsername
      // 80 番で応答する Web サーバーを起動する。パッケージの追加はないので、外への送信は要らない
      customData: loadFileAsBase64('cloud-init.yaml')
      linuxConfiguration: linuxConfiguration
    }
    storageProfile: {
      imageReference: ubuntuImage
      osDisk: {
        createOption: 'FromImage'
        managedDisk: {
          storageAccountType: 'Standard_LRS'
        }
      }
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: siteBNic.id
        }
      ]
    }
  }
}

output siteAVnetName string = siteAVnet.name
output siteBVnetName string = siteBVnet.name
output siteBNsgName string = siteBNsg.name
output routeTableName string = siteARouteTable.name
output siteAVmName string = siteAVm.name
output siteBVmName string = siteBVm.name
output siteANicName string = siteANic.name
output siteAVmIp string = siteAVmIp
output siteBVmIp string = siteBVmIp
