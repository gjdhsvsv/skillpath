# 03 · Working prototype / 原型与复现

[Project repository](https://github.com/gjdhsvsv/skillpath/tree/assignment3-r5) · [R5 course source](SkillPath-R5-source.zip) · [Offline verifier](verify.py)

**Use the ZIP for this demonstration.** The linked `assignment3-r5` branch contains the same 472 application files at the repository root. The source ZIP contains just those files. SkillPath runs on a local computer. There is no public trial server.

The prototype connects intent discovery, route previews, material choices, worked examples, saved practice, planning and review to a PostgreSQL database. Learners can read without starting a timer and stop without taking a test. The exercise works with synthetic sheets and no model key. It demonstrates the learning workflow. It does not establish learning gains, live model quality or production readiness.

## Follow one learner / 演示路径

On the prepared demonstration computer, open the corresponding launcher from the installed project. Both synthetic learners already have pilot access. These convenience launchers belong to that computer. For a new machine, use the setup below.

| Account | Prepared host | What to look for |
| --- | --- | --- |
| `learner` | `体验空白账号.cmd` | Empty on first use. Progress persists between sessions. |
| `planner` | `启动新版演示.cmd` | Two existing goals, a shared task and a locked calendar item. |

1. As `learner`, explore **想学 Python**, then ask for **用 Python 自动合并 Excel 月报**. Choose to append detail rows. Preview the route. Select Chinese only and indicate that you can already read sheets. The five remaining steps start at **统一表头**. In-app examples remain available even when no matching chapter qualifies.
2. Confirm the route. In group 01, compare the incomplete ¥200 total with ¥250 after aligning the amount columns. Switch to 04, open **我的解法与订正**, type a note and choose **保留草稿**. Wait for confirmation. Sign out, return as the same learner and continue from Home. The same step and group should reopen without submitting a solution.
3. As `planner`, inspect the week beginning **21 December 2026**. **读取表格** supports both **分析销售数据** and **合并 Excel 月报**. The seed contains one 30-minute activity. Find the locked **写入工作表**. The sample is defined in `data/demo/prototype.json` and `backend/app/seed.py`.

The installed launchers open a signed-in session. A separate browser at <http://127.0.0.1:5173/> requires a local login. Sign out or use separate browser profiles when switching identities.

## Rebuild in a fresh environment / 全新隔离重建

Use a clean Windows account and isolated Docker environment with no existing `skillpath-demo-v01` project, volume or credentials. Use Windows PowerShell with local scripts allowed, Docker Desktop running Linux containers with Compose v2 supporting `--wait`, Python 3.12 with the Python launcher, `uv` on PATH, Node.js 24 and npm. Keep loopback ports 5173, 8000 and 55432 free. Initial dependency and image downloads require network access or populated caches.

**First PowerShell window** · Open this folder. Use an unused extraction directory.

```powershell
py -3.12 -B .\verify.py
if ($LASTEXITCODE -ne 0) { throw 'Source verification failed' }
if (Test-Path -LiteralPath .\demo-copy) { throw 'Use a clean directory' }
Expand-Archive -LiteralPath .\SkillPath-R5-source.zip -DestinationPath .\demo-copy
Set-Location -LiteralPath .\demo-copy\skillpath-srs
& .\ops\start.ps1 -Environment demo
```

The launcher prepares local configuration, starts PostgreSQL 17, installs locked dependencies, applies migrations through `0031_practice_resume`, seeds the demo and builds five exercise archives. Leave Vite and the API running. The first window identifies the local credentials directory. Use only the private file named for the synthetic learner on this new machine. Keep generated files outside any submission.

**Second PowerShell window** · Start in this same folder after the API is ready. Check the target before enabling the new experience.

```powershell
Set-Location -LiteralPath .\demo-copy\skillpath-srs
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath .\.env.demo.v01).Path
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath .\backend
$account = 'learner'
& .\.venv\Scripts\python.exe -m app.manage pilot status $account
```

Confirm `skillpath_demo_v01` and the public ID returned for this account. Only for **未入组** (outside the pilot) run the next block. Leave **可写** (writable) unchanged. **只读** preserves read access during a write pause.

```powershell
$publicId = Read-Host 'Re-enter the verified public ID'
& .\.venv\Scripts\python.exe -m app.manage pilot enroll $account --confirm $publicId
& .\.venv\Scripts\python.exe -m app.manage pilot status $account
```

Set `$account = 'planner'` in that same backend directory, repeat the status command and use the second account's own ID if enrollment is needed. Sign in at <http://127.0.0.1:5173/> after enrollment. Ordinary accounts retain the earlier workflow. The server checks pilot status, and older clients may need to refresh for new records. The optional operator actions `pause` and `resume` use the same ID confirmation as `enroll`.

To stop **your fresh instance**, press Ctrl+C in the first window. From the extracted `skillpath-srs` root run the following command. The database volume persists.

```powershell
docker compose --env-file .env.demo.v01 -f compose.yaml -f compose.dev.yaml stop db
```

## Source provenance / 版本依据

[Original application manifest](application-inputs.csv) · [Course archive manifest](package-files.csv)

The ZIP carries the 472 application paths under `skillpath-srs/`. It omits 64 ancillary files, including historical documents and host launchers. Historical design references in `ops/` are supplementary. **471 files match R5 byte for byte.** Only `backend/app/backup.py` line 37 changes. The optional maintenance tool resolves the same Docker Desktop executable below `Path.home()` to remove a personal Windows path. The demo launcher uses Docker on PATH.

`verify.py` uses only the Python standard library. It checks both manifests, the ZIP, every member, the replacement line and the digest of all remaining bytes in that file. A custodian with the original archive can also run the following from this folder.

```powershell
$original = Read-Host 'Path to the locally retained original R5 source ZIP'
py -3.12 -B .\verify.py --original $original
```

The course archive was checked offline against the frozen source. Earlier execution results belong to R5. Preparing this copy did not start an application, access an account or rerun the backup tool.
