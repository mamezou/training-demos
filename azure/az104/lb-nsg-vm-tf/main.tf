locals {
  vm_names = toset(["vm-1", "vm-2"])

  # cloud-init。Ubuntu に最初から入っている python3 の http.server を systemd サービスにし、
  # ホスト名とプライベート IP を返す HTML をポート 80 で配信する。
  # パッケージを取りに行かないため、送信用のパブリック IP や NAT Gateway がなくても起動する。
  cloud_init = <<-EOT
    #cloud-config
    write_files:
      - path: /usr/local/bin/lab-web-index.sh
        permissions: "0755"
        content: |
          #!/bin/bash
          mkdir -p /var/www/lab
          HOST=$(hostname)
          IP=$(hostname -I | awk '{print $1}')
          cat > /var/www/lab/index.html <<HTML
          <!DOCTYPE html>
          <html><head><meta charset="utf-8"><title>$HOST</title></head>
          <body><h1>$HOST</h1><p>private IP: $IP</p></body></html>
          HTML
      - path: /etc/systemd/system/lab-web.service
        permissions: "0644"
        content: |
          [Unit]
          Description=Lab web server (python3 -m http.server 80)
          After=network-online.target
          Wants=network-online.target

          [Service]
          ExecStartPre=/usr/local/bin/lab-web-index.sh
          ExecStart=/usr/bin/python3 -m http.server 80 --directory /var/www/lab
          Restart=always

          [Install]
          WantedBy=multi-user.target
    runcmd:
      - systemctl daemon-reload
      - systemctl enable --now lab-web.service
  EOT
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${var.prefix}-lb-nsg-vm"
  location = var.location
}

# ---------------------------------------------------------------
# ネットワーク
# ---------------------------------------------------------------
resource "azurerm_virtual_network" "main" {
  name                = "vnet-${var.prefix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  address_space       = ["10.0.0.0/16"]
}

resource "azurerm_subnet" "web" {
  name                 = "snet-web"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.0.1.0/24"]

  # VM から外へ出る既定の送信アクセスを使わない(プライベートサブネット)
  default_outbound_access_enabled = false
}

# SSH(22)は許可しない。受信で開けるのは HTTP(80)だけ
resource "azurerm_network_security_group" "web" {
  name                = "nsg-${var.prefix}-web"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
}

resource "azurerm_network_security_rule" "allow_http" {
  name                        = "Allow-HTTP"
  resource_group_name         = azurerm_resource_group.main.name
  network_security_group_name = azurerm_network_security_group.web.name
  priority                    = 200
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = "Internet"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "80"
}

resource "azurerm_subnet_network_security_group_association" "web" {
  subnet_id                 = azurerm_subnet.web.id
  network_security_group_id = azurerm_network_security_group.web.id
}

# ---------------------------------------------------------------
# Standard パブリックロードバランサー
# ---------------------------------------------------------------
resource "azurerm_public_ip" "lb" {
  name                = "pip-${var.prefix}-lb"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "Standard"
  allocation_method   = "Static"
}

resource "azurerm_lb" "main" {
  name                = "lb-${var.prefix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "Standard"

  frontend_ip_configuration {
    name                 = "fe-public"
    public_ip_address_id = azurerm_public_ip.lb.id
  }
}

resource "azurerm_lb_backend_address_pool" "web" {
  name            = "be-web"
  loadbalancer_id = azurerm_lb.main.id
}

resource "azurerm_lb_probe" "http" {
  name                = "probe-http"
  loadbalancer_id     = azurerm_lb.main.id
  protocol            = "Http"
  port                = 80
  request_path        = "/"
  interval_in_seconds = 5
}

resource "azurerm_lb_rule" "http" {
  name                           = "rule-http"
  loadbalancer_id                = azurerm_lb.main.id
  protocol                       = "Tcp"
  frontend_port                  = 80
  backend_port                   = 80
  frontend_ip_configuration_name = "fe-public"
  backend_address_pool_ids       = [azurerm_lb_backend_address_pool.web.id]
  probe_id                       = azurerm_lb_probe.http.id
  load_distribution              = "Default"
  idle_timeout_in_minutes        = 4
  disable_outbound_snat          = true
}

# ---------------------------------------------------------------
# Web サーバー VM 2 台(パブリック IP なし)
# ---------------------------------------------------------------
# SSH 鍵はログインには使わない。Azure の Linux VM はパスワード認証を無効にすると公開鍵が必須のため生成する
resource "tls_private_key" "vm" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "azurerm_network_interface" "vm" {
  for_each            = local.vm_names
  name                = "nic-${each.key}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name

  ip_configuration {
    name                          = "ipconfig1"
    subnet_id                     = azurerm_subnet.web.id
    private_ip_address_allocation = "Dynamic"
  }
}

resource "azurerm_network_interface_backend_address_pool_association" "vm" {
  for_each                = local.vm_names
  network_interface_id    = azurerm_network_interface.vm[each.key].id
  ip_configuration_name   = "ipconfig1"
  backend_address_pool_id = azurerm_lb_backend_address_pool.web.id
}

resource "azurerm_linux_virtual_machine" "vm" {
  for_each                        = local.vm_names
  name                            = each.key
  computer_name                   = each.key
  location                        = azurerm_resource_group.main.location
  resource_group_name             = azurerm_resource_group.main.name
  size                            = var.vm_size
  admin_username                  = var.admin_username
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.vm[each.key].id]
  custom_data                     = base64encode(local.cloud_init)

  admin_ssh_key {
    username   = var.admin_username
    public_key = tls_private_key.vm.public_key_openssh
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Standard_LRS"
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  # マネージドストレージのブート診断。SSH なしでもシリアルログで起動の様子を見られる
  boot_diagnostics {}

  depends_on = [azurerm_subnet_network_security_group_association.web]
}
