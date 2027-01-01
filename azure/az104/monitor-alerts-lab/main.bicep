// AZ-104 ハンズオン: Log Analytics、Azure Monitor Agent、DCR、アラートの運用確認
// 教材・検証用。リソースグループのスコープでデプロイする。
targetScope = 'resourceGroup'

@description('リソースを作るリージョン。省略するとリソースグループと同じリージョンになる')
param location string = resourceGroup().location

@description('リソース名に付ける文字列。英小文字と数字')
@minLength(3)
@maxLength(12)
param prefix string = 'az104alert'

@description('VM のサイズ。第 2 世代とトラステッド起動に対応したものを選ぶ')
param vmSize string = 'Standard_B2s'

@description('VM の管理者ユーザー名。ログインではなく VM 作成のために使う')
param adminUsername string = 'labuser'

@description('VM に登録する SSH 公開鍵(ssh-rsa または ssh-ed25519 で始まる 1 行)。秘密鍵は渡さない')
param sshPublicKey string

@description('アラートの通知を受け取るメールアドレス')
param alertEmail string

var tags = {
  lab: 'az104-monitor-alerts'
}

// ---------- ネットワーク ----------
// 受信規則は追加しない。インターネットからの受信は既定の規則で拒否される。
// パブリック IP は、Azure Monitor Agent と Run Command が必要とする送信の経路に使う。
resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-${prefix}'
  location: location
  tags: tags
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${prefix}'
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [
        '10.20.0.0/16'
      ]
    }
    subnets: [
      {
        name: 'snet-vm'
        properties: {
          addressPrefix: '10.20.1.0/24'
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

// ---------- 監視対象の VM ----------
resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' = {
  name: 'vm-${prefix}'
  location: location
  tags: tags
  identity: {
    // Azure Monitor Agent の認証に使う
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
          streams: [
            'Microsoft-Perf'
          ]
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
          name: 'syslog-warning-and-error'
          streams: [
            'Microsoft-Syslog'
          ]
          facilityNames: [
            'user'
            'daemon'
            'syslog'
          ]
          logLevels: [
            'Warning'
            'Error'
            'Critical'
            'Alert'
            'Emergency'
          ]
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
        streams: [
          'Microsoft-Perf'
          'Microsoft-Syslog'
        ]
        destinations: [
          'lab-workspace'
        ]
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

// ---------- アラートと通知 ----------
resource actionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-${prefix}'
  location: 'global'
  tags: tags
  properties: {
    enabled: true
    groupShortName: 'az104mon'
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
    description: 'VM の CPU 使用率の 5 分間の平均が 30% を超えた'
    severity: 2
    enabled: true
    scopes: [
      vm.id
    ]
    evaluationFrequency: 'PT1M'
    windowSize: 'PT5M'
    autoMitigate: true
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'StaticThresholdCriterion'
          name: 'cpu-over-30'
          metricNamespace: 'Microsoft.Compute/virtualMachines'
          metricName: 'Percentage CPU'
          timeAggregation: 'Average'
          operator: 'GreaterThan'
          threshold: 30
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

resource logAlert 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = {
  name: 'alert-${prefix}-test-log'
  location: location
  tags: tags
  kind: 'LogAlert'
  properties: {
    displayName: 'alert-${prefix}-test-log'
    description: '演習用のエラーメッセージが syslog に記録された'
    severity: 1
    enabled: true
    scopes: [
      workspace.id
    ]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT30M'
    autoMitigate: true
    // 作成直後のワークスペースではテーブルの準備が終わっていないことがある
    skipQueryValidation: true
    criteria: {
      allOf: [
        {
          query: 'Syslog | where _ResourceId =~ "${vm.id}" | where SyslogMessage contains "AZ104_LOG_ALERT_TEST"'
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
      actionGroups: [
        actionGroup.id
      ]
    }
  }
  dependsOn: [
    dcrAssociation
  ]
}

// ---------- 手順書で使う値 ----------
output vmName string = vm.name
output workspaceName string = workspace.name
output dataCollectionRuleName string = dcr.name
output actionGroupName string = actionGroup.name
output cpuAlertName string = cpuAlert.name
output logAlertName string = logAlert.name
output publicIpAddress string = publicIp.properties.ipAddress
