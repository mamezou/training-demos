output "resource_group_name" {
  description = "作成したリソースグループ名"
  value       = azurerm_resource_group.main.name
}

output "lb_public_ip" {
  description = "ロードバランサーのフロントエンドのパブリック IP アドレス"
  value       = azurerm_public_ip.lb.ip_address
}

output "lb_url" {
  description = "動作確認に使う URL"
  value       = "http://${azurerm_public_ip.lb.ip_address}"
}

output "lb_name" {
  description = "作成したロードバランサー名"
  value       = azurerm_lb.main.name
}

output "nsg_name" {
  description = "Web サブネットに関連付けた NSG 名"
  value       = azurerm_network_security_group.web.name
}

output "vm_names" {
  description = "作成した VM 名"
  value       = sort([for vm in azurerm_linux_virtual_machine.vm : vm.name])
}

output "vm_private_ips" {
  description = "VM ごとのプライベート IP アドレス"
  value       = { for k, nic in azurerm_network_interface.vm : k => nic.private_ip_address }
}
