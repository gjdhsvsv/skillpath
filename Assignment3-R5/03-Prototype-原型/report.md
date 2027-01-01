[Assignment 3](../README.md) · [English PDF](../SkillPath-R5.pdf) · [中文 PDF](../SkillPath-R5-ZH.pdf) · [Run guide / 运行说明](README.md)

---

# 3 Working prototype and proof of concept

## 3.1 Scope of the prototype

R5 is a local web application with separate accounts. It supports discovery, goal creation, the knowledge map, material selection, scheduling, practice and review. Use learner to start with an empty workspace or planner to inspect existing goals. Section 3.5 explains setup.

![UI01 The discovery page offers tasks to try, bookmark or develop into a goal](explore.png)

*UI01 The discovery page offers tasks to try, bookmark or develop into a goal*

## 3.2 From exploration to a starting point

In Discover, enter “想学 Python” (I want to learn Python). Compare file organisation, sales analysis and monthly reports. Bookmark one and check Home for new tasks. A learner who already knows the intended outcome can enter it directly.

For the sales example, choose to append transactions, request Chinese materials and indicate that you can already read spreadsheets. The preview should start with heading normalisation and show five steps with examples. You can edit these choices before confirming and leave the calendar empty afterwards.

## 3.3 Practice, resumption and review

Choose an exercise group, write a note and keep the draft. Wait for confirmation and look up another topic. After signing in again, continue from Home. The selected group should reopen, with the draft text visible only inside the exercise.

![UI02 Home offers a return point, short sessions, bookmarks and review for a synthetic account](resume.png)

*UI02 Home offers a return point, short sessions, bookmarks and review for a synthetic account*

## 3.4 Reproducing other workflows

| Entry point | Action | Expected result |
| --- | --- | --- |
| Resources | Inspect prerequisites in the map. Flag one topic to revisit and filter by that flag. | The topic reappears without adding a task or calendar entry. |
| Home | Choose an available duration, such as 15 minutes. | Inspect the shorter options. Reviewing a topic leaves the original exercise open. |
| Calendar | Switch to planner and view the week of 21 December 2026. | Reading sheets is shared and writing is locked. The historical view does not reconstruct past marks. |
| Settings | Select an export range under Data and Recycle Bin. Verify the account password to download. | The ZIP includes a manifest and saved records in range. Drafts and deleted items are excluded. |

The demo uses synthetic data and works with the external model off. There is no public trial site. Automatic grading and estimates of long-term learning outcomes are outside this prototype.

## 3.5 Obtaining and running the prototype

The GitHub branch contains the application and evaluation materials. Use the [course source archive](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/SkillPath-R5-source.zip) and the [setup guide](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/README.md) to reproduce the example. A [90-second demonstration](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/presentation/SkillPath-R5-demo.mp4) shows the workflow. The application runs locally. Its address is available once the services start.

| Item | Reproduction details |
| --- | --- |
| Repository | [https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5](https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5) |
| Local address | http://127.0.0.1:5173/ on the demo host. Use the synthetic accounts learner and planner. |
| Requirements | Windows PowerShell, Docker Desktop with Linux containers and Compose v2, Python 3.12, uv, Node.js 24 and npm. Keep ports 5173, 8000 and 55432 free. |

### 3.5.1 Starting a fresh instance

Download the ZIP, manifests and [verification script](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/verify.py) from the prototype folder. Open PowerShell there in an isolated environment without an existing demo-copy directory or demo database. Run the commands in order and stop if verification fails.

| Step | PowerShell command |
| --- | --- |
| Verify | py -3.12 -B .\verify.py |
| Extract | Expand-Archive .\SkillPath-R5-source.zip -DestinationPath .\demo-copy |
| Enter folder | Set-Location .\demo-copy\skillpath-srs |
| Start | & .\ops\start.ps1 -Environment demo |

The launcher installs dependencies, migrates the database and builds the exercises. Leave this window open. Initial setup requires network access or populated caches. The launcher generates private credentials on the local machine.

### 3.5.2 Checking pilot access

Follow the [second-window instructions](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/README.md) to check the database name skillpath_demo_v01 and each account’s public ID. Enrol only the intended accounts that are outside the pilot. Leave paused accounts read-only. Sign in with the locally generated credentials.

Of 472 application files, 471 match the measured build byte for byte. One line in the backup utility uses Path.home() in place of a personal directory. The timings in Chapter 4 refer to the original R5 experiments.

### 3.5.3 Checking the evidence independently

From the downloaded Assignment3-R5 directory, run python -B evidence/recheck.py to recompute the retained E1–E8 observations cited in Chapter 4. Repeating the application experiments also requires the test environment.

---

# 3 可运行原型与概念验证

## 3.1 原型实现范围

