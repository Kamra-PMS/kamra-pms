<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b>
</p>

<p align="center">
  <img src="branding/png/kamra-mark-512.png" width="96" alt="Kamra，开源酒店 PMS" />
</p>

<h1 align="center">Kamra PMS</h1>

<p align="center">
  <b>全球首个开源、可直接对接 AI 智能体的 PMS。</b><br/>
  一款员工和你的 AI 都能上手的酒店 PMS。<br/>
  面向酒店、度假村与别墅的前厅、客房、账务、餐饮、宴会和预订引擎，<br/>
  并内置受治理的 MCP 层，让 Claude 或 ChatGPT 像一名通过权限校验的员工那样工作。
</p>

<p align="center">
  <a href="https://demo.kamrapms.com"><img src="https://img.shields.io/badge/demo-live-0f766e?style=flat-square" alt="在线演示" /></a>
  <a href="https://github.com/Kamra-PMS/kamra-pms/releases/latest"><img src="https://img.shields.io/github/v/release/Kamra-PMS/kamra-pms?style=flat-square&label=release" alt="最新版本" /></a>
  <a href="license.txt"><img src="https://img.shields.io/badge/license-Apache--2.0-blue?style=flat-square" alt="Apache-2.0" /></a>
  <a href="https://cloud.frappe.io/marketplace/apps/kamra"><img src="https://img.shields.io/badge/Frappe%20Cloud-Marketplace-ed8936?style=flat-square" alt="Frappe Cloud Marketplace" /></a>
  <a href="https://kamrapms.com/docs/"><img src="https://img.shields.io/badge/docs-kamrapms.com-111827?style=flat-square" alt="文档" /></a>
  <img src="https://img.shields.io/github/stars/Kamra-PMS/kamra-pms?style=flat-square" alt="GitHub 星标数" />
</p>

<p align="center">
  <a href="https://demo.kamrapms.com"><b>试用演示</b></a> ·
  <a href="https://kamrapms.com/docs/"><b>阅读文档</b></a> ·
  <a href="#install"><b>安装</b></a>
</p>

