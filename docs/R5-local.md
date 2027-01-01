# SkillPath R5 本地使用指南

本目录是 S0–S7 和后续五轮复验的应用版本。R5 沿用 R4 的应用代码，增加的是恢复对账、性能实测、交付检查和回退资料。当前仅适合隔离演示与测试，正式发布验收未通过。

**从 GitHub 克隆本分支时**，请优先阅读[全新环境启动与试点开通说明](../Assignment3-R5/03-Prototype-原型/README.md)。下方的自动登录和免 Docker 体验仅适用于已安装本机专用运行环境的演示电脑。

## 打开哪个文件

| 需要做的事 | 位置 |
|---|---|
| 启动当前网页演示 | 根目录的 [启动新版演示.cmd](../启动新版演示.cmd)，本机已配置自动登录 |
| 查看前端、后端和课程数据 | [frontend/src](../frontend/src)、[backend/app](../backend/app)、[data](../data) |
| 检查交付资料 | [Assignment 3 交付目录](../Assignment3-R5/README.md)，也可下载本分支后打开 `Assignment3-R5/index.html`。 |
| 了解产品设计 | [当前产品设计](01-product-design.md)、[学习效果评估](learning-assessment.md)、[系统架构](03-architecture.md) |

## 本机已配置的演示环境

在已配置的 Windows 电脑上，进入项目根目录，按需要双击以下文件。Chrome 或 Edge 会用独立的临时浏览器窗口打开本机页面，通过正常登录流程进入演示账号。账号密码只从当前 Windows 用户的本地目录读取。

| 要做的事 | 双击文件 |
|---|---|
| 直接看示例计划 | [启动新版演示.cmd](../启动新版演示.cmd) 自动登录 `planner`，可查看分析销售数据、合并 Excel 月报两个目标。 |
| 自己创建第一个目标 | [体验空白账号.cmd](../体验空白账号.cmd) 自动登录 `learner`。该账号首次使用时为空，之后保留进度。 |
| 结束本机演示 | 先保存学习内容，关闭演示窗口，再双击 [停止新版演示.cmd](../停止新版演示.cmd)。停止服务后保留数据库。 |

- 两个合成账号均已开通新版六组导航。同机再次打开启动入口会复用正在运行的服务。普通浏览器访问 [本机首页](http://127.0.0.1:5173/) 时需要单独登录。
- 本机使用项目目录下的 Node.js 24、npm、uv、Python 3.12 和 PostgreSQL 17。仅监听本机的 5173、8000、55432 端口。采用 R5 已校验的前端构建 `frontend/dist`。更改前端源码后需要重新构建才能在此入口看到变化。
- 演示数据库位于 `%USERPROFILE%\.skillpath\skillpath-demo-v01\postgres17`。本机运行工具、凭据、临时浏览器资料和数据库均不随源码包分发。请勿删除这些本机数据库与凭据文件，或在本机演示运行时同时启动 Docker 版本。
- 在项目目录运行 `& ".\启动新版演示.cmd" --check` 可查看本机依赖与服务状态。仅运行服务时使用 `--start`。日常启动不会重建数据库或自动执行升级。
- 这个环境只用于合成数据演示，外部 AI 未启用。不要输入真实个人资料或工作数据。

## 其他电脑首次使用源码包

下面介绍使用 [ops/start.ps1](../ops/start.ps1) 启动标准 Docker 演示的方式。本机已配置的演示无需执行这些步骤。

1. 在 Windows 上准备 Docker Desktop（启动 Linux 容器及 Compose）、Python 3.12、uv、Node.js 24 和 npm。首次安装依赖可能需要网络。模型密钥可留空。
2. 只检查本机工具时，在项目根目录运行下方第一条命令。它不会建库。演示使用 5173、8000 和 55432 端口。确认环境就绪后双击新版入口，或运行下方第二条命令。
3. 等 API 启动后，打开 [本机首页](http://127.0.0.1:5173/)。演示账号 `learner` 适合空白起步，`planner` 用于双目标排程。在本人电脑上按 [README 的演示账号说明](../README.md#run) 读取密码。不要把凭据放入交付包。
4. 用 Ctrl+C 停止前后端。数据库使用独立的 Docker 卷。保留卷和本机凭据可继续上次演示。

```powershell
& ".\启动新版演示.cmd" --check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\start.ps1 -Environment demo
```

**已有演示库时**，先按[升级和还原说明](m6-operations.md#upgrade)停写、备份、在独立副本验证恢复后再升级。启动与 `-PrepareOnly` 都会调用数据库迁移。当前迁移头是 `0031_practice_resume`。曾运行早期 0031 试验版本的库需要单独复核草稿名称约束。相同版本号不会自动修复早期定义。不要直接改版本号或清空数据卷。

## 其他环境的普通账号与新版试点

普通账号保留原流程。演示员如需核对新版，在服务启动后另开 PowerShell，进入项目根目录。以下命令只查看指定的合成演示账号。

```powershell
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath .\.env.demo.v01).Path
$env:PYTHONUTF8 = '1'
Push-Location -LiteralPath .\backend
try {
    & .\.venv\Scripts\python.exe -m app.manage pilot status learner
} finally {
    Pop-Location
}
```

仅在需要启用试点时，核对库名 `skillpath_demo_v01`、账号 `learner` 和它的公开编号。若返回未入组，在同一 PowerShell 里运行以下命令，输入核对过的编号。此步骤会更改该演示账号的试点设置，请勿对真实用户使用。

```powershell
$publicId = Read-Host '输入已核对的 learner 公开编号'
Push-Location -LiteralPath .\backend
try {
    & .\.venv\Scripts\python.exe -m app.manage pilot enroll learner --confirm $publicId
} finally {
    Pop-Location
}
```

已经可写的账号无需再次开通。已入组账号如需停写或恢复，可在核对当前状态后将操作名 `enroll` 换成 `pause` 或 `resume`。重新登录后，试点账号可看到首页、发现与探索、我的学习、学习资源、回顾与成长、个人设置六组导航。操作命令仅适用于本地 demo 或 test 库。

## 如何核对功能

- 在「发现与探索」选择合并 Excel 月报，起点设为已经能读表，材料设为仅中文。剩余五步从统一表头开始，可直接看示例。第 01 组纠正漏算后合计 250 元，03 与 04 两个输入包一起使用时合计 235 元。
- 保存第 04 组解法，临时查看第 01 组或字典，重新登录，从首页继续，仍应打开第 04 组。跨登录保留输入需要主动保存或保留草稿。
- 浏览记录默认保留 14 天，可改 30 天。共享任务按目标独立勾选，个人学习时长仅计一次。计时按本地结算日，补录按指定日期。待规划目标允许直接达成或归档。

## 仍需注意

原生还原后须核对停写权限与已删除请求的回执。六轮测试中工作台和保存记录的 P95 均超过 500 毫秒。高速连续下载可能缺件，演示可用单文件练习总包。C4、R4 等标题仍有语言误判风险。生产网关、Linux 权限、异机恢复、正式监测和教学签认尚未完成，真人观察继续暂缓。
