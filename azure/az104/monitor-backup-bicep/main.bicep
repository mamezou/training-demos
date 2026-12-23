// AZ-104 ハンズオン: Azure Monitor と Azure Backup による VM の監視・アラート・復元
// 教材・検証用。リソースグループのスコープでデプロイする。
targetScope = 'resourceGroup'

@description('リソースを作るリージョン。省略するとリソースグループと同じリージョンになる')
param location string = resourceGroup().location

@description('リソース名に付ける文字列。英小文字と数字')
@minLength(3)
@maxLength(12)
param prefix string = 'az104mon'

@description('VM のサイズ。第 2 世代とトラステッド起動に対応したものを選ぶ')
param vmSize string = 'Standard_B2s'

@description('VM の管理者ユーザー名')
param adminUsername string = 'labuser'

@description('VM に登録する SSH 公開鍵(ssh-rsa で始まる 1 行)。秘密鍵は渡さない')
param sshPublicKey string

@description('SSH を許可する送信元の IP アドレス(CIDR 表記)。自分のグローバル IP アドレスに /32 を付ける')
param sshSourceAddress string

@description('アラートの通知を受け取るメールアドレス')
param alertEmail string

var tags = {
  lab: 'az104-monitor-backup'
}
var backupTime = '2026-01-01T18:00:00Z'

// ---------- ネットワーク ----------

resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${prefix}'
  location: location
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'Allow-SSH-From-Lab'
        properties: {
          priority: 200
          direction: 'Inbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: sshSourceAddress
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '22'
        }
      }
    ]
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${prefix}'
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: ['10.10.0.0/16']
    }
    subnets: [
      {
        name: 'snet-vm'
        properties: {
          addressPrefix: '10.10.1.0/24'
          // 送信は VM のパブリック IP を使う。既定の送信アクセスには頼らない
          defaultOutboundAccess: false
          networkSecurityGroup: {
            id: nsg.id
          }
        }
      }
    ]
  }

  resource subnet 'subnets' existing = {
    name: 'snet-vm'
  }
}

resource publicIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-${prefix}'
  location: location
  tags: tags
  sku: {
    name: 'Standard'
  }
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource nic 'Microsoft.Network/networkInterfaces@2024-05-01' = {
  name: 'nic-${prefix}'
  location: location
  tags: tags
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          subnet: {
            id: vnet::subnet.id
          }
          publicIPAddress: {
            id: publicIp.id
          }
        }
      }
    ]
  }
}

// ---------- VM ----------

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'vm-${prefix}'
  location: location
  tags: tags
  identity: {
    // Azure Monitor エージェントの認証に使う
    type: 'SystemAssigned'
  }
  properties: {
    hardwareProfile: {
      vmSize: vmSize
    }
    securityProfile: {
      securityType: 'TrustedLaunch'
      uefiSettings: {
        secureBootEnabled: true
        vTpmEnabled: true
      }
    }
    osProfile: {
      computerName: 'vm-${prefix}'
      adminUsername: adminUsername
      customData: loadFileAsBase64('cloud-init.yaml')
      linuxConfiguration: {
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
    }
    storageProfile: {
      imageReference: {
        publisher: 'Canonical'
        offer: 'ubuntu-24_04-lts'
        sku: 'server'
        version: 'latest'
      }
      osDisk: {
        name: 'osdisk-${prefix}'
        createOption: 'FromImage'
        deleteOption: 'Delete'
        managedDisk: {
          storageAccountType: 'StandardSSD_LRS'
        }
      }
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: nic.id
        }
      ]
    }
  }
}

resource monitorAgent 'Microsoft.Compute/virtualMachines/extensions@2024-07-01' = {
  parent: vm
  name: 'AzureMonitorLinuxAgent'
  location: location
  tags: tags
  properties: {
    publisher: 'Microsoft.Azure.Monitor'
    type: 'AzureMonitorLinuxAgent'
    typeHandlerVersion: '1.21'
    autoUpgradeMinorVersion: true
    enableAutomaticUpgrade: true
  }
}

// ---------- ログの収集 ----------

resource workspace 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: 'log-${prefix}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: {
      // 想定外の取り込みで課金が増えないように、1 日の上限を付ける
      dailyQuotaGb: 1
    }
  }
}

resource dcr 'Microsoft.Insights/dataCollectionRules@2022-06-01' = {
  name: 'dcr-${prefix}'
  location: location
  tags: tags
  kind: 'Linux'
  properties: {
    dataSources: {
      performanceCounters: [
        {
          name: 'perf-basic'
          streams: ['Microsoft-Perf']
          samplingFrequencyInSeconds: 60
          counterSpecifiers: [
            'Processor(*)\\% Processor Time'
            'Memory(*)\\% Used Memory'
            'Logical Disk(*)\\% Used Space'
          ]
        }
      ]
      syslog: [
        {
          name: 'syslog-warning'
          streams: ['Microsoft-Syslog']
          facilityNames: ['user', 'daemon', 'syslog']
          logLevels: ['Warning', 'Error', 'Critical', 'Alert', 'Emergency']
        }
      ]
    }
    destinations: {
      logAnalytics: [
        {
          name: 'lab-workspace'
          workspaceResourceId: workspace.id
        }
      ]
    }
    dataFlows: [
      {
        streams: ['Microsoft-Perf', 'Microsoft-Syslog']
        destinations: ['lab-workspace']
      }
    ]
  }
}

resource dcrAssociation 'Microsoft.Insights/dataCollectionRuleAssociations@2022-06-01' = {
  name: 'dcra-${prefix}'
  scope: vm
  properties: {
    dataCollectionRuleId: dcr.id
  }
  dependsOn: [
    monitorAgent
  ]
}

