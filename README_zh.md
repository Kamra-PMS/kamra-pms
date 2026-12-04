<p align="center">
  <img src="https://www.anvirexmoranta.com/assets/logo-D0UYuP-7.png" width="160" alt="ANVIREX MORANTA" />
</p>

<h1 align="center">ANVIREX MORANTA</h1>

<p align="center">
  <b>面向酒店、度假村、别墅及服务式住宿的物业管理平台。</b><br/>
  将预订、前台、客房清洁、账务、报表和宾客服务整合在一个系统中。
</p>

<p align="center">
  <a href="https://www.anvirexmoranta.com/">官方网站</a> ·
  <a href="https://github.com/ANVIREXMORANTA-HOLDING-PRIVATE-LIMITED/kamra-pms-updated">源代码仓库</a> ·
  <a href="README.md">English</a>
</p>

## 产品功能

- 预订、房态、前台、宾客入住与退房。
- 客房清洁、房间状态、宾客请求和任务流程。
- 账单、付款、财务及运营报表。
- 预订引擎、渠道集成和多物业运营。
- AI 辅助工作流及受权限管理的 API/MCP 访问。

本应用基于 Frappe 和 React 构建。面向客户的产品名称为 **ANVIREX MORANTA**，并统一使用上方官方网站和官方标志。

## 安装

当前仓库默认分支为 `develop`。为兼容现有站点、导入路径、路由和数据库迁移，内部 Frappe 应用标识仍为 `kamra`；它只是技术标识，不是面向客户展示的产品名称。

```bash
bench get-app kamra https://github.com/ANVIREXMORANTA-HOLDING-PRIVATE-LIMITED/kamra-pms-updated --branch develop
bench --site your-site install-app kamra
```

安装后访问 `/kamra` 并完成应用设置。除非已规划并测试完整迁移，否则请保留现有应用标识和路由。

## 品牌规范

- **名称：** ANVIREX MORANTA
- **网站：** https://www.anvirexmoranta.com/
- **标志：** https://www.anvirexmoranta.com/assets/logo-D0UYuP-7.png

登录页、应用导航、Frappe 应用启动器、浏览器标题与图标、PWA 元数据、邮件模板及公开文档均应使用此品牌。

## 许可证与声明

本仓库现有许可证及所有第三方声明继续有效。修改或分发软件时，请按适用许可证保留上游版权声明、依赖许可证及必要署名。
