"""azure/az104/vnet-peering-nsg-bicep の教材の整合性テスト。

Azure には接続しない。Bicep の構文は `az bicep build` で別に確かめる。
"""

import ipaddress
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import check_azure_cleanup_steps
import check_cleanup_steps
import check_deprecated_runtimes

REPO_ROOT = Path(__file__).resolve().parent.parent
LAB = REPO_ROOT / "azure/az104/vnet-peering-nsg-bicep"
LAB_LINK = "azure/az104/vnet-peering-nsg-bicep/"

GUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)


def read(path):
    return path.read_text(encoding="utf-8")


def resource_block(bicep, symbol):
    """トップレベルのリソース 1 つ分の記述を返す。"""
    match = re.search(rf"^resource {symbol} .*?^}}", bicep, re.M | re.S)
    if match is None:
        raise AssertionError(f"リソース {symbol} がない")
    return match[0]


class VnetPeeringLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(LAB / "README.md")
        cls.bicep = read(LAB / "main.bicep")
        cls.variables = dict(re.findall(r"^var (\w+) = '([^'$]+)'$", cls.bicep, re.M))

    def network(self, name):
        return ipaddress.ip_network(self.variables[name])

    def test_no_account_information(self):
        for path in sorted(LAB.iterdir()):
            if path.name.startswith("lab_ssh_key"):  # 手順で作る鍵。Git の管理外
                continue
            with self.subTest(path.name):
                text = read(path)
                self.assertEqual(GUID.findall(text), [])
                self.assertNotRegex(text, r"/subscriptions/|PRIVATE KEY|AccountKey=")

    def test_address_plan(self):
        site_a, site_b = self.network("siteAVnetPrefix"), self.network("siteBVnetPrefix")
        self.assertFalse(site_a.overlaps(site_b))
        self.assertTrue(self.network("siteAAppPrefix").subnet_of(site_a))
        self.assertTrue(self.network("siteBWebPrefix").subnet_of(site_b))
        self.assertTrue(self.network("siteBMgmtPrefix").subnet_of(site_b))
        self.assertFalse(self.network("siteBWebPrefix").overlaps(self.network("siteBMgmtPrefix")))
        self.assertIn(ipaddress.ip_address(self.variables["siteAVmIp"]), self.network("siteAAppPrefix"))
        self.assertIn(ipaddress.ip_address(self.variables["siteBVmIp"]), self.network("siteBWebPrefix"))

    def test_peering_is_created_in_both_directions(self):
        for symbol, parent, remote in (
            ("peeringAToB", "siteAVnet", "siteBVnet"),
            ("peeringBToA", "siteBVnet", "siteAVnet"),
        ):
            with self.subTest(symbol):
                block = resource_block(self.bicep, symbol)
                self.assertIn(f"parent: {parent}\n", block)
                self.assertIn(f"id: {remote}.id\n", block)
                self.assertIn("allowVirtualNetworkAccess: true", block)
                self.assertIn("allowForwardedTraffic: false", block)

    def test_nsg_allows_only_http_from_site_a(self):
        block = resource_block(self.bicep, "siteBNsg")
        self.assertEqual(re.findall(r"access: '(\w+)'", block), ["Allow", "Deny"])
        self.assertEqual(re.findall(r"priority: (\d+)", block), ["100", "4000"])
        self.assertEqual(re.findall(r"destinationPortRange: '([^']+)'", block), ["80", "*"])
        self.assertIn("sourceAddressPrefix: siteAAppPrefix", block)
        self.assertIn("sourceAddressPrefix: 'VirtualNetwork'", block)

    def test_route_table_drops_management_subnet(self):
        block = resource_block(self.bicep, "siteARouteTable")
        self.assertIn("addressPrefix: siteBMgmtPrefix", block)
        self.assertIn("nextHopType: 'None'", block)
        self.assertIn("id: siteARouteTable.id", resource_block(self.bicep, "siteAVnet"))

    def test_only_site_a_has_public_ip(self):
        self.assertIn("publicIPAddress:", resource_block(self.bicep, "siteANic"))
        self.assertNotIn("publicIPAddress:", resource_block(self.bicep, "siteBNic"))

    def test_experiments_are_reverted_in_readme(self):
        # 実験 1 で消した規則を、テンプレートと同じ優先度で作り直す
        self.assertIn('nsg rule delete -g "$RG" --nsg-name "$NSG_B" -n Deny-VNet-InBound', self.readme)
        self.assertRegex(
            self.readme,
            r'nsg rule create -g "\$RG" --nsg-name "\$NSG_B" -n Deny-VNet-InBound \\\n\s+--priority 4000 ')
        # 実験 2 で足したルートを消す
        self.assertRegex(self.readme, r'route create .* -n drop-site-b-web \\\n')
        self.assertRegex(self.readme, r'route delete .* -n drop-site-b-web\n')
        self.assertIn(f"--address-prefix {self.variables['siteBWebPrefix']} --next-hop-type None", self.readme)

    def test_outputs_used_in_readme_exist(self):
        used = set(re.findall(r"\$\(output (\w+)\)", self.readme))
        defined = set(re.findall(r"^output (\w+) ", self.bicep, re.M))
        self.assertTrue(used)
        self.assertLessEqual(used, defined)

    def test_script_used_in_readme_exists(self):
        scripts = re.findall(r"--scripts @(\S+)", self.readme)
        self.assertEqual(scripts, ["verify.sh"])
        script = read(LAB / scripts[0])
        # README の出力例と同じ文言を表示する
        for message in ("HTTP 80: 接続できた", "HTTP 80: 応答なし (途中で破棄された)",
                        "SSH 22: 接続できた", "SSH 22: 応答なし (途中で破棄された)"):
            with self.subTest(message):
                self.assertIn(message, self.readme)
                self.assertIn(message, script)

    def test_private_key_is_discarded_when_created(self):
        # ログインに使わないので、秘密鍵は一時ディレクトリに作り、失敗しても消えるようにする
        generated = re.findall(r"^\s*ssh-keygen .*-N .*-f (\S+)", self.readme, re.M)
        self.assertEqual(generated, ['"$KEY_DIR/key"'])
        trap = self.readme.index("trap 'rm -rf \"$KEY_DIR\"' EXIT")
        self.assertLess(trap, self.readme.index(generated[0]))
        self.assertIn('sshPublicKey="$(cat lab_ssh_key.pub)"', self.readme)

    def test_run_command_vm_has_explicit_outbound(self):
        # 既定の送信アクセスは無効。NIC に付けた Standard のパブリック IP が明示的な送信方法になる
        self.assertIn("defaultOutboundAccess: false", resource_block(self.bicep, "siteAVnet"))
        self.assertIn("name: 'Standard'", resource_block(self.bicep, "siteAPublicIp"))
        self.assertIn("id: siteAPublicIp.id", resource_block(self.bicep, "siteANic"))

    def test_cost_estimate_matches_unit_prices(self):
        def price(pattern):
            match = re.search(pattern, self.readme)
            self.assertIsNotNone(match, pattern)
            return float(match[1])

        vm = price(r"\| VM `Standard_B2ats_v2`\(Linux\) \| ([\d.]+)ドル/時間 \| 2台")
        ip = price(r"\| Standard 静的パブリックIP \| ([\d.]+)ドル/時間 \| 1 ")
        disk = price(r"\| OSディスク [^|]+\| ([\d.]+)ドル/月 \| 2本")
        hourly = vm * 2 + ip + disk * 2 / 730
        self.assertAlmostEqual(price(r"1時間あたり約([\d.]+)ドル"), hourly, places=3)
        self.assertAlmostEqual(price(r"1日つけたままにすると約([\d.]+)ドル"), hourly * 24, places=2)
        # 従量課金の単価で計算しているので、テンプレートでスポット VM を使わない
        self.assertNotRegex(self.bicep, r"priority: 'Spot'")

    def test_diagram_uses_default_resource_names(self):
        prefix = re.search(r"^param prefix string = '([^']+)'", self.bicep, re.M)[1]
        root = ET.parse(LAB / "architecture.drawio")
        text = "\n".join(cell.get("value", "") for cell in root.iter("mxCell"))
        for name in ("vnet-{}-site-a", "vnet-{}-site-b", "rt-{}-site-a"):
            with self.subTest(name):
                self.assertIn(name.format(prefix), text)
        self.assertNotIn("&lt;", text)

    def test_cleanup_deletes_the_group_created_in_the_steps(self):
        section = check_cleanup_steps.cleanup_section(self.readme)
        created = re.search(r"^RG=(\S+)\naz group create -n \"\$RG\"", self.readme, re.M)
        self.assertIsNotNone(created)
        self.assertIn(f"RG={created[1]}\n", section)
        self.assertIn('az group delete -n "$RG" --yes', section)
        self.assertIn('az group exists -n "$RG"', section)
        self.assertIn("rm -f lab_ssh_key.pub\n", section)
        problems, count = check_azure_cleanup_steps.check([LAB])
        self.assertEqual(count, 1)
        self.assertEqual(problems, [])

    def test_relative_links(self):
        for readme in (LAB / "README.md", LAB.parent / "README.md", REPO_ROOT / "README.md"):
            for link in re.findall(r"\]\(([^)#\s]+)", read(readme)):
                if "://" not in link:
                    with self.subTest(readme=str(readme), link=link):
                        self.assertTrue((readme.parent / link).exists())

    def test_catalog_entry(self):
        rows = [row for row in read(REPO_ROOT / "README.md").splitlines()
                if row.startswith("|") and LAB_LINK in row]
        self.assertEqual(len(rows), 1)
        self.assertIn("**要削除**", rows[0])
        self.assertIn("(vnet-peering-nsg-bicep/)", read(LAB.parent / "README.md"))

    def test_diagram_edges_refer_to_existing_cells(self):
        cells = list(ET.parse(LAB / "architecture.drawio").iter("mxCell"))
        ids = [cell.get("id") for cell in cells]
        self.assertEqual(len(ids), len(set(ids)))
        for cell in cells:
            for key in ("parent", "source", "target"):
                if cell.get(key) is not None:
                    self.assertIn(cell.get(key), ids)

    def test_no_deprecated_runtime(self):
        findings, count = check_deprecated_runtimes.scan([LAB])
        self.assertGreater(count, 0)
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