R5 是运行在本机的多账号 Web 应用。原型支持从探索方向、创建目标、查看知识图谱和选材，到安排日历、保存练习和回顾记录。第一次使用时，可用 learner 从空白首页开始，也可用 planner 查看已有目标。安装步骤见第 3.5 节。

![UI01 探索页提供多种任务入口，学习者可以试做、收藏或建立目标](explore.png)

*UI01 探索页提供多种任务入口，学习者可以试做、收藏或建立目标*

## 3.2 从探索到选择起点

在“发现与探索”输入“想学 Python”。比较整理文件、分析销售数据和合并月报的示例。先收藏一项，返回首页核对是否多出正式任务。若已有明确目标，也可直接填写想要完成的成果。

以合并门店销售明细为例，先选择追加交易，再限定中文材料，说明已经会读表。预览应从“统一表头”开始，列出五个有示例的步骤。确认前可以修改选择，确认后也可以暂不排程。

## 3.3 练习、续学与回顾

选定一组练习，写下解题思路并保留草稿。等到保存确认后，临时查阅其他知识点。退出并重新登录，从首页继续。应当回到主动保存的组别，草稿正文只在练习内展示。

![UI02 合成账号的首页同时提供续学、短时练习、收藏和回顾入口](resume.png)

*UI02 合成账号的首页同时提供续学、短时练习、收藏和回顾入口*

## 3.4 其他功能如何复现

| 入口 | 操作 | 应看到的结果 |
| --- | --- | --- |
| 学习资源 | 在知识图谱查看前置知识，标记“想再看”并按该标记筛选。 | 可以找回该知识点，任务和日历没有因此增加。 |
| 学习首页 | 选择可用时长，如 15 分钟。 | 可查看适合的短任务。复习结束不会自动完成原练习。 |
| 日历 | 切换到 planner，查看 2026 年 12 月 21 日所在周。 | “读取表格”为共享任务，“写入工作表”已锁定。历史周不重建当时的勾选。 |
| 个人设置 | 在“数据与回收站”中选取导出日期，验证本人密码并下载。 | ZIP 含范围内的正式记录和清单，草稿与回收站内容不在其中。 |

演示使用合成数据，可关闭外部模型。原型未提供公开试用站点，也没有自动判题或对个人长期学习成效作出判断。

## 3.5 获取源码并在本地复现

GitHub 项目分支提供源码、练习与实验材料。固定的[课程源码包](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/SkillPath-R5-source.zip)与[运行指南](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/README.md)便于复现本例。[90 秒演示](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/presentation/SkillPath-R5-demo.mp4)展示完整操作。当前版本在本机运行，以下地址仅在服务启动后可用。

| 项目 | 复现条件 |
| --- | --- |
| 仓库 | [https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5](https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5) |
| 演示入口 | http://127.0.0.1:5173/  仅限本机。测试账号为 learner 和 planner。 |
| 运行环境 | Windows PowerShell、Docker Desktop（Linux 容器、Compose v2）、Python 3.12、uv、Node.js 24 和 npm。保留本地端口 5173、8000 和 55432。 |

### 3.5.1 在干净环境中启动

在独立环境下载原型文件夹中的压缩包、清单和[校验脚本](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/verify.py)。在该目录打开 PowerShell，确认没有同名演示数据库且 demo-copy 目录尚不存在，再依次执行下列命令。若校验失败，先停止并检查下载文件。

| 操作 | PowerShell 命令 |
| --- | --- |
| 校验源码 | py -3.12 -B .\verify.py |
| 解压到新目录 | Expand-Archive .\SkillPath-R5-source.zip -DestinationPath .\demo-copy |
| 进入项目 | Set-Location .\demo-copy\skillpath-srs |
| 启动服务 | & .\ops\start.ps1 -Environment demo |

启动脚本安装依赖、迁移数据库并生成练习包。保持第一个窗口运行。首次安装需要联网或本地缓存。账号凭据由脚本在本机生成，无需公开试用密码。

### 3.5.2 核对试点权限

在第二个 PowerShell 窗口按[运行指南中的第二窗口步骤](https://github.com/gjdhsvsv/skillpath/blob/assignment3-r5/Assignment3-R5/03-Prototype-%E5%8E%9F%E5%9E%8B/README.md)核对数据库 skillpath_demo_v01 和每个账号的公开 ID。仅为未入组的目标账号启用试点，已暂停写入的账号保持只读。使用本机生成的凭据登录。

课程包中 472 个应用文件有 471 个与实验输入逐字节相同。备份工具的一行个人路径改为 Path.home()。第 4 章的性能数据取自原始 R5 实验。

### 3.5.3 可独立核对的资料

下载仓库中的 Assignment3-R5 目录，在其中执行 python -B evidence/recheck.py，即可离线复算第 4 章所引用的 E1 至 E8 数据。该程序读取保留的观测值。运行完整应用实验还需要相应的测试环境。