**为什么说"首个"：** [Kamra 1.0](https://github.com/Kamra-PMS/kamra-pms/releases/tag/v1.0.0) 于 2026 年 7 月 5 日发布，同时满足开源、免费、由 MCP 驱动这三点。我们不知道有哪个开源 PMS 更早地把这三件事同时做到。如果 Kamra 对你有用，欢迎[给仓库点个星](https://github.com/Kamra-PMS/kamra-pms/stargazers)，让更多酒店经营者和开发者看到它。

Kamra 是面向酒店、度假村和短租业务的完整物业管理系统（PMS）。它运行在 [Frappe](https://frappe.io)（ERPNext 背后的框架）之上，采用 Apache-2.0 许可，所有功能都在这个开源应用中：没有版本分级，也没有按房间数收费。当前版本：**v2.8.0**（[更新日志](CHANGELOG.md)，[新功能](https://kamrapms.com/docs/releases)）。

在[演示环境](https://demo.kamrapms.com)里，点任意角色即可登录。客人预订页在 [/book](https://demo.kamrapms.com/book)，客房清洁手机端在 [/kamra/hk](https://demo.kamrapms.com/kamra/hk)。

![Kamra 的"今日"页面：到店、离店、关键指标、房态板和在住客人](docs-site/public/img/front-desk/today.png)

---

## Kamra 能做什么

**前厅**
- "今日"页面：到店、离店、在住客人、应收余额和实时房态板。
- 单屏散客入住、带每位客人证件引导式办理入住、团队入住，以及通过链接的线上自助入住。
- 时间轴图（tape chart）和日历：从空单元格直接预订、换房、延长或缩短住宿。
- 团队管理：分房单、团队价、押金和报价单；跨多个物业的中央预订。

**客房清洁**
- 面向主管的房态板，以及面向楼层员工的手机应用（`/hk`）：认领房间、开始、拍照完成。
- 带截止时间和升级机制的任务，以及带 SLA 报表的客人需求。
- 客人洗衣（从收取到入账）、迷你吧入账、失物招领、交接班。

**账务与财务**
- 账单（folio）支持逐行税率、拆分与分账（公司付房费、客人付酒吧消费）、支付链接和押金。
- 收银台、班次报表、备用金和货币兑换台；账单可用另一种货币支付并显示金额。
- 日结（夜审）向导：检查阻碍项、过夜租、生成审计包；也会在 03:00 自动运行。
- 应收账款（公司账户、对账单与账龄），以及应付账款、损益表和资产负债表。

**餐饮与宴会**
- 餐厅 POS：桌位图、房账挂账到 folio、厨房显示系统和局域网厨房打印机。
- 厨房库存与配方，在订单送出时同步扣减。
- 宴会从询价到报价、活动执行单（BEO）、收款与结项，并配场地日程表。

**收益与报表**
- 房型、价格方案、季节、餐食计划、券、协议公司价和价格护栏。
- 经理速报、单店与组合仪表盘（出租率、ADR、RevPAR），预算与实际对比。
- 自定义报表生成器（保存与邮件发送），以及按部门划分的报表包。

**预订引擎**
- 你自己的预订页 `/book`：实时房价、附加产品、即时确认或请求预订，以及独立的预订页语言。
- 短租：别墅目录，可按房间或整栋出售，含清洁费和可退押金。
- 渠道管理器适配器：Channex.io、STAAH、AioSell。Channex 只发送有变化的日期。迁移时可 CSV 导入订单。

**AI 与 MCP**
- Kamra Agent 内置助手，带操作卡片，可办理入住、收款或打开 folio。
- 面向 Claude、ChatGPT 或任何 MCP 客户端的 161 个 MCP 工具。见[用 AI 经营你的酒店](#run-your-hotel-with-ai)。

员工端界面支持英语、德语、西班牙语、阿拉伯语、葡萄牙语（巴西）、印尼语、菲律宾语和简体中文。按模块查看带截图的说明：[功能](https://kamrapms.com/docs/features)。

---

## <a name="run-your-hotel-with-ai"></a>用 AI 经营你的酒店

![Kamra Agent：回复中包含住宿卡片，以及退房、收款、打开账单和免除押金操作](docs-site/public/img/ai/agent-cards.png)

- **Kamra Agent** 内置并默认开启。可自带 OpenAI、Gemini、Groq、OpenRouter、Ollama、Azure 或任何兼容 OpenAI 的提供商密钥。不加价：请求直接从你的服务器发往你的提供商。
- **面向 Claude 和 ChatGPT 的 MCP。** 打开 **Kamra Agent → 连接你的 AI**，点击 **连接 Claude**，或者把你站点的 `/mcp` 地址添加为 ChatGPT 的连接器。Claude Code 同样可用：

  ```bash
  claude mcp add --transport http kamra https://pms.yourhotel.com/mcp
  ```

- **同一条写入路径。** 前台界面、REST API、Kamra Agent 和 MCP 客户端调用的都是同一批受治理函数。每次调用都会核对操作者的角色和物业范围，每项变更都会记入活动日志，包含谁、做了什么、为什么。
- **价格永远来自 Kamra。** 报价、税费、押金和可用房量都由 Kamra 的定价代码计算。AI 可以询价或挂账，但绝不会自己编一个数字，价格护栏会拒绝任何超出下限与上限的报价。
- **由你决定谁能用。** 酒店管理员可以给每个人分配 MCP 只读或 MCP 管理权限，可以把某个物业设为对 AI 只读，也可以单独禁用某些工具。

指南：[连接你的 AI（MCP）](https://kamrapms.com/docs/ai-and-mcp) · [MCP 工具参考](https://kamrapms.com/docs/mcp-tools) · [REST API 参考](https://kamrapms.com/docs/api-reference)

Kamra 由 [HeyKoala](https://heykoala.ai)（Koala AI Solutions Pvt Ltd）构建与维护。HeyKoala 也为酒店提供托管式 AI 服务，例如客人来电和 WhatsApp；这些服务相互独立且可选，没有它们 Kamra 也能完整运行。

---

## 国家包（Country packs）

物业所在国家决定使用哪个包。该包决定税率、发票措辞、证件类型、支付方式、隐私声明以及仅限该国使用的集成，因此一个国家的集成绝不会出现在另一个国家。

| 国家/地区 | 要点 |
|---|---|
| 印度 | 按房价档位征收 GST，CGST + SGST 或 IGST，GSTR-1 导出，Razorpay 和 Cashfree 支付链接，Form C |
| 沙特阿拉伯 | VAT 15%、市政费、带二维码的 ZATCA 第一阶段电子发票、Shomoos 登记 |
| 阿联酋 | VAT 5%、市政费、税务发票上标注 TRN |
| 马来西亚 | 客房与餐饮 SST，旅游税说明 |
| 泰国 | VAT 7%，服务费单独列示 |
| 印度尼西亚 | 地方酒店税（PB1 / PBJT） |
| 巴西 | ISS、BRL、CNPJ / CPF、NFS-e 参考号 |
| 尼加拉瓜 | IVA 15%、NIO |
| 其他国家/地区 | 使用物业设置中的单一税率 |

这些费率都是默认值，可按物业或房型修改。新增一个国家只需写一个 Python 模块：[编写国家包](https://kamrapms.com/docs/write-a-country-pack)。

---

## <a name="install"></a>安装

| 方式 | 适合谁 | 指南 |
|---|---|---|
| **Frappe Cloud Marketplace** | 托管部署，无需自管服务器（需要一个私有 bench） | [通过 Frappe Cloud 安装](https://kamrapms.com/docs/self-hosting/frappe-cloud) |
| **VPS 上的 Docker** | Hostinger、DigitalOcean、Linode、AWS 或你自己的机器 | [快速开始](https://kamrapms.com/docs/quickstart) |
| **Bench** | 已经在跑 Frappe 或 ERPNext 的团队 | [Bench 安装](https://kamrapms.com/docs/self-hosting/bench) |

**Docker**（最低 2 vCPU / 4 GB，三个提示：域名、管理员邮箱、管理员密码）：

```bash
curl -fsSL https://raw.githubusercontent.com/Kamra-PMS/kamra-pms/main/deploy/install.sh | bash
```

在印度和东南亚最便宜的方案：通过 [Kamra 推荐链接](https://www.hostinger.com/in?REFERRALCODE=kamrapms) 购买 Hostinger KVM 2（八折，或使用优惠码 `KAMRAPMS`；这也有助于 Kamra 持续发展）。[Hostinger 指南](https://kamrapms.com/docs/self-hosting/hostinger)。

**Bench：**

```bash
bench get-app payments --branch version-16
bench get-app kamra https://github.com/Kamra-PMS/kamra-pms --branch main
bench --site your-site install-app kamra
```

然后打开 `/kamra`，用你设置的密码以 Administrator 登录（没有默认密码），并完成 `/kamra/setup`。生产安装跟踪 `main` 分支；`develop` 是每夜构建通道。上线准备：[上线检查清单](https://kamrapms.com/docs/go-live)。

不想自己跑服务器或动手安装？Frappe Cloud 负责托管、备份和升级，我们的[实施服务](https://kamrapms.com/implementation/)覆盖数据迁移、部署和培训。实施伙伴可在 [kamrapms.com/partners](https://kamrapms.com/partners/) 上登记。

---

## 文档与帮助

- **手册：**[kamrapms.com/docs](https://kamrapms.com/docs/)（按角色的指南、各模块说明、自托管、常见问题），另有[西班牙语](https://kamrapms.com/docs/es/)和[阿拉伯语](https://kamrapms.com/docs/ar/)版本
- **开发者：**[REST API 参考](https://kamrapms.com/docs/api-reference)、[Postman 集合](https://kamrapms.com/docs/kamra.postman_collection.json)、[Kamra 工作原理](https://kamrapms.com/docs/how-it-works)
- **为什么做 Kamra，以及我们如何获得资金：**[kamrapms.com/why-kamra](https://kamrapms.com/why-kamra/) 和 [kamrapms.com/how-kamra-makes-money](https://kamrapms.com/how-kamra-makes-money/)
- **缺陷与想法：**[GitHub issues](https://github.com/Kamra-PMS/kamra-pms/issues)
- **邮件：**[hello@kamrapms.com](mailto:hello@kamrapms.com)

## 安全

请私下报告漏洞，不要提交公开 issue。见 [SECURITY.md](SECURITY.md)。

## 参与贡献

欢迎提交 issue 和 PR。请从 `develop` 分支开出你的分支，使用 [Conventional Commits](https://www.conventionalcommits.org/)，并把任何国家特定的内容放进对应国家的包，而不是核心代码。完整指南（包括后端修复所需的 eval 检查）见 [CONTRIBUTING.md](CONTRIBUTING.md)。

### 快速开始（开发）

```bash
bench init --frappe-branch v16.55.0 frappe-bench && cd frappe-bench
bench get-app payments --branch version-16
bench get-app kamra https://github.com/Kamra-PMS/kamra-pms
bench new-site kamra.localhost --admin-password admin
bench --site kamra.localhost install-app kamra
bench serve --port 8000
cd apps/kamra/frontend && npm install && npm run dev   # 界面热重载在 :5173
```

更多内容见 [docs-dev.md](docs-dev.md)。

## 许可与商标

代码为 **Apache-2.0**：可自由使用、修改、托管和销售，也可用于专有产品，但须按许可证要求保留署名，并享有其中的专利保护。此次变更之前发布的版本仍为 AGPL-3.0。Kamra 的名称与标志受 [TRADEMARK.md](TRADEMARK.md) 保护：可自由运行和转售 Kamra，可在我们的标志旁展示你自己的酒店或合作伙伴标志，但修改过的分支需使用自己的名称。说明见 [Kamra is Apache-2.0](https://kamrapms.com/docs/apache-2.0)。

---

## 贡献者

感谢每一位写过代码、翻译过界面、从前台报告过问题，或负责任地披露过安全问题的人。正因为有这些工作，Kamra 才成为更好用的酒店系统。同样的名单也在文档站点上：[贡献者](https://kamrapms.com/docs/contributors)。

**国家包与本地化**

- [@ricardocasares](https://github.com/ricardocasares)：阿根廷国家包与 Mercado Pago 支付链接
- [@SandroG1977](https://github.com/SandroG1977)：巴西国家包、葡萄牙语（pt-BR）员工界面与葡萄牙语措辞审校；节假日套餐、多房间预订，以及 MCP 房价与套餐工具
- [@ernestoruiz89](https://github.com/ernestoruiz89)：西班牙语员工界面、尼加拉瓜国家包、国际客人电话前缀、助手使用物业货币，以及 MCP OAuth 发现修复
- [@baiyu0616a](https://github.com/baiyu0616a)：简体中文员工界面与酒店用语修订
- [@andreasnewuser](https://github.com/andreasnewuser)：完整的德语翻译，以及对德语字符串的母语审校
- [@CymonMachera](https://github.com/CymonMachera)：斯瓦希里语员工界面
- [@mfkaptan](https://github.com/mfkaptan)：土耳其语员工与客人界面，以及空房与免费需求的分开用词
- [@RyusakiChan](https://github.com/RyusakiChan)：前台界面的泰语用词
- [@caseylee-TC](https://github.com/caseylee-TC)：《[编写国家包](https://kamrapms.com/docs/write-a-country-pack)》教程

**前厅与酒店运营**

- [@kentrick22](https://github.com/kentrick22)：印尼语；餐厅收银、库存、预订、账务、客房清洁与登录相关的数十项已合并改动
- [@Kruthikagowda12](https://github.com/Kruthikagowda12)：AioSell 渠道管理器、客房清洁、团队分房单、卡纳达语、财政事件登记，以及多项前台修复
- [@pmwanje2](https://github.com/pmwanje2)：物业范围与库存修复、经理速报、客人姓名、以冲销行作废、撤销当日入住，以及酒店自己的名称与标志
- [@madhukarah](https://github.com/madhukarah)：营业点账单按含税入账、停用房不计入可售、在住客人自己的账单保持打开，以及提前到店改到当天
- [@ShaikhAmerPasha](https://github.com/ShaikhAmerPasha)：已保存预订保留优惠券、入账校验、作废需填写原因、预订时分配房间、退房时多种付款方式、预订时间，以及刷卡记录卡组织
- [@Mohammed-Muneef](https://github.com/Mohammed-Muneef)：洗衣、厨房显示、库存与配方、菜单导入，以及证件校验
- [@muneef-m](https://github.com/muneef-m)：洗衣取衣，以及厨房出单时扣减的库存配方
- [@faresalslahi-collab](https://github.com/faresalslahi-collab)：预订客人及房间汇总
- [@monlex13](https://github.com/monlex13)：非 UTC 时区下可用日期仍落在正确的一天
- [@michakfromparis](https://github.com/michakfromparis)：只写了房间号的住宿计入该房间自己的可售单元
- [@msranjana](https://github.com/msranjana)：带手动、建议与自动驾驶模式的内置引擎，以及时间轴、预订窗口和团队业绩的新截图
- [@vyuhahq](https://github.com/vyuhahq)：取消风险、超订水平与团队提货建议，以及 Frappe 17 上的邮箱设置

**财务、账务与报表**

- [@neerajkalwani](https://github.com/neerajkalwani)：酒店电话、客房挂账与散客的康乐税，以及按货币自身小数位计算的附加费
- [@davidcelekli](https://github.com/davidcelekli)：跳过争议账单与冲销收款的应收催收顺序，以及酒店首笔销售之前的预测间夜
- [@leishen8806](https://github.com/leishen8806)：整单位货币的税费舍入用例与测试
- [@skavenger06-hash](https://github.com/skavenger06-hash)：团队押金与直接结算的付款参考号
- [@Shivani193](https://github.com/Shivani193)：经理速报趋势表的可排序列

**集成、AI 与平台**

- [@diegolweb](https://github.com/diegolweb)：Channex 只发送有变化的日期、国家包可提供汇率、补齐西班牙语前台文案、日用房时间，以及电话或邮箱被拒绝时仍保留 OTA 订单
- [@Himanshu72](https://github.com/Himanshu72)：AioSell webhook 校验、多房间税费、佣金与到店付款
- [@ankit-sharmx](https://github.com/ankit-sharmx)：Frappe payments 依赖升到 v16
- [@jperla](https://github.com/jperla)：AI 提供商预设中的 TrustedRouter

**报告、审校与安全**

也感谢 [@lhertig](https://github.com/lhertig)、[@atomic-glitch](https://github.com/atomic-glitch)、[@ali-qa-sudo](https://github.com/ali-qa-sudo)、[@omar99elnemr](https://github.com/omar99elnemr)、[@Syzygy2048](https://github.com/Syzygy2048)、[@GashawKB](https://github.com/GashawKB)、[@augustinussent](https://github.com/augustinussent)、[@superd0g](https://github.com/superd0g) 和 [@yuzzihe](https://github.com/yuzzihe)，他们的报告促成了修复；并感谢 [@archnexus707](https://github.com/archnexus707) 与 [@kta1kri](https://github.com/kta1kri) 负责任地报告安全问题。

想帮忙？请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，提交 pull request，或到 [Discussions](https://github.com/Kamra-PMS/kamra-pms/discussions) 打个招呼。

---

*Kamra 意为"房间"。我们标志里的那扇门，是故意开着的。*
