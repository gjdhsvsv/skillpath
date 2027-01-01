# Run the SkillPath R5 prototype

[Submission overview](../README.md) · [Source archive](SkillPath-R5-source.zip) · [GitHub · main](https://github.com/gjdhsvsv/skillpath/tree/main) · [Report, Section 3.5](../SkillPath-R5.pdf#page=9)

The archive contains the application, sample data, dependency lockfiles, migrations and launch scripts. It uses a local database. Both demo accounts use synthetic data. Internet access or a populated cache is required for the first installation. No external model key is required.

## 1. Prepare a fresh Windows environment

Use Windows PowerShell with local scripts permitted, Python 3.12 with the Python launcher, uv on PATH, Node.js 24 with npm, and Docker Desktop running Linux containers. Docker Compose v2 must support `up --wait`. Keep loopback ports 5173, 8000 and 55432 free.

Use an isolated Windows account and Docker environment without an existing `skillpath-demo-v01` project, database volume or credential folder. Extract the submission to a short path, such as `C:\Course\Assignment3-R5`. Open **two PowerShell windows in the prototype folder** containing this README, verify.py and the source ZIP. The two CSV manifests must remain beside the ZIP.

## 2. Start the application in window one

~~~powershell
py -3.12 -B .\verify.py
if ($LASTEXITCODE -ne 0) { throw 'Source verification failed' }
if (Test-Path -LiteralPath .\demo-copy) { throw 'Choose a clean extraction folder' }
Expand-Archive -LiteralPath .\SkillPath-R5-source.zip -DestinationPath .\demo-copy
Set-Location -LiteralPath .\demo-copy\skillpath-srs
& .\ops\start.ps1 -Environment demo
~~~

The launcher prepares the local configuration, starts PostgreSQL 17, installs dependencies, applies migrations through `0031_practice_resume`, seeds the database and builds five exercise archives. Wait for the API to finish starting. Keep this window open. If your Windows account restricts script execution, use a course environment that permits local PowerShell scripts.

## 3. Check both accounts in window two

Start from the original prototype folder. Run the following block once.

~~~powershell
Set-Location -LiteralPath .\demo-copy\skillpath-srs
$env:SP_ENV_FILE = (Resolve-Path -LiteralPath .\.env.demo.v01).Path
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath .\backend
$account = 'learner'
& .\.venv\Scripts\python.exe -m app.manage pilot status $account
~~~

Check that the database is `skillpath_demo_v01`. Note the public ID returned for this account. The application shows the following status labels.

| Status | Action |
| --- | --- |
| 未入组 | Outside the pilot. Use the enrolment block below with this account’s own public ID. |
| 可写 | Write access is already enabled. Skip enrolment. |
| 只读 | Access is paused. Preserve the existing state. A clean demo is needed to try editing. |

Run this block **only for an account outside the pilot**.

~~~powershell
$publicId = Read-Host 'Enter the verified public ID for this account'
& .\.venv\Scripts\python.exe -m app.manage pilot enroll $account --confirm $publicId
& .\.venv\Scripts\python.exe -m app.manage pilot status $account
~~~

In the same backend directory, check the second account.

~~~powershell
$account = 'planner'
& .\.venv\Scripts\python.exe -m app.manage pilot status $account
~~~

If needed, repeat the enrolment block with the planner's own public ID. Check that both accounts have write access before trying the complete walkthrough.

## 4. Sign in and reproduce the demonstration

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/) using the address exactly as shown. The launcher writes each password into a separate local file under `$HOME\.skillpath\skillpath-demo-v01\`. Open the file named `learner` or `planner` locally to obtain that account's password. Keep the credential directory private.

**Learner account**

1. Sign in as `learner`. On first use, select 想学 Python to explore use cases. Return to the exploration screen and select 自动合并 Excel 月报 for the monthly report task. This shortcut previews appending detail rows. The alternative merge choices are under 换一种合并方式.
2. Select 已经能读表 (already able to read spreadsheets). Expand 本次选材偏好 and choose 仅中文 (Chinese only). The preview starts at 统一表头 (align headers) and lists five steps. Each has an example, even when a matching chapter is unavailable.
3. Confirm the five-step route. In group 01, the two sales columns have the same meaning and unit. Aligning their names changes the total from ¥200 to ¥250. Group 04 uses a different set of workbooks and totals ¥235.
4. Select 04 追加丙店, open 我的解法与订正 (my solution and corrections) and type a note. Choose 保留草稿 (keep draft) and wait for confirmation. Sign out through the account menu. Sign back in and choose 继续学习 (continue). Check that group 04 reopens and that the saved text is present in the solution panel.

**Planner account**

Sign out and sign in as `planner`, or use a separate browser profile. Choose 查看日历 (view calendar) for the week beginning 21 December 2026. The task 读取表格 supports both sales analysis and the monthly report. Its 30 minutes count once. The task 写入工作表 is locked. Historical weeks do not reconstruct each goal's old tick state.

## 5. Stop the instance

Press Ctrl+C in the first window. From the extracted `skillpath-srs` directory run the following command to stop the database while retaining the volume.

~~~powershell
docker compose --env-file .env.demo.v01 -f compose.yaml -f compose.dev.yaml stop db
~~~

## What the verification script checks

[Course archive manifest](package-files.csv) · [Original experiment inputs](application-inputs.csv)

The 472 files in the archive match the application files on the main branch at the time of submission (application revision `f3def63`). Of those, 464 match the original experimental build byte for byte. Seven frontend files cover the [navigation change and its regression tests](../evidence/targeted-replay.md#navigation-checks). In `backend/app/backup.py`, line 37 resolves the Docker Desktop executable relative to `Path.home()` to remove a personal path. The verifier checks both manifests, all archive members, that replacement and the remaining bytes in the file. The launch script uses Docker on PATH.
