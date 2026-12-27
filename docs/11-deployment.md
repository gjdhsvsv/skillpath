# SkillPath 部署与运行说明

| 文档属性 | 内容 |
| --- | --- |
| 设计基线 | V1.0 · 第十一阶段 · 对应讨论 11.1～11.4 |
| 使用对象 | Windows 本地开发者、课堂演示人员、Linux 单机部署与维护人员 |
| 范围 | 本地可演示，提供 Linux 单机受邀运行方案。课程验收无需购买服务器、域名或付费模型 |
| 交付状态 | V0.1 按[本机启动说明](../README.md#run)运行。[M2](m2-verification.md#tongji)曾完成 1 次真实目标解析。[M5](m5-verification.md)包含可选的[本机 Worker](#review-worker)，使用合成响应验证。完整 Compose 与 Linux 运维仍为 V1.0 设计 |
| 设计依据 | [首版范围](02-SRS.md#scope) · [部署架构](03-architecture.md#deployment) · [数据保留](05-database-design.md#retention) · [接口与会话](06-api-design.md#access) · [AI 服务](07-ai-design.md#budget) · [验收与恢复](10-test-plan.md#safety) |

**阅读索引**　[环境](#environments) · [目录与配置](#configuration) · [Compose](#compose) · [初始化](#bootstrap) · [本地开发](#development) · [课堂演示](#demo) · [Linux 部署](#production) · [AI 服务](#ai) · [监控与清理](#operations) · [备份](#backup) · [升级与回退](#upgrade) · [故障恢复](#recovery) · [验收](#checks)

## 1. 选择运行环境 <a id="environments"></a>

![本机开发、课堂演示与正式受邀运行的部署拓扑](diagrams/07-deployment.svg)

[放大查看部署架构](diagrams/07-deployment.svg)

| 用途 | 如何启动 | 数据与网络边界 | 入口 |
| --- | --- | --- | --- |
| Windows 开发 | Vite、FastAPI 在本机启动，Docker 运行 PostgreSQL。M2 同步解析不启动 Worker | 独立开发库。数据库仅映射到本机回环地址 | [开发步骤](#development) |
| 自动化测试 | 独立测试配置、测试库和数据卷。按测试层次启动必要进程 | 使用合成数据，默认模拟外部服务。不得连接开发、演示或正式库 | [测试环境](10-test-plan.md#fixtures) |
| 本地演示 | V0.1 用[本机进程和演示库](#prototype)。V1.0 用 [Docker Compose](#demo) 启动四个常驻服务 | 仅本机访问，账号和数据与开发库隔离。无密钥也能走规则流程 | [样本说明](#bootstrap) |
| Linux 受邀运行 | 同一组服务，使用固定版本镜像和独立持久卷 | Nginx 提供 HTTPS，后端和数据库只在部署网络内访问。启用异机备份和独立告警 | [正式部署](#production) |

### 1.1 运行前准备

- 开发机准备 Git、Docker 与 Compose、Python、uv、Node.js 和 npm。演示机使用 Docker 与 Compose，并准备源码构建所需依赖或提前构建的本地镜像。离线演示须提前验证镜像和样本均可用。
- Linux 运行机准备 Docker 与 Compose、Bash、受保护的配置目录、可写持久卷、定时任务和独立备份目的地。在线开放时准备站点地址与可信 TLS 证书。另备恢复凭据和一台能进行隔离恢复的机器。
- 建议开发起点为 Python 3.12、Node.js 24、PostgreSQL 17。实现时用项目版本声明、依赖锁文件、数据库主版本和镜像摘要固定实际组合。系统升级与数据库主版本升级分别演练。示例中的端口、目录、清理批量和告警阈值均可按部署条件校准。
- [性能基准](10-test-plan.md#performance)使用 4 vCPU、8 GiB 内存和 SSD 的单机。它是压测起点。实际容量需计入数据库、历史版本、日志、备份缓冲和恢复空间并通过测量确认。

运行命令前先定位仓库根目录。示例中的 PowerShell 分步执行，外部程序退出码非零时停止并查看原因。Linux 示例在同一 Bash 会话执行。不得把测试或演示凭据带到正式环境。

## 2. 目标目录与配置归属 <a id="configuration"></a>

### 2.1 实现阶段的目录约定

```text
skillpath-srs/
├── frontend/                       Vue 3、Vite、package-lock.json
├── backend/                        pyproject.toml、uv.lock、alembic.ini
│   ├── app/                        main、worker、manage 入口及业务模块
│   └── migrations/                 Alembic 迁移
├── data/
│   ├── seed/python/                审核通过的公共内容和预设目标
│   ├── demo/                       三个合成学习档案与示例活动
│   └── test/                       自动化、压力和故障演练样本
├── deploy/                         镜像构建说明与 Nginx 配置
├── ops/                            首次准备、演示、发布、备份与恢复工具
├── compose.yaml                    公共服务、持久卷和内部连接
├── compose.dev.yaml                本机数据库映射
├── compose.demo.yaml               本地构建与回环地址入口
├── compose.prod.yaml               正式 HTTPS、持久化和运行保护
├── .env.example                    配置名称与无敏感信息的示例
├── docs/                           设计与维护说明
└── README.md                       安装与最短运行路径
```

正式配置、凭据、日志和备份放在仓库外。构建上下文排除本地环境文件、凭据、转储和用户导出包。正式镜像不包含演示账号和测试数据。公共内容与发布版本一起校验，个人数据只存在于授权环境。

### 2.2 三层配置

| 归属 | 配置内容 | 更改和生效 |
| --- | --- | --- |
| 部署人员 | 环境、站点地址、数据库、模型地址白名单、凭据位置、镜像、证书、备份目的地 | 通过环境文件、受保护目录与部署工具提供。更改后只重建受影响的服务 |
| 系统管理员 | 系统 AI 开关、服务商与允许的模型、用量预算、计价、模板版本 | 管理页面重新核验敏感操作，按版本提交，记录变更。数据库只存密钥引用 |
| 学习者 | 个人 AI 开关、用途与数据授权、群体统计、偏好、主题、作息 | 个人设置立即生效。一个场景的授权不扩展到另一个场景 |

外部请求必须同时满足部署允许、系统启用、本人授权、来源仍有效和预算充足。任一条件不满足时使用相应的规则或手动入口。M2 采用[单一部署配置](#tongji)，不开放模型管理页面。

### 2.3 环境变量约定

变量名是本阶段提出的配置接口。带 FILE 或 DIR 的值指向文件或目录。宿主机路径由 Compose 挂载，容器内使用固定路径。Compose 变量替换与应用进程读取配置分开处理，只向需要的服务注入对应字段。参考 [Compose 环境变量替换](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)和[服务密钥挂载](https://docs.docker.com/compose/how-tos/use-secrets/)。

| 配置项 | 初值或示例 | 校验规则 |
| --- | --- | --- |
| APP_ENV | dev、test、demo、prod | 必选。与 Compose 项目名、数据库和数据卷核对，环境不符停止操作 |
| SITE_ORIGIN | http://127.0.0.1:8080 | 浏览器唯一受信来源。正式环境要求站点 HTTPS 地址 |
| DB_HOST、DB_PORT | 容器内 db、5432，本机开发 127.0.0.1、55432 | 本机映射端口与内部端口分别配置 |
| DB_NAME、DB_USER | skillpath_demo、skillpath_app | 每环境不同数据库，运行账号不承担建库与迁移 |
| SP_SECRET_DIR | 演示机用户私有目录，Linux 示例 /etc/skillpath/secrets | 存放 pg_admin、db_password 等受保护文件。管理员引导凭据单独准备 |
| DB_PASSWORD_FILE | 容器内 /run/secrets/db_password | Web 和 Worker 读取本环境运行账号密码，开发时填本机路径 |
| SP_BACKEND_IMAGE、SP_GATEWAY_IMAGE | 本地演示标签或正式镜像摘要 | Web、Worker 和初始化工具共用后端发布版本，网关内含配套的前端构建产物 |
| SP_GOAL_AI | M2 默认关闭 | 仅 demo 进程显式设为 1 时检查[同济平台配置](#tongji)。测试使用本地模拟 |
| SP_DIFFICULTY_AI | M5 默认关闭 | 仅 demo 的 Web 和独立 Worker 均显式启用时才可走完[困难分析](#review-worker)，与目标解析分开 |
| AI_MODE | V1.0 设计值 rules、mock、real | 默认 rules。正式环境拒绝 mock。real 缺少有效配置时停用外部调用并提示管理员 |
| SP_KEY_DIR | V1.0 宿主机受保护的模型密钥目录 | 只有真实模式需要。密钥不可写入前端、普通环境模板或数据库正文 |
| SP_STATUS_DIR | Linux 示例 /var/lib/skillpath/status | 仅放脱敏状态摘要，供后台读取。不得挂载 Docker 控制套接字 |
| BACKUP_TARGET、BACKUP_RECIPIENTS_FILE | 异机备份位置、备份加密接收方公钥文件 | 仅备份工具使用。解密凭据独立保管，不能随同备份一起存放 |
| DECISION_TARGET、ALERT_TARGET | 独立恢复记录位置、受限告警目的地 | 正式环境配置。只发送必要事件和运行摘要，禁止发送日志原文 |

环境文件只存配置与引用。普通诊断输出使用脱敏摘要，不能将完整环境变量、配置展开结果、登录凭据或私人学习材料粘贴进工单。

## 3. Compose 服务与网络 <a id="compose"></a>

沿用四个常驻服务。额外的 setup 只在部署时按需运行，负责建库角色、迁移、初始化和离线核对。它与 Web、Worker 使用相同版本的业务代码。日常进程只拿运行账号，数据库初始化密码仅给数据库和受控的一次性工具。运行目录、镜像入口和挂载位置由后续实现落实。

### 3.1 公共定义

下列为 compose.yaml 的设计样例，使用镜像作为输入。开发时仅启动 db，其余服务直接运行在 Windows 本机。即使仅启动一个服务，也要为配置解析提供完整的非敏感变量。正式发布清单还应锁定数据库镜像摘要。

```yaml
x-backend: &backend
  image: "${SP_BACKEND_IMAGE:?set SP_BACKEND_IMAGE}"
  environment:
    APP_ENV: "${APP_ENV:?set APP_ENV}"
    SITE_ORIGIN: "${SITE_ORIGIN:?set SITE_ORIGIN}"
    DB_HOST: db
    DB_PORT: "5432"
    DB_NAME: "${DB_NAME:?set DB_NAME}"
    DB_USER: skillpath_app
    DB_PASSWORD_FILE: /run/secrets/db_password
    AI_MODE: "${AI_MODE:-rules}"
  secrets: [db_password]
  depends_on:
    db:
      condition: service_healthy
  restart: unless-stopped

services:
  db:
    image: postgres:17
    environment:
      POSTGRES_DB: "${DB_NAME:?set DB_NAME}"
      POSTGRES_PASSWORD_FILE: /run/secrets/pg_admin
    secrets: [pg_admin]
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d \"$$POSTGRES_DB\""]
      interval: 5s
      timeout: 3s
      retries: 12
    restart: unless-stopped

  setup:
    <<: *backend
    profiles: [ops]
    restart: "no"
    secrets: [pg_admin, db_password]
    command: ["python", "-m", "app.manage", "bootstrap"]

  web:
    <<: *backend
    command: ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
    healthcheck:
      test: ["CMD", "python", "-m", "app.manage", "check-web"]
      interval: 10s
      timeout: 5s
      retries: 6

  worker:
    <<: *backend
    command: ["python", "-m", "app.worker"]
    healthcheck:
      test: ["CMD", "python", "-m", "app.manage", "check-worker"]
      interval: 15s
      timeout: 5s
      retries: 4

  nginx:
    image: "${SP_GATEWAY_IMAGE:?set SP_GATEWAY_IMAGE}"
    depends_on:
      web:
        condition: service_healthy
    restart: unless-stopped

volumes:
  pgdata: {}

secrets:
  pg_admin:
    file: "${SP_SECRET_DIR:?set SP_SECRET_DIR}/pg_admin"
  db_password:
    file: "${SP_SECRET_DIR:?set SP_SECRET_DIR}/db_password"
```

数据库健康检查只验证可连接性。check-web 另查运行账号能否读取必要表、迁移是否匹配。check-worker 核对本进程的最近轮询心跳和数据库可用性。不能把「当前队列为空」误报为 Worker 停止。服务依赖和等待行为见 [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)和 [up 命令](https://docs.docker.com/reference/cli/docker/compose/up/)。

### 3.2 环境覆盖文件

**compose.dev.yaml** 只向本机开放数据库，测试实例另用项目名、数据库、卷和独立映射端口。

```yaml
services:
  db:
    ports: ["127.0.0.1:55432:5432"]
```

**compose.demo.yaml** 在本机提供演示入口。演示工具在启动前按相同标签构建或加载双镜像。真实模型演示需要时再显式增加专用的演示密钥挂载，不能使用正式目录。

```yaml
services:
  nginx:
    ports: ["127.0.0.1:8080:80"]
```

**compose.prod.yaml** 将 HTTPS 交给 Nginx。密钥目录为 Web 专用写入位置，Worker 只读。两个进程只通过受控引用读取本环境的密钥。

```yaml
services:
  nginx:
    ports: ["443:443"]
    volumes:
      - /etc/skillpath/tls:/etc/nginx/tls:ro
      - /etc/skillpath/nginx.conf:/etc/nginx/conf.d/default.conf:ro
  web:
    volumes:
      - "${SP_KEY_DIR:?set SP_KEY_DIR}:/run/skillpath/keys"
      - "${SP_STATUS_DIR:?set SP_STATUS_DIR}:/run/skillpath/status:ro"
  worker:
    volumes:
      - "${SP_KEY_DIR:?set SP_KEY_DIR}:/run/skillpath/keys:ro"
```

相同环境的所有命令保持同一项目名、同一份环境文件及相同覆盖文件顺序。环境分别使用 skillpath-dev、skillpath-test、skillpath-demo 和 skillpath-prod，持久卷由项目隔离。V0.1 在 demo 下使用独立项目 skillpath-demo-v01，避免与完整演示共用卷。避免固定全局卷名。数据库端口映射只写在开发覆盖文件，不把开发文件叠加到正式环境。

### 3.3 代理与入口

- Nginx 提供 Vue 构建产物。前端路由刷新返回应用入口，/api/ 下的请求保留完整路径转到 http://web:8000，不把 API 错误改成 HTML。Vite 开发代理使用 http://127.0.0.1:8000。
- 正式站点校验来源，按[会话设计](06-api-design.md#access)启用安全 Cookie 和写请求的 CSRF 校验。回环 HTTP 开发和演示使用独立本机 Cookie 配置。正式环境默认关闭公开交互文档。用户在浏览器直接打开外部材料。
- 交互式助手启用后，仅流式响应路径 /api/v1/assistant/responses 关闭代理响应缓冲，验证首段有效内容、断流状态和超时。普通异步分析继续通过作业状态接口查询。
- 建议增加容器内 /livez 和 /readyz。前者只表示进程可回应，后者检查核心依赖和版本。外部模型不可用时报告降级，保留规则功能。匿名探针只返回状态码与简短状态，不泄露连接参数或异常栈。网关另查实际首页与 /api/v1/ 的转发效果。

## 4. 首次启动与初始数据 <a id="bootstrap"></a>

### 4.1 初始化顺序

首次运行先检查环境、镜像和数据库目标。启动 db 后只运行一次部署工具，成功后才启动 Web、Worker 和 Nginx。初始化工具持有该环境的部署锁，重入时直接返回「已有部署正在运行」。普通容器重启不会自动导入数据或重设密码。

| 顺序 | 初始化工具执行的工作 | 失败或重复执行 |
| --- | --- | --- |
| 1 | 检查环境名、数据库名、卷标识、发布版本、可连接性和已有迁移版本 | 正式环境拒绝演示导入、模拟模式、回环来源与缺少关键凭据的配置。遇到已有未知库停止 |
| 2 | 通过受控连接建立或复核应用角色和权限，按版本运行 Alembic 迁移，检查当前版本 | 检查是否已经应用。迁移出错保留诊断，不能跳过失败版本开放入口 |
| 3 | 若为空库，由部署人员创建首位管理员。正式环境通过交互式隐藏输入设置密码 | 已有管理员时不改密码、不添账号。已有业务数据但管理员异常缺失时进入人工恢复流程 |
| 4 | 校验随发布提供的公共数据清单、版本、关联和管理员审核依据，展示差异。本人确认导入已审内容 | 缺引用、重复或依赖成环时报告文件和记录，整批拒绝。未审核内容仅作为审核候选 |
| 5 | 仅 demo 环境可显式指定演示样本。prototype 导入空白和双目标两个学习者，full 导入第 4.3 节的三位学习者。未指定则不导入 | 按样本标识去重，重复运行不重置进度。dev、test、prod 拒绝演示样本，测试夹具只进独立测试库 |
| 6 | 写入必要版本和结果摘要，复核角色、内容计数、前置与关联，再检查进程就绪 | 记录新增、跳过、冲突和待审核的数量。验证失败不宣布部署成功 |

数据库容器的首次建库配置和应用的业务初始化分开。已有数据卷不会因修改环境文件就安全地轮换数据库密码。密码轮换由受控操作同步更新角色和引用，并验证新连接。参考 [PostgreSQL 官方镜像的初始化和凭据选项](https://hub.docker.com/_/postgres)与 [Alembic 迁移教程](https://alembic.sqlalchemy.org/en/latest/tutorial.html)。

### 4.2 首批 Python 内容

先由 AI 辅助整理，人工核对课程来源、可访问性、语言、费用、知识和目录。发布时纳入版本化数据包。首次启动不向模型请求生成知识库，也不复制第三方课程正文或视频。只登记允许使用的链接、元数据和已审映射。

| 方向 | 目标知识点数 | 目标资源数 | 两个预设目标 |
| --- | ---: | ---: | --- |
| Python 编程基础 | 35～45 | 6～10 | 从零学习 Python、有编程基础快速入门 |
| 办公自动化 | 15～20 | 4～6 | 合并 Excel 月报、批量整理与重命名文件 |
| 数据分析 | 20～30 | 5～8 | 使用 Pandas 分析销售、制作基础可视化图表 |
| 网络数据获取 | 10～15 | 3～5 | 处理公开网页数据、调用公开 API 整理数据 |
| 规划合计 | 80～110 | 18～29 | 共 8 个目标模板 |

课程、教材或项目按一份资源计算，章节和实践步骤另计。表中为建设目标，导入报告分别列出各方向引用数与全库去重数。共用的「读取表格」只保存一份知识节点。每个主要阶段应能指向可核实的材料或明确说明缺口。容量测试里的 5,000 份合成资源不进入公共推荐库。

| data/seed/python/ 下的文件 | 内容与校验 |
| --- | --- |
| topics.json | 领域、稳定知识编码、名称、说明、难度和估时。同领域编码唯一 |
| dependencies.json | 起点、终点、关系类型。必要前置无自环、无环路，引用必须存在 |
| resources.json | 包内稳定资源编码、名称、来源、类型、语言、费用和审核信息。实体教材可无链接 |
| resource-items.json | 资源编码、章节编码、父项、顺序、估时和定位信息。父项属于同一资源，目录无环 |
| mappings.json | 已知章节与知识编码的对应关系、覆盖范围和使用建议 |
| goals.json | 八个预设入口的标题、类型、完成条件、所需知识和阶段成果。选择后才按本人情况建立目标 |

**重复导入。** 发布清单记录数据包版本和文件校验值。知识按领域与编码匹配，公共资源的稳定编码写入 metadata，章节编码保留在 locator，导入过程在同一部署锁下检查唯一性。相同版本已成功时跳过。若同版本内容发生变化，拒绝覆盖并请求新版本。管理员修改过的条目、已下架资源和删除冲突只列差异，不能通过重启重新发布。新版本走[公共资源审核](06-api-design.md#api6)，保留已使用的标识和历史快照。目标模板由发布数据包提供，读取模板不会批量创建个人目标。

### 4.3 演示与正式数据隔离

V0.1 只用下表前两位学习者和[月报样本](v0.1-implementation-plan.md#fixtures)。V1.0 使用完整演示数据。两套样本分库保存，不在已有数据上切换样本。

| 合成学习者 | 初始状态 | 演示动作 |
| --- | --- | --- |
| 新手 | 无正式目标，允许跳过档案 | 选预设、看路线与主资源，决定是否安排时间 |
| 多目标学习者 | 销售分析和月报合并，含共享读表和锁定任务 | 取消本周二，检查预算、差异、拒绝和确认 |
| 持续学习者 | 已有学习位置、学习记录、知识依据和两次困难反馈 | 续学、查看补充建议和统计。增强报告未交付时展示基础分析 |

演示工具为本次样本中的学习者和独立演示管理员生成本机访问凭据，只在受控交互中交付给演示者，不把共享默认密码写入仓库。数据时间以演示周为基准生成，另保留固定日期供[回归测试](10-test-plan.md#rules)。需要重做演示时选择新的演示项目、独立卷和空闲端口，保留原演示数据。

## 5. Windows 本地开发 <a id="development"></a>

以下 PowerShell 命令以仓库根目录为起点。V0.1 常规启动使用 [ops/start.ps1](../ops/start.ps1)，模型默认关闭。准备脚本 ops/prepare.ps1 生成环境专属配置与凭据引用，保留已有内容。开发 CLI 从 SP_ENV_FILE 读取本机设置。演示库映射到 127.0.0.1:55432，容器内的 db:5432 仅在 Compose 网络中解析。

### 5.1 第一次准备 <a id="prototype"></a>

**V0.1 从这里启动。** 使用 demo 配置、skillpath-demo-v01 项目、独立卷与 skillpath_demo_v01 库。只借用 compose.dev.yaml 将数据库映射到本机，本机准备脚本生成 .env.demo.v01，APP_ENV 为 demo，SITE_ORIGIN 为 http://127.0.0.1:5173。先确认端口空闲。

```powershell
docker compose version
uv --version
node --version
npm --version
& .\ops\prepare.ps1 -Environment demo
$LocalCompose = @('-p','skillpath-demo-v01','--env-file','.env.demo.v01','-f','compose.yaml','-f','compose.dev.yaml')
docker compose @LocalCompose config --quiet
docker compose @LocalCompose up -d --wait db
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath '.env.demo.v01').Path
Push-Location -LiteralPath 'backend'
uv sync --locked
uv run --locked python -m app.manage bootstrap --sample prototype
uv run --locked alembic current
Pop-Location
npm --prefix frontend ci
```

按第 4.1 节初始化，仅此时读取受保护的管理凭据。首次领取两个学习者的本机凭据。重复初始化应跳过已有样本，保留登录凭据和学习记录。普通 Web 与 Worker 使用运行账号。锁文件不匹配时先核对项目版本，避免在验收环境临时升级依赖。参考 [uv 的依赖锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/)。

**普通开发库**沿用相同步骤，将第 5.1、5.2 节使用的环境、项目、文件和库名分别换成 dev、skillpath-dev、.env.dev 和 skillpath_dev，去掉 `--sample prototype`，不载入演示账号。自动化测试另用 test 库。

### 5.2 启动三个本机进程

下列分步命令为完整首版设计。V0.1 规则演示和目标解析只需 Web 和 Vue，跳过 Worker。验证困难建议请看[原型专用步骤](#review-worker)。各终端从根目录开始。第一个运行 Web。

```powershell
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath '.env.demo.v01').Path
Set-Location -LiteralPath 'backend'
uv run --locked uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

第二个运行 Worker。只启动所需实例，不启用开发服务器的自动重载。

```powershell
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath '.env.demo.v01').Path
Set-Location -LiteralPath 'backend'
uv run --locked python -m app.worker
```

第三个运行 Vue 开发服务器。

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

浏览器访问 http://127.0.0.1:5173。开发环境可通过 http://127.0.0.1:8000/api/v1/docs 核对接口。SITE_ORIGIN 应与浏览器地址一致。手工分步启动时，停止前先结束本机进程，再在保留 LocalCompose 参数的终端执行 `docker compose @LocalCompose stop db`。

## 6. 本地课堂演示 <a id="demo"></a>

本节仅用于 V1.0 完整演示，演示工具准备独立卷与 8080 入口。V0.1 只需[第 5 节的本机方式](#prototype)，可在本地配置中切换规则与真实模型，无需管理页面或生产部署。

计划让演示者在仓库根目录执行一条命令。以下入口是要实现的脚本约定。

```powershell
& .\ops\demo.ps1 -Mode rules
```

脚本准备 .env.demo、skillpath_demo 库和独立项目 skillpath-demo，检查端口、配置、镜像与卷身份，首次构建或加载匹配镜像，启动数据库并等待就绪，依次执行一次性初始化和应用启动。任一步失败均停止并指出失败阶段。下列命令展示脚本在**已经准备好演示镜像和环境文件后**的内部顺序，排错时分步执行。

```powershell
$DemoCompose = @('-p','skillpath-demo','--env-file','.env.demo','-f','compose.yaml','-f','compose.demo.yaml')
docker compose @DemoCompose config --quiet
docker compose @DemoCompose up -d --wait db
docker compose @DemoCompose --profile ops run --rm --no-deps setup python -m app.manage bootstrap --sample full
docker compose @DemoCompose up -d --wait web worker nginx
docker compose @DemoCompose ps
Invoke-WebRequest -Uri 'http://127.0.0.1:8080/' -Method Get
```

1. 打开 http://127.0.0.1:8080，用新手账号确认预设方向、材料和路线可用，未填写档案也能查看结果。
2. 以多目标账号取消周二。核对可用 240 分钟、默认上限 192 分钟、示例已排 180 分钟和未排原因。拒绝一次，再确认一次。
3. 用持续学习账号结束一项活动，保留部分进度，不写日志，刷新核对时长和续学入口。用管理员查看脱敏的服务状态。
4. 课堂分别演示规则降级和一次授权的真实模型建议。模拟模式仅用于可重复的响应与故障演示，页面和报告均须标明。未配置真实模型时将相应验证列为阻塞。

同一终端执行 `docker compose @DemoCompose logs --tail 80 web worker` 查看脱敏日志，执行 `docker compose @DemoCompose stop` 停止演示并保留数据。正常重启不执行清库、删卷或重设密码。排错前先记录服务名、时间、版本和追踪号。

## 7. Linux 单机部署 <a id="production"></a>

### 7.1 首次发布准备

| 位置 | 需要准备的内容 | 访问范围 |
| --- | --- | --- |
| /srv/skillpath/current | 经过评审的发布目录，Compose 定义、运维脚本及版本清单 | 部署人员维护，保留上个已验证版本 |
| /etc/skillpath/runtime.env | 环境名、站点、数据库名、镜像摘要和路径引用 | 部署人员可读，运行服务只接收指定字段 |
| /etc/skillpath/secrets | 分别准备高权限初始化凭据 pg_admin、运行凭据 db_password | 为本环境单独生成，按服务挂载 |
| /etc/skillpath/tls、/etc/skillpath/nginx.conf | 正式证书链、私钥、对应站点配置及证书续期方法 | 仅网关读取，私钥不放入镜像 |
| /var/lib/skillpath/keys | 受限的模型密钥目录，初始可为空 | Web 只在管理员明确替换时写入，Worker 只读 |
| /var/lib/skillpath/status | 主机定时检查产生的最小状态文件 | 宿主机写，Web 只读 |
| /etc/skillpath/ops.env | 备份与独立恢复记录的目标、加密公钥路径、通知渠道引用 | 仅宿主机运维工具读取，不传入前端和日常应用 |

宿主机检查文件归属、容器进程读取权限、证书有效期、独立存储可用性、系统时钟和磁盘容量。运行凭据、备份写入权限、恢复读取及解密权限分离。正式环境配置样例如下，示例域名和镜像引用由发布人员替换，实际部署固定镜像摘要。

```dotenv
APP_ENV=prod
SITE_ORIGIN=https://learn.example.org
DB_NAME=skillpath_prod
SP_BACKEND_IMAGE=registry.example.org/skillpath/backend:release-id
SP_GATEWAY_IMAGE=registry.example.org/skillpath/gateway:release-id
SP_SECRET_DIR=/etc/skillpath/secrets
SP_KEY_DIR=/var/lib/skillpath/keys
SP_STATUS_DIR=/var/lib/skillpath/status
AI_MODE=rules
```

### 7.2 在全新环境启动

下面的 Bash 数组固定项目和文件，后续运维片段在同一会话使用该数组。切换终端或发布目录时重新初始化并复核目标。这里的 setup 只处理全新环境。版本升级按[第 11 节](#upgrade)操作，灾后空库按[第 12 节](#recovery)处理。

```bash
set -euo pipefail
cd /srv/skillpath/current
compose=(docker compose -p skillpath-prod --env-file /etc/skillpath/runtime.env -f compose.yaml -f compose.prod.yaml)
docker compose version
"${compose[@]}" --profile ops config --quiet
"${compose[@]}" --profile ops pull
"${compose[@]}" up -d --wait db
"${compose[@]}" --profile ops run --rm --no-deps setup
"${compose[@]}" up -d --wait web worker
"${compose[@]}" up -d --wait nginx
"${compose[@]}" ps
```

部署前清除与环境文件冲突的旧终端变量。使用 [Compose 配置校验](https://docs.docker.com/reference/cli/docker/compose/config/)检查合并后的模型，使用[一次性运行命令](https://docs.docker.com/reference/cli/docker/compose/run/)完成受控初始化。配置校验成功后仍要检查镜像、文件、挂载、证书和真实数据库连接。

外部入口先保持维护状态或仅限部署人员访问。用站点实际地址检查 HTTPS、首页、登录和反向代理。首次管理员通过受控终端建号，之后发放测试邀请码。验证[发布检查项](#checks)，确认首次异机备份与独立记录已生效，再开放给受邀学习者。正式环境不能依赖演示账号。

### 7.3 日常启停

| 目的 | 同一 Bash 会话中的操作 | 后续核对 |
| --- | --- | --- |
| 查看状态 | `"${compose[@]}" ps` | Web 就绪、Worker 心跳与网关端口符合当前环境 |
| 查看近期错误 | `"${compose[@]}" logs --tail 80 web worker` | 只查看必要的脱敏字段，按追踪号定位 |
| 有计划停机 | 先进入维护、暂停领取并处理在途调用，再执行 `"${compose[@]}" stop nginx worker web db` | 记录停止时间和最后有效备份，不删除卷 |
| 原版本恢复运行 | 依次启动 db、web、worker 和 nginx，每组使用 `up -d --wait` | 复核数据库与版本，补查撤权、清理、任务和计费，不再次导入样本 |
| 配置变更 | 验证后只重建受影响的服务，核对当前配置版本与挂载 | 单纯重启进程不能代替新配置的加载验证 |

## 8. AI 服务配置与授权 <a id="ai"></a>

<a id="tongji"></a>**V0.1 同济大学人工智能服务平台。** 目标解析和困难分析使用同一组受保护的部署配置。规则路径无需密钥。单次真实目标解析验收已结束，后续回归仅用本地模拟。

1. **服务配置。** 在本机用户目录的 `.skillpath/skillpath-demo-v01/goal_provider.json` 中填写地址和模型。M5 可选 monthly_tokens，取 0～20,000,000 的整数，0 会阻止新请求通过预算检查。禁止写入密钥或额外字段。[Settings.goal_provider()](../backend/app/config.py) 在文件缺失时使用下列默认值。旧的两字段配置继续有效。文件存在但内容非法时关闭外部解析。

   ```json
   {
     "base_url": "https://agi.tongji.edu.cn/v1",
     "model": "Qwen4-35B-A3B",
     "monthly_tokens": 20000000
   }
   ```

2. **地址和凭据。** 只允许 HTTPS 主机 agi.tongji.edu.cn 和经校验的版本路径。默认生成的请求路径为 /v1/chat/completions。密钥只从同目录独立、无扩展名的 `tongji_api_key` 读取，不使用旧平台凭据。不要将密钥放入命令、环境模板、日志或仓库。
3. **启用与同意。** 仅 demo 进程显式设置 `SP_GOAL_AI=1` 才能启用。本人须针对当前平台、模型、用途和数据类别明确授权并主动请求。TLS 建连后、发送 POST 前回调复查配置、凭据、授权和来源版本。建连期间撤权可阻止发送。手填、预设和规则选材仍可用。
4. **迁移与复验。** 隔离 schema 验证 [0004_tongji](../backend/migrations/versions/0004_tongji.py) 保留历史调用的模型名并使旧用途授权失效，降至 0001 再升级通过。新调用使用模板 goal-2，按[配置绑定与候选校验](06-api-design.md#m2-parse)和[用量字段](07-ai-design.md#usage-m2)核对。失败不自动改参数、模型或平台重试。

**2026-12-27 本地回归。** `ops/start.ps1 -Environment test` 通过 136 项 Python 测试、11 项 Vitest 测试及 Ruff、Pyright、vue-tsc 检查和 Vite 构建。[模拟复验](07-ai-design.md#m2)确认发送前数据库复查暂时失败会释放预留，等待响应期间配置变化会丢弃候选并核算已知用量。

**Chrome 验收。** 按 README 从仓库根目录执行时，Windows 默认 GBK 编码无法打印 Playwright 报告符号。[验收脚本](../backend/tests/browser_run.py)将重定向输出改为 UTF-8 后，原命令复跑通过。M2 8/8 用时 20.7 秒，含同济明确授权检查。M1 3/3 用时 10.6 秒。390 × 844 模拟窄屏下，从空工作台可见到首节链接可见的两轮自动化采样分别为 619 ms、501 ms，真人选材用时未测。

**同济单次实测。** 另在隔离 demo 进程完成[唯一一次同济真实请求](07-ai-design.md#tongji-result)，旧平台调用 0 次。拒绝候选后已撤销测试授权、清理临时草稿并退出。

<a id="review-worker"></a>**V0.1 M5 困难服务。** 在已初始化的演示目录执行下列命令，可以安全检查关闭路径。关闭时 Worker 直接退出，不读取队列。验证排队、撤权、修改建议、拒绝和超时请用 [README 的独立测试入口](../README.md#run)，无需真实平台权限。

```powershell
$env:SP_DIFFICULTY_AI = '0'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\ops\worker.ps1 -Once
```

只有新的外部调用范围和额度已经获得明确许可，才考虑启用真实服务。分别在 Web 与 Worker 的 demo 终端设置 SP_DIFFICULTY_AI 为 1。按 README 启动 Web，在另一个终端单独运行上方的 Worker 命令。`-Once` 至多处理一份作业，去掉该参数会持续领取，直至 Ctrl+C。目标解析开关保持独立。启动 Worker 前核对已有授权和未处理作业，停止 Web 不会自动停止独立 Worker。撤回分析许可应在本人账号保存授权变更，停止进程不等于撤回。

修改服务地址、模型或月额度后重启两个进程。单独修改预算不转移用途许可。共享月额度按上海时区计算，在途最多 5 项，Web 满员返回 429，后台等待可用名额。Worker 未启动时仍可保存记录和复习。超时后发送结果未知，保留用量预留和名额，作业待核对，不自动重发。详见[原型授权与恢复](07-ai-design.md#m5)。

以下第 8.1～8.3 节为 V1.0 运行设计。V0.1 不使用 AI_MODE 切换服务。

### 8.1 模式选择

| AI_MODE | 适用情境 | 启动后行为 |
| --- | --- | --- |
| rules | 所有环境的安全起点，尤其是无密钥或离线演示 | 不调用外部模型。保留预设、手填、图谱、选材评分、排程、学习记录、困难分类与统计 |
| mock | 开发、测试和明确标注的演示 | 只返回受控合成结果。验证正常、延迟和错误分支，界面、作业记录和报告标明模拟，不扣真实预算 |
| real | 已授权的真实服务演示或受邀运行 | 使用已配置的真实适配器。缺少凭据、服务失败或没有额度时显示原因，保留规则路径。不得静默切换到其他服务商或返回模拟分析 |

模型关闭仍可开始、暂停、结束和补录学习。离线时不能保证访问站外课程，演示应预备可合法离线查看的教材定位、项目步骤或合成样表。

### 8.2 配置真实服务

1. 部署人员按[模型接入设计](07-ai-design.md#adapter)核对同济平台、模型和接口参数。Web 与 Worker 使用同一受保护配置，只有一个生效的服务地址和模型。
2. 管理员在「AI 服务管理」核对配置版本、授权与预算，首次配置保持系统开关关闭。密钥经受保护的后端写入专用目录，数据库 ai_settings 仅保存 secret_ref。接口只显示是否已配置。没有可核实的计价依据时只记录用量。
3. 替换密钥时先准备新的受控引用，验证文件权限，按当前版本切换引用，再确认两进程能加载。并发冲突或验证失败时保留上一有效配置，旧凭据退役按服务商流程处理。若旧凭据疑似泄露，立即停用并轮换，不为回退继续保留其有效性。
4. 开启系统 AI 后，用有明确授权的合成账号验证一次目标解析或日志提取。核对输入字段、候选、模板版本、用量、追踪和失败退路。随后关闭场景并验证请求不再发送。真实调用可能计费，正式学习者的私人数据不得用于试连。
5. 学习者第一次使用具体用途时，说明用途、必要数据、外部服务及关闭方式。选择「暂不开启」仍能继续使用基础功能。只在相同用途和授权范围内自动执行。个人总开关、用途、数据类别和群体统计分别设置，未决定按未授权处理。

模板发布和预算调整通过[管理员接口](06-api-design.md#api6)处理。配置或授权变化后，领取与发送前再次核对。已发送但随后撤权的结果不采纳，仍按实际发生情况核对用量。管理员不能查看私人日志或完整问答。

### 8.3 初始参数与降级

| 参数 | 初始值 | 如何检查 |
| --- | --- | --- |
| 每月总预算 | 20,000,000 Token | 输入和输出共同计算，准入包含在途预留。金额按调用时单价快照另算，Token 上限不能保证固定金额 |
| 最大并发 | 全局 5 个 | Web 与 Worker 共用，第六个等待。跨月仍在执行的调用继续占名额 |
| 安全重试 | 首次之外最多 2 次 | 只处理确定可安全重试的故障，退避后复核授权和额度。发送结果未知时不自动重发 |
| 目标解析、资源分析 | 15 秒、20 秒 | 保留目标草稿、已筛选材料与手动入口 |
| 日志、困难分析 | 各 30 秒 | 原记录先保存，分析失败可继续补录或选择规则帮助 |
| 报告与助手，增强 | 报告 60 秒，对话首段目标 5 秒、总时限 60 秒 | 报告失败保留统计，流式首段按实际内容计，心跳不计入 |

管理员检查已用量、在途预留、估算费用、排队和失效配置。未知调用先保留占用，确认已结束后才释放名额，用量未知继续保留预算待核对。切换模式不清空月度总账。详细验收见[模型边界与成本测试](10-test-plan.md#ai)。

## 9. 监控与清理 <a id="operations"></a>

### 9.1 发现故障

课堂演示可用服务状态和演示账号做人工检查。正式受邀运行增加宿主机定时检查和独立于主机的可用性探测。主机检查程序把采集时间、最近成功时间和脱敏指标写入 SP_STATUS_DIR，采用临时文件写完后替换。Web 只读摘要并补充数据库中的队列与用量，通过[管理员接口](06-api-design.md) GET /api/v1/admin/status 展示。文件缺失、过期或采集失败时显示「未知」和最后更新时间。

以下为首轮演练的告警初值。用实测耗时和误报情况调整，保留调整记录。

| 检查内容 | 触发条件 | 处置 |
| --- | --- | --- |
| 首页、登录、计划和记录 | 每分钟用独立合成账号探测。连续 3 次失败或探测停止 | 从首次失败计时，检查主机、网关、Web 和数据库。合成记录隔离，不计入学习统计、推荐和费用 |
| Web、数据库与 Worker | 主机每 30 秒检查一次，连续 3 次失败或心跳过期 | 核对连接、版本和最近错误。Worker 故障时保留可用的同步学习功能 |
| 队列和接口 | 已到执行时间的最老待处理作业等待超过 5 分钟，或请求错误连续上升 | 查看等待数、处理耗时和错误分类，区分外部服务慢、预算不足和内部积压 |
| AI 服务 | 预算已用加预留达到 80%，或出现失效凭据、未知结算 | 提醒管理员，检查并发、预留、费用与降级。达到上限阻止新付费请求 |
| 存储与备份 | 卷使用率达到 80%，备份或恢复记录同步失败，或最后可恢复点过旧 | 查看数据库增长、日志轮换和异机回执。按[备份策略](#backup)处理，保留最后可用副本 |

主机将故障与恢复摘要发往 ALERT_TARGET。独立探测端还要能直接通知维护人，以便整台主机离线时仍可发现故障。通知只含环境、服务、时间、类别和追踪号。外部探测不可读取管理接口或私人内容。未配置独立探测时明确标记覆盖缺口。

进程意外退出由重启策略处理。进程仍在运行但健康检查失败时，先检查原因，再决定是否重启。按 [REC-05](10-test-plan.md#safety) 记录故障区间和观测缺口。核心可用性目标为完整月达到 99.5%，模型单独降级另外统计。

### 9.2 按期清理

入口实时检查授权、账号状态和到期时间。清理积压不延长访问期限。Worker 处理业务数据，宿主机负责日志轮换、备份和主机告警。建议每批最多取 100 条候选，按账号或作业分短事务，失败可重试，重启后补扫。已清理项重复执行时不再产生业务结果。

| 频率 | 对象 | 执行规则 |
| --- | --- | --- |
| 每 5 分钟 | 注销申请 | 申请确认后立即限制账号。7 天内仅经核验明确撤销才取消申请。到期锁定并复核，优先于普通回收站清理 |
| 每 5 分钟 | 回收站 | 对进入回收站满 30 天或已确认彻底删除的对象，按关联顺序处理正文、缓存、快照引用、派生结果和待执行任务 |
| 每小时 | 临时草稿 | 清理已提交、已明确放弃或随来源彻底删除而失效的残留副本。保留未提交的最近成功草稿，断网和长时间未登录均不视为放弃 |
| 每小时 | 已结束作业与请求键 | 建议作业结束满 7 天后，仅清理无引用、无未决费用且业务去重仍有效的作业。请求键至少保留 24 小时，检查到期与未决状态。仍受调用明细引用的作业延后清理 |
| 每天 | 日志与审计 | 运行日志 30 天，AI 活动明细 90 天，安全和关键业务审计 180 天。未决费用保留核对所需最小信息，匿名总账独立保留 |

个人正式学习历史不按作业保留期清理。注销与彻底删除同时检查草稿、去重结果、旧计划和推荐引用，避免从其他入口找回已清理内容。处理顺序见[数据库清理规则](05-database-design.md#retention)。

## 10. 自动备份与异机记录 <a id="backup"></a>

### 10.1 保留哪些副本

以下策略用于正式受邀环境。课堂演练使用隔离样本和独立目标，不向正式存储上传演示数据。维护人员负责检查结果，调度独立于业务 Worker。

| 内容 | 生成或选取方式 | 保留期限 |
| --- | --- | --- |
| 数据库全量备份 | 每 30 分钟一次，加密后传至另一台主机或独立存储 | 24 小时 |
| 每日副本 | 每天选一份已校验的全量副本 | 7 天 |
| 每周副本 | 每周选一份已校验的全量副本 | 30 天 |
| 升级前副本 | 停写并核对在途任务后单独生成，标明升级前版本 | 升级验证通过后再保留 7 天。未通过时保留至问题解决并重新验收 |
| 配置与发布清单 | 每次变更后保存生效版本、镜像摘要、迁移版本、配置引用及校验值 | 始终保留最近有效版，回退版随相应升级副本保留 |

同一份副本可满足多个周期，所有保留条件结束后才可轮换。备份清单与数据一起校验，单独保护保留标记。轮换前检查新副本可用，禁止因一次备份失败删除最后有效副本。模型密钥、数据库密码、证书私钥和备份解密凭据分开托管或重新签发，恢复清单只记录取得方式和责任人。参考 [OWASP 密钥与备份管理](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html)。

### 10.2 备份任务怎样判定成功

1. 用宿主机定时器每半小时触发一次。核对环境、库名、存储空间、加密接收方和上一任务。若仍在执行，报告积压，避免并发转储耗尽磁盘。
2. 记录开始时间和数据覆盖依据。使用 PostgreSQL [pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) 自定义格式导出单库，在传输前用 [age](https://github.com/FiloSottile/age) 接收方公钥加密。数据库集群角色另由受控工具重建。
3. 用唯一批次名上传加密文件和受保护的清单。接收端核对长度、摘要与来源，返回可回读回执。上传端不能直接覆盖既有副本。完成前的文件标为临时状态。
4. 在获准解密的独立环境检查归档目录和版本。整库可恢复性由[隔离恢复演练](#recovery)验证。分别记录传输校验、归档可读和实际恢复结果。
5. 只有校验成功的批次可进入候选清单。任一步失败都记录并立即告警，保留上一有效批次。以数据覆盖时间保守估算恢复点年龄，达到 45 分钟预警，达到 60 分钟立即升级处理。上传完成时间不计作数据覆盖时间。

以下为宿主机备份工具中的转储片段，沿用第 7 节的 compose 数组。工具预先从受保护配置读取接收方公钥文件，生成只允许本次写入的临时目录，并核对数据库名。正式任务还要执行上述上传、校验、告警和轮换步骤。

```bash
set -euo pipefail
umask 077
: "${BACKUP_RECIPIENTS_FILE:?missing recipients file}"
: "${BACKUP_STAGE:?missing private staging directory}"
"${compose[@]}" exec -T -u postgres db pg_dump \
  --username=postgres --format=custom --no-acl --dbname=skillpath_prod \
  | age -R "$BACKUP_RECIPIENTS_FILE" -o "$BACKUP_STAGE/database.dump.age"
```

若单次转储、上传和校验反复接近 30 分钟，先检查容量与带宽，重新演练恢复点目标，再评估是否需要连续归档。首版无需预先维护第二套在线数据库。

### 10.3 防止旧备份恢复已撤销的权限

普通快照可能早于用户最后一次删除或撤权。正式环境将注销申请与撤销、到期清理、彻底删除、授权范围变化及相关访问限制单独记录。用业务事务中的审计事件作为来源，宿主机按提交顺序增量发送至 DECISION_TARGET。独立存储加密追加并确认收到的连续批次，传输失败保留待补发记录。

- 只保留来源环境、可稳定匹配的主体与对象标识、范围、操作、版本、生效时间及去重标识。不含日志正文、资料、对话和密钥。恢复时不得把复用的数字编号直接当作同一人。
- 每次决定在本地立即生效。异机回执仅证明已收到的范围。故障前可能存在尚未传出的决定，不能仅凭最后一条回执推断没有缺口。无法核实的账号或范围保持受限，无法界定影响范围时先关闭相关入口和外部处理。
- 仅恢复人员可读取记录。保留到所有可能含旧状态的副本及其复制件到期，再预留 7 天核对。升级保留期延长时同步延长。完成后删除过期记录并保留不含私人内容的执行摘要。

## 11. 升级与回退 <a id="upgrade"></a>

### 11.1 发布顺序

1. **准备发布包。** 在单独目录保存新旧镜像摘要、配置版本、数据库迁移起止版本、公共内容差异和兼容说明。用隔离副本验证迁移和回退路径，提前取得新镜像。保留当前可用版本。
2. **进入维护。** 网关暂时只提供维护提示，允许维护人员做内部检查。停止新写入与 Worker 领取，等待进行中的事务结束。外部调用结果未知时登记待核对状态，防止重发。停止旧 Web 和 Worker，数据库继续运行。
3. **建立回退点。** 核对独立恢复记录的连续性，生成一次升级前加密备份，确认异机校验结果。备份失败、版本不符或无法说明兼容性时暂停变更。
4. **执行一次迁移。** 切换到新发布目录及配套配置，重新构造第 7 节的 compose 数组，复核仍指向原项目和数据库卷。只运行一次性迁移入口。日常服务启动不自行修改表结构，也不重复导入公共资源。
5. **验证再开放。** 启动新 Web，核对权限、登录、计划读取与合成记录保存。检查在途任务后启动新 Worker，验证一个测试任务只生效一次。应用新的网关配置，检查 HTTPS、页面与 API 版本，再开放用户入口。
6. **保留结果。** 记录起止时间、迁移版本、备份批次、验证结果与异常。观察错误、积压和费用。新版本验收通过后开始计算升级前副本的额外保留期。

下列片段只覆盖第 4 步。约定 migrate 通过受控账号执行 [Alembic 迁移](https://alembic.sqlalchemy.org/en/latest/tutorial.html)，先检查当前版本与唯一目标，运行 `alembic upgrade head`，再核对迁移版本和运行账号权限。命令出错时维持维护状态。

```bash
set -euo pipefail
"${compose[@]}" --profile ops config --quiet
"${compose[@]}" --profile ops run --rm --no-deps setup python -m app.manage migrate
```

### 11.2 如何选择回退方式

| 发现的问题 | 处理方法 |
| --- | --- |
| 迁移前检查失败，原库未改变 | 使用已验证的旧发布包恢复原进程，核验后解除维护 |
| 新代码异常，数据库与旧版兼容 | 回退配套的前端、Web、Worker 和配置。保留数据库的有效新写入 |
| 迁移中断或结构不兼容 | 保持停写，检查实际结构与迁移记录。优先在副本验证修复。确需恢复时按第 12 节重建并核对升级后的新增数据，禁止直接覆盖现库 |
| 仅模板、模型或内容异常 | 关闭受影响用途，回到已审核的模板或有效配置。资源按审核流程更正或下架，保留既有记录与版本依据 |

数据库大版本变更单独演练。出现不兼容时不能仅替换数据库镜像继续挂载旧卷。应用回退不默认执行逆向迁移，不重新启用已失效的密钥、账号和授权。

## 12. 故障恢复 <a id="recovery"></a>

### 12.1 先判断需要恢复什么

| 现象 | 首先处理 | 恢复依据 |
| --- | --- | --- |
| 外部模型或单个资源站不可用 | 关闭故障用途，提供规则推荐、手动录入和替代资料 | 学习者仍能查看计划、保存反馈并续学 |
| Worker 中断 | 保留队列，检查心跳、租约和未决调用。重启后复查授权与来源版本 | 过期执行者不能重复提交，未知调用不自动重发 |
| Web 或网关中断 | 检查就绪状态、证书、代理与数据库连接，恢复匹配的服务版本 | 能访问首页、登录、显示计划，重试同一请求不生成两条记录 |
| 数据库连接中断但卷完好 | 暂停写入，查连接、容量和数据库状态。恢复连接后先核对事务结果 | 已确认记录完整，未确认请求可查询或安全重试 |
| 主机、卷丢失或数据损坏 | 隔离原实例，阻止旧主机恢复后继续写入。记录故障时间，启动隔离恢复 | 通过下列完整验证后只开放一个写入环境 |

### 12.2 在隔离环境重建

1. 记录故障时刻 T0、受影响范围和最后可核实提交。取最近可用副本及其清单，核对来源、摘要、版本和异机记录。保留受损环境供核对，不在原库试恢复。
2. 在隔离主机准备匹配版本的发布包。使用独立项目 skillpath-restore、新卷、独立凭据与空库 skillpath_restore。恢复专用配置采用 test 环境、AI_MODE=rules，禁止访问正式库和外部服务。此处只加载公共 Compose 文件，保持网关、Web 和 Worker 关闭。
3. 由一次性工具检查目标为空，创建迁移所有者和受限运行角色。恢复工具仅建立角色与必要授权，跳过迁移、管理员创建和种子导入。确认数据库内归档对象由迁移所有者管理。
4. 从受保护位置读取解密凭据。先检查 [pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html) 归档目录，再执行完整恢复。任何错误都停止。保留诊断，重试时另用空库。恢复后按当前部署规则重新授予运行账号所需权限。

下面示例约定恢复人员已核实备份来源、目标主机为空、项目名未被使用且配置指向新卷。RESTORE_STAGE 是本次恢复独占的加密临时卷目录，容量应足够容纳完整归档。解密完成后再读取目录，成功或失败都由恢复工具在退出时销毁临时卷。restore-roles 和 restore-grants 是待实现的离线命令，必须拒绝正式环境。迁移角色 skillpath_owner 不允许日常服务登录使用。

```bash
set -euo pipefail
cd /srv/skillpath/current
: "${RESTORE_IDENTITY_FILE:?missing recovery identity}"
: "${VERIFIED_ARCHIVE:?missing verified encrypted backup}"
: "${RESTORE_STAGE:?missing private recovery directory}"
umask 077
archive="$RESTORE_STAGE/database.dump"
test ! -e "$archive"
age -d -i "$RESTORE_IDENTITY_FILE" -o "$archive" "$VERIFIED_ARCHIVE"
restore=(docker compose -p skillpath-restore --env-file /etc/skillpath/restore.env -f compose.yaml)
"${restore[@]}" --profile ops config --quiet
"${restore[@]}" up -d --wait db
"${restore[@]}" --profile ops run --rm --no-deps setup python -m app.manage restore-roles
"${restore[@]}" exec -T -u postgres db pg_restore --list < "$archive" > "$RESTORE_STAGE/contents.txt"
"${restore[@]}" exec -T -u postgres db pg_restore \
  --username=postgres --role=skillpath_owner --dbname=skillpath_restore \
  --no-owner --no-privileges --exit-on-error < "$archive"
"${restore[@]}" --profile ops run --rm --no-deps setup python -m app.manage restore-grants
```

### 12.3 重新开放前的检查

1. **核对数据覆盖。** 比较迁移版本、表与序列、连续提交标记和关键对象关联。查明恢复出的最近一条连续有效提交时间 T1，列出可能丢失的时间范围。对照其他可核实记录处理缺口。
2. **重放用户决定。** 按[独立恢复记录](#backup)核对版本和顺序，依次重放注销、撤销申请、删除、清理、权限及授权变化。补跑到期规则，检查旧计划、草稿、缓存和派生结果。缺失记录不能视为授权，未核实范围继续关闭。
3. **核对访问与费用。** 使旧会话失效，复核管理员、账号与凭据，按需轮换。核对租约、去重键、预算预留和服务商记录。未决调用继续隔离。任何积压作业重新执行前都要检查来源、本人授权和版本。
4. **内部验证。** 仅在隔离网络开放维护入口。用合成账号验证登录、计划、学习记录与重复提交，验证已注销账号、被删除内容、旧会话和已撤授权均不可用。随后仅放行测试任务验证 Worker。
5. **分步切换。** 演练到此保留证据并清理隔离副本，不接入正式流量。真实故障由维护人员将核验通过的数据交接至独立准备的正式环境，复核正式配置、凭据与写入目标。先启用核心业务，再恢复已核验的任务和外部服务。记录核心恢复时间 T2，确认监测、备份和独立记录重新工作。

### 12.4 怎么判断恢复达标

正式环境建议每月演练一次，首次开放前和重大迁移前后加测。按 [REC-04](10-test-plan.md#safety) 在隔离环境准备带连续编号的合成记录。演练也要计入取得副本、解密、重建、核对和模拟切换的耗时。另选一份早于注销清理的旧备份，验证已删除数据不会重新出现。两次结果分开记录。

| 指标 | 计算方式 | 目标 | 同日同一时区的示例 |
| --- | --- | --- | --- |
| 恢复点 RPO | 故障时间 T0 减最近连续有效提交时间 T1 | 不超过 1 小时 | 10:48 减 10:30，缺口 18 分钟 |
| 恢复时间 RTO | 核心业务恢复时间 T2 减故障时间 T0 | 不超过 2 小时 | 11:28 减 10:48，耗时 40 分钟 |

上述数字仅用于说明计算。证据不足时标为未验证，超出目标时记录瓶颈、修复责任与复测结果。

## 13. 交付与验收清单 <a id="checks"></a>

| 场景 | 通过条件 | 应保留的证据 |
| --- | --- | --- |
| 全新开发环境 | 按锁文件安装，初始化一次成功，再执行不会重置管理员、重复导入或覆盖已审核变更 | 版本、迁移编号、导入数量和冲突报告 |
| V1.0 本地演示 | 一条命令启动，数据库不对外开放。无密钥可走通学习与反馈，重启后记录仍在 | 三类演示账号的操作记录、端口和重启结果 |
| AI 关闭与开启 | 关闭后无外发，授权后能展示一次真实候选。撤权、超时和额度不足可降级 | [模型验收](10-test-plan.md#ai)的脱敏结果。真实服务未接通则列为阻塞 |
| 正式受邀运行 | 仅发布 HTTPS，证书有效，环境隔离、会话、最小权限、管理员状态、告警和到期清理有效 | 配置版本、安全抽查、独立探测和清理结果 |
| 升级与回退 | 迁移只执行一次，旧版兼容性有依据，失败时不丢已确认写入 | 升级前副本、发布记录、回退或修复验证 |
| 故障与恢复 | 在独立环境恢复，覆盖撤权、清理、去重和未决费用。分别报告 RPO、RTO 及完整月可用性 | [REC-01～REC-05](10-test-plan.md#safety)的时间线、缺口与复测证据 |

交付时在 [README](../README.md) 提供最短启动路径，在[测试结论](10-test-plan.md#release)列出实际执行范围。本文给出单机方案与待实现的操作约定。整机故障会中断服务，是否满足可用性和恢复目标需要实测。
