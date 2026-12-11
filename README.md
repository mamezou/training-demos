# 研修のデモの構成図、ハンズオン、配布資料

研修の授業で使ったデモの構成図、自分で試せるハンズオン、配布資料を、受講者が後から見返せるようにまとめました。

## コース一覧

### AWS

- [Architecting on AWSのデモの構成図とハンズオン](aws/architecting-on-aws/)
- [Advanced Architecting on AWSのデモの構成図とハンズオン](aws/advanced-architecting-on-aws/)
- [Developing Generative AI Applications on AWSのデモの構成図とハンズオン](aws/developing-genai/)
- [Advanced Generative AI Development on AWSのデモの構成図とハンズオン](aws/advanced-developing-genai/)
- [AWS初級コース(Cloud Practitioner Essentials・Technical Essentials)のデモの構成図と配布資料](aws/aws-fundamentals/)

### Azure

- [AZ-104のデモの構成図](azure/az104/)
- [AZ-900 Azure Fundamentalsの配布資料](azure/az900/)
- [MS-4018の配布資料](azure/ms4018/)
- [SC-300のデモの構成図とハンズオン](azure/sc300/)
- [AI-200のデモの構成図とハンズオン](azure/ai200/)

### GitHub

- [GH-900 GitHub Foundationsの配布資料](github/gh900/)
- [GH-500・GH-200のデモの構成図とハンズオン](github/gh500/)

### セキュリティ

- [セキュリティ研修のデモ](security/)

ほかのコースは、今後足します。

## ライセンス

内容の種類ごとに、次のライセンスで提供します。著作権者は Yuki Tanaka です。

| 対象 | ライセンス | ファイル |
| --- | --- | --- |
| コード類(IaC テンプレート、CDK、スクリプト、アプリケーションコード) | Apache License 2.0 | [LICENSE-APACHE](LICENSE-APACHE) |
| ドキュメント・資料・構成図(Markdown、`.drawio`、PNG などの画像、テキスト教材) | CC BY-NC-SA 4.0 | [LICENSE-CC-BY-NC-SA](LICENSE-CC-BY-NC-SA) |

- サブディレクトリに個別の `LICENSE` ファイル(例: [azure/ms4018/handout/LICENSE](azure/ms4018/handout/LICENSE)、[github/gh900/handout/LICENSE](github/gh900/handout/LICENSE))や出典・ライセンス表記がある場合は、その対象についてはそちらを優先します。
- Microsoft Learn や GitHub Skills の演習をもとにした資料は、元のライセンスと出典表記に従います。
- 全体の概要は [LICENSE](LICENSE) にあります。
- CC BY-NC-SA 4.0 の資料は、出典の表示(Yuki Tanaka)が必要で、営利目的では使えません。改変物を共有・配布する場合は、同じライセンス(後継版や互換ライセンスを含む)で公開してください。

## 免責事項(利用上の注意)

このリポジトリは研修・学習・検証用の教材です。本番環境での利用は想定していません。内容は無保証(AS IS)で提供し、利用によって生じた損害や、作成したクラウドリソースの課金について責任を負いません。ハンズオンで作ったリソースは、各手順の削除の手順で片付けてください。