// ---------- アラート ----------

resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${prefix}'
  location: 'global'
  tags: tags
  properties: {
    enabled: true
    groupShortName: 'az104lab'
    emailReceivers: [
      {
        name: 'lab-owner'
        emailAddress: alertEmail
        useCommonAlertSchema: true
      }
    ]
  }
}

resource cpuAlert 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: 'alert-${prefix}-cpu-high'
  location: 'global'
  tags: tags
  properties: {
    description: 'VM の CPU 使用率の 5 分間の平均が 80% を超えた'
    severity: 2
    enabled: true
    scopes: [vm.id]
    evaluationFrequency: 'PT1M'
    windowSize: 'PT5M'
    autoMitigate: true
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'StaticThresholdCriterion'
          name: 'cpu-over-80'
          metricNamespace: 'Microsoft.Compute/virtualMachines'
          metricName: 'Percentage CPU'
          timeAggregation: 'Average'
          operator: 'GreaterThan'
          threshold: 80
        }
      ]
    }
    actions: [
      {
        actionGroupId: actionGroup.id
      }
    ]
  }
}

resource dataAlert 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'alert-${prefix}-data-missing'
  location: location
  tags: tags
  kind: 'LogAlert'
  properties: {
    displayName: 'alert-${prefix}-data-missing'
    description: '演習用データが無いことを示すエラーが syslog に記録された'
    severity: 1
    enabled: true
    scopes: [workspace.id]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT5M'
    autoMitigate: true
    // 作成直後のワークスペースではテーブルの準備が終わっていないことがある
    skipQueryValidation: true
    criteria: {
      allOf: [
        {
          query: 'Syslog | where _ResourceId =~ "${vm.id}" | where SyslogMessage has "LAB_DATA_MISSING"'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: {
            numberOfEvaluationPeriods: 1
            minFailingPeriodsToAlert: 1
          }
        }
      ]
    }
    actions: {
      actionGroups: [actionGroup.id]
    }
  }
}

resource heartbeatAlert 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'alert-${prefix}-heartbeat-lost'
  location: location
  tags: tags
  kind: 'LogAlert'
  properties: {
    displayName: 'alert-${prefix}-heartbeat-lost'
    description: 'VM のハートビートが 10 分以上届いていない'
    severity: 0
    enabled: true
    scopes: [workspace.id]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    autoMitigate: true
    skipQueryValidation: true
    criteria: {
      allOf: [
        {
          // by を付けない summarize は、対象が 0 件でも 1 行を返す。
          // そのため、ハートビートが期間内に 1 件も無い場合も検知できる
          query: 'Heartbeat | where _ResourceId =~ "${vm.id}" | summarize LastBeat = max(TimeGenerated) | where isnull(LastBeat) or LastBeat < ago(10m)'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: {
            numberOfEvaluationPeriods: 1
            minFailingPeriodsToAlert: 1
          }
        }
      ]
    }
    actions: {
      actionGroups: [actionGroup.id]
    }
  }
  dependsOn: [
    dcrAssociation
  ]
}

// ---------- バックアップ ----------

resource vault 'Microsoft.RecoveryServices/vaults@2024-04-01' = {
  name: 'rsv-${prefix}'
  location: location
  tags: tags
  sku: {
    name: 'RS0'
    tier: 'Standard'
  }
  properties: {
    publicNetworkAccess: 'Enabled'
  }
}

// 冗長性は、最初の項目を保護する前にしか変えられない。演習なので安いローカル冗長にする
resource vaultStorageConfig 'Microsoft.RecoveryServices/vaults/backupstorageconfig@2024-04-01' = {
  parent: vault
  name: 'vaultstorageconfig'
  properties: {
    storageModelType: 'LocallyRedundant'
    crossRegionRestoreFlag: false
  }
}

resource backupPolicy 'Microsoft.RecoveryServices/vaults/backupPolicies@2024-04-01' = {
  parent: vault
  name: 'policy-vm-daily'
  properties: {
    backupManagementType: 'AzureIaasVM'
    // V2 は拡張ポリシー。トラステッド起動の VM に使う
    policyType: 'V2'
    instantRpRetentionRangeInDays: 2
    timeZone: 'UTC'
    schedulePolicy: {
      schedulePolicyType: 'SimpleSchedulePolicyV2'
      scheduleRunFrequency: 'Daily'
      dailySchedule: {
        // 18:00 UTC = 翌日 3:00 JST。日付の部分は使われない
        scheduleRunTimes: [backupTime]
      }
    }
    retentionPolicy: {
      retentionPolicyType: 'LongTermRetentionPolicy'
      dailySchedule: {
        retentionTimes: [backupTime]
        retentionDuration: {
          count: 7
          durationType: 'Days'
        }
      }
    }
  }
  dependsOn: [
    vaultStorageConfig
  ]
}

// VM を復元するときのステージング場所
resource stagingStorage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'st${uniqueString(resourceGroup().id, prefix)}'
  location: location
  tags: tags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

// ---------- 手順書で使う値 ----------

output vmName string = vm.name
output adminUsername string = adminUsername
output publicIpAddress string = publicIp.properties.ipAddress
output publicIpName string = publicIp.name
output nicName string = nic.name
output nsgName string = nsg.name
output vnetName string = vnet.name
output subnetName string = vnet::subnet.name
output workspaceName string = workspace.name
output vaultName string = vault.name
output backupPolicyName string = backupPolicy.name
output storageAccountName string = stagingStorage.name
