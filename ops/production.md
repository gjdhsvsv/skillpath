# Linux 单机生产候选

本候选供隔离演练。独立使用 [compose.prod.yaml](../compose.prod.yaml)，项目固定为 `skillpath-prod`，卷为该项目的 `pgdata`。不要合并本机 Compose 文件。仅网关发布 `127.0.0.1:443`。Web 和 Worker 通过内部网络访问 `db:5432/skillpath_prod`，保持规则模式，不挂模型凭据。

## 准备

- 在仓库外准备受保护的 `/etc/skillpath/runtime.env`，可留空。仅需变更宿主机配置根目录或指定预制镜像时，使用 `SP_PROD_ROOT`、`SP_BACKEND_IMAGE`、`SP_GATEWAY_IMAGE`。清除同名旧终端变量。凭据只放文件，禁止输出完整配置、请求头、正文或执行带跟踪的命令。
- 默认根目录为 `/etc/skillpath`。在 `secrets/` 分别准备 `pg_admin` 和 `db_password`，独立随机生成，建议各 32 字节以上随机量，编码为单行可见 ASCII，可带一个 LF。Linux 宿主机文件属主和组为 `root:10001`，权限 `0440`。Compose 文件型 secret 沿用宿主文件权限。首次建库进程以 `postgres` 加补充组 10001 运行，预检可读性、属主、权限和格式。常驻数据库不挂载这两个文件。Web 和 Worker 只能读取运行密码。
- 在 `tls/` 准备证书链 `fullchain.pem`、私钥 `privkey.pem` 和探针信任的签发 CA 证书 `ca.pem`，仅挂到网关，文件同样使用 `root:10001` 和 `0440`。演练域 `learn.example.org` 需在演练客户端解析到回环地址，证书 SAN 与域名一致。**更换域名**时同步修改 [PROD_ORIGIN](../backend/app/config.py)、[Compose](../compose.prod.yaml) 的站点和探针、[Nginx](../deploy/nginx.conf) 的站点及转发头和[测试](../backend/tests/test_production.py)中的对应域名。重签证书、更新解析并重新构建两份镜像。保持单一 HTTPS 来源，单独评审对外入口。
- 使用 Linux Docker、Compose v2 和 BuildKit。核对磁盘、时间、版本和卷归属。构建使用仓库锁文件及各 Dockerfile 的白名单。正式放行前核准基础镜像与产物摘要。预制镜像按摘要准备到本机时，跳过下方构建命令。

## 维护目录预检

由宿主机管理员手工准备 `/var/lib/skillpath-ops`（`root:root 0700`）和其中的 `privacy`（`10001:10001 0700`）。使用独立持久存储，不与数据库卷、仓库或凭据目录混用。只有 `setup` 按原路径读写挂载该子目录。Compose 禁止自动建目录，`/run/secrets` 保持只读。部署、升级前由宿主机 root 核验，任一检查失败即停止。

```bash
set -euo pipefail
ops=/var/lib/skillpath-ops
test -d "$ops/privacy"
test "$(realpath -e "$ops/privacy")" = "$ops/privacy"
test "$(stat -c '%u:%g:%a' "$ops")" = 0:0:700
test "$(stat -c '%u:%g:%a' "$ops/privacy")" = 10001:10001:700
```

## 首次演练

从仓库根目录在同一 Bash 会话逐步执行。只有全新专用卷才运行 `initdb`，它在断网容器中初始化集群和数据库。已有目录、权限不符或初始化中断时停止排查，保留卷。

```bash
set -euo pipefail
prod=(docker compose -p skillpath-prod --env-file /etc/skillpath/runtime.env -f compose.prod.yaml)
"${prod[@]}" --profile ops config -q
"${prod[@]}" build web nginx
"${prod[@]}" --profile ops run --rm --no-deps initdb
"${prod[@]}" up -d --no-build --wait db
"${prod[@]}" --profile ops run --rm --no-deps setup
"${prod[@]}" --profile ops run --rm --no-deps setup python -m app.privacy_maintenance snapshot --database skillpath_prod
"${prod[@]}" --profile ops run --rm --no-deps setup python -m app.create_admin
"${prod[@]}" up -d --no-build --wait web worker
"${prod[@]}" up -d --no-build --wait nginx
"${prod[@]}" ps
```

`setup` 复用迁移、权限和内容导入记录，不导入演示账号、不自动审核发布。首次管理员只在维护终端交互创建。不要整体启动 ops 配置组。数据库密码轮换须同步变更数据库角色和挂载文件，单改文件不会更新已有卷。

内部 Web 的 `/livez` 返回 204，`/readyz` 核对角色、迁移和表权限，失败返回 503。网关用可信 CA 验证首页 200、回环就绪探针 204、匿名会话 401，按时间、状态、耗时和追踪号记日志。

Worker 每分钟执行一次 `--maintenance-only --once`，成功后更新心跳。它清理过期草稿中的原文和候选，核查整理目标、分析知识困难、提取日志活动、解析章节目录、比较候选材料、分析单次学习时长六种用途的中断调用。超过 90 秒后，确认未发送的调用释放预留额度，已发送或可能已发送但结果不明的调用保留额度并转人工核对。维护进程不领取新模型任务，也不自动重发。

## 决定清单与离线备份

- 仅新库首次执行 `snapshot` 时使用空目录。已有部署应保留原 `decisions.signed` 和 `integrity.key`，两者均为 `10001:10001 0600` 的普通文件，禁止链接。隐私决定变更后及停写备份前再次执行上面的快照命令。清理需单独确认，将命令末尾换为 `cleanup --database skillpath_prod --confirm --limit 20`，逐批核验。
- 离线保存时把已校验的清单、单独托管的校验材料与数据库归档分开保护，独立记录最新回执和覆盖范围。恢复时在隔离主机预置完整原件的受保护副本，停止所有其他客户端，核对库名、安装来源和最新决定后使用 `replay --database skillpath_prod --isolated --confirm`。重放前禁止在恢复库生成快照。缺件、来源不符或决定不连续时保持隔离。
- 预置镜像可离线运行维护命令。现有 `app.backup` 仅适用于 Windows 测试库，生产镜像未包含它。本机持久化仍需配套[异机备份与决定回执](../docs/11-deployment.md#backup)、独立恢复验证和调度。

## 升级与放行

1. 保存旧镜像摘要、配置与迁移号。隔离副本演练升级和回退，先停入口和写入，核对在途任务，停 Worker、Web，保持数据库运行。确认升级前加密异机备份可验证，独立恢复决定连续。
2. 切换到配套发布目录并重建同名项目命令。检查配置和原卷，只运行一次 `setup`，再按上面顺序启动 Web、Worker 和网关。跳过 `initdb` 与建号。失败保持维护，只有旧版兼容现有库时才切回旧镜像，禁止删卷重建或盲目降级。
3. **延迟对外放行。** 完成 [SEC 与恢复检查](../docs/10-test-plan.md#safety) 和[部署验收](../docs/11-deployment.md#checks)，实测证书和同源登录、换密退出、跨账号拒绝、日志脱敏、只读挂载、健康故障、升级和恢复。另落实到期注销及回收站调度、独立备份与决定重放、日志和审计保留、证书续期、告警和性能验证。容器的日志大小轮换不证明达到保留期限。
