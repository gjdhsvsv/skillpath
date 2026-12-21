# 受邀试点的 HTTPS 接入演练

## 已验证的边界

默认入口仍为本机 HTTP。只有显式设置 `--multi-pilot --deletion-log … --public-origin https://…` 才接受代理入口。应用始终监听 `127.0.0.1`。单人模式、邀请命令与外部绑定均不能启用此入口。

浏览器通过 HTTPS 访问同宿主受控代理。代理验证站点并终止 TLS，通过本机回环 HTTP 转发到 SkillPath。SQLite、导出、删除账本和独立权益清单只由应用及获准的运维人员访问。

| 检查项 | 当前证据 | 尚须在目标环境复核 |
| --- | --- | --- |
| TLS | 本机临时证书，客户端实际校验信任链和 IP 名称，走两段独立连接 | 实际域名、证书链、续期、代理策略和网络访问范围 |
| 请求来源 | 单个 Host 精确匹配，写操作必须有唯一且匹配的 Origin，GET、HEAD 可以省略 Origin。转发头不参与判断 | 代理保留浏览器原始值，重复值须在代理合并前拒绝 |
| 会话 | 登录和退出均下发 Secure、HttpOnly、SameSite=Strict、Path=/api，无 Domain。退出会话立即失效，另一账户仍可用，8 小时到期 | 实际浏览器存取、刷新、退出、回退、双账号切换和多设备行为 |
| 数据隔离 | 两个合成账户，A 建日志，B 不可见且预览该日志返回 404 | 目标网络的完整操作流程、权限、存储、恢复和容量 |

本机测试客户端显式携带 Cookie，检查响应属性和服务端令牌失效。浏览器对非加密链路的 Cookie 拦截仍需另测。应用无法从本机明文连接证明上游已做 TLS，同机进程也能构造请求头。仅适用于可信、受控主机。没有这样的代理或主机时，保留本机合成演示。

## 一条命令复现

在项目根目录的 CMD 或 PowerShell 运行该脚本。无需启动现有应用，也无需使用同学的数据库。

```cmd
py -3 -B validation\check_public_origin.py
```

预期四项均为 `ok`。脚本使用临时目录和随机回环端口，调用 PATH 里的 OpenSSL 或 Git for Windows 自带的 OpenSSL 生成一天有效的测试证书。只在本次 Python 进程中信任该证书，退出时清理证书、私钥、档案和账本。若显示 `skipped`，请把 TLS 演练登记为未执行。脚本内的代理仅供合成测试。

## 手工检查应用入口

以下为 Windows **CMD** 命令，在项目根目录逐行执行。使用临时合成账户，口令在终端提示时输入。不要复用真实账号或个人数据库。示例域名只作配置示意。

```cmd
set "PILOT=%TEMP%\skillpath-proxy-%RANDOM%-%RANDOM%"
set "SKILLPATH_RIGHTS_DIR=%PILOT%\rights"
py -3 -B design\demo_server.py --multi-pilot --db "%PILOT%\live.sqlite3" --deletion-log "%PILOT%\events.jsonl" --invite trial-a
py -3 -B design\demo_server.py --multi-pilot --db "%PILOT%\live.sqlite3" --deletion-log "%PILOT%\events.jsonl" --port 8765 --public-origin https://pilot.example.test
```

另开一个 CMD 窗口。以下请求仅模拟代理到本机后端的一跳，不携带密码、Cookie 或个人数据。依次应得到 403、200、403、403。第二条只读取未登录会话。

```cmd
curl.exe -i http://127.0.0.1:8765/api/session
curl.exe -i http://127.0.0.1:8765/api/session -H "Host: pilot.example.test"
curl.exe -i -X POST http://127.0.0.1:8765/api/session -H "Host: pilot.example.test"
curl.exe -i http://127.0.0.1:8765/api/session -H "Host: pilot.example.test" -H "Origin: http://pilot.example.test"
```

另一个反例为 `py -3 -B design\demo_server.py --public-origin https://pilot.example.test`。缺少受邀模式时，命令应以退出码 2 拒绝启动，且不生成默认数据库。

## 目标环境放行清单

1. 使用独立的空白试点档案，确认邀请范围、运维人员、试点时间和退出渠道。为删除账本及 `SKILLPATH_RIGHTS_DIR` 保留受控的最新副本，不能从同一旧备份同时回退二者。先完成备份恢复和撤权演练。
2. 选择唯一 HTTPS 站点。填写小写 DNS 主机名或 IPv4，443 端口省略，非默认端口必须保留，例如 `https://pilot.example.test:8443`。不带斜杠、路径、用户信息、查询或片段。页面和 API 必须同源。
3. 仅将该站点转发给同机的 `http://127.0.0.1:8765`。代理拒绝未知站点，保留原 Host、Origin、Cookie、Set-Cookie、方法及路径，禁止替缺少 Origin 的写请求补值。过滤外来 Forwarded、X-Forwarded-* 头。限制请求大小、超时及登录频率，转发带长度的 JSON 请求，停用页面和 API 缓存，不记录口令、Cookie、正文或导出内容。不要将应用端口开放给局域网或公网。
4. 在目标浏览器从受控入口验证证书、页面资源和 API。确认登录 Cookie 属性，刷新后会话仍有效，退出后旧会话访问状态接口返回 401，重新登录后建立新会话。两个独立浏览器档案验证日志、答卷、历史、导出与注销互不影响。记录端口、代理版本、时间、结果和脱敏证据。
5. 执行目标网络上的真实页面路径、单独的性能复测和恢复验证。任何身份、证书、撤权、数据隔离或恢复异常都应暂停邀请，先处理失败项并复测。回环测试未覆盖真实部署、真实学生或网络性能。

## 停止与退出

演练完毕先从页面退出账户。关闭代理的试点入口，再在应用终端按 Ctrl+C，确认回环端口已停止。手工示例在同一 CMD 运行 `echo %PILOT%` 核对临时目录，仅清理本次合成演练目录，关闭该 CMD 以结束临时环境变量。

实际试点停用时保留约定的数据导出、撤销与到期清除渠道。服务停机期间维护任务不会执行，需安排受控维护并复核账本。改回本机演示时另用合成数据库，勿把多人试点库切到本机明文模式。
