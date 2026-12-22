# Adobe Stock Batch Manager

Desktop front end for the existing stock pipeline on Windows 11 and macOS.
Use Python 3.11+ with Tkinter. A separate worker processes the queues.

## macOS app

With Python/Tk, Node.js, the repository's `.venv` and `npm ci` installed, build
the launcher from a clean `main` checkout:

```sh
.venv/bin/python tools/build_stock_manager_app.py
```

Open `output/stock_manager/Adobe Stock Batch Manager.app` in Finder. The app
uses that checkout for settings, queues, output and dependencies. Keep the
checkout at the same path or rebuild the app after moving it.

Install Google Chrome and Microsoft Edge. From the app's **Setup** menu,
sign in to Google Flow and Adobe Stock. Adobe sign-in opens the dedicated Edge
profile under `output/adobe-edge-cdp`, shared by draft uploads. Install the
Playwright Chromium runtime if required by your gflow configuration. Configure
a metadata provider or a working CLI metadata chain before processing live
queues. Use **Offline test (simulation)** to check the interface and worker
first. For live processing, switch off the simulation, select **Cloud** and
**Adobe Stock**, review the queue, and start. The upload saves verified drafts
for manual submission.

**Nano Banana 3** is available under the Cloud image models on macOS and
Windows. It uses Google Flow (`gflow image t2i --model nano3`) and reports
generation failures on the affected asset. The standalone stock CLI accepts
`--image-model nano3` for the same route.

## First run

### Windows

Install Python 3.11+ with Tkinter, Git and Node.js with npm. Install Microsoft
Edge for Adobe and Dreamstime upload automation and Google Chrome for Flow
sign-in. Keep `ffmpeg` on `PATH` for the legacy background-removal command.
Google Cloud CLI provides `gcloud` for application default credentials and
`bq` for reconciliations against a BigQuery billing export.

From the repository directory, install the Python packages (including
`gflow-cli`, `trendspy`, and `trendspyg`) and Node Playwright:

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
~~~

If the virtual environment is missing, first run `python -m venv .venv`.
Install the browser runtime for `gflow-cli` and sign in with an account that has
Google Flow access:

~~~powershell
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\gflow.exe --version
.\.venv\Scripts\gflow.exe auth login --browser chrome
~~~

These commands use the CLI installed in `.venv`. The manager also recognizes
an existing installation on `PATH` or in the Windows `uv` tool directory.
Local image generation additionally requires the `sd-cli` executable and model
files listed under [Production generation routes](#production-generation-routes).

Configure `.env` and Google credentials as for the single-queue pipeline.
Choose **Upload to** before checking queues. **Adobe Stock** saves Adobe drafts
as usual. **Dreamstime** sends JPEGs over FTP, checks the signed-in Dreamstime
Upload History for processing, then uploads and verifies a Dreamstime metadata
CSV with the US$300 SR-EL price. The selected metadata model runs the
Dreamstime prompt directly after image QC. It saves the English title,
description, keywords, and subject categories in `dreamstime_metadata.json`.
CSV export and retries reuse the saved result. Set `DREAMSTIME_FTP_USER_ID` and
`DREAMSTIME_FTP_PASSWORD` in `.env`, and sign in to Dreamstime in the automation
Edge profile. If Dreamstime is still processing the files, **Retry Failed**
checks the existing upload history. Each JPEG transfer batch, including a
compatibility retry, and each CSV transfer requires the **Original Filename**
and **Status** columns to be visible in **Uploads history**. The same check
applies when confirming server processing. If the table is unavailable, the
app plays a Windows alert and waits up to 15 minutes. Open **Uploads history**
in the automation Edge window and complete **Press & Hold** if prompted.
The app resumes when the table is ready. Dreamstime generates its own images with
separate asset IDs and resumes from those assets. Review the destination drafts
before submitting. In the Dreamstime preview, select an older queue with
confirmed Adobe uploads to generate new images for its Adobe-uploaded topics.

Click **Adobe Rejects → Dreamstime** to scan all pages of Adobe Stock's
**Not accepted** list in the signed-in Edge session. The button matches rejected
AST PNG or JPEG filenames to local images, skips assets with a verified
Dreamstime import, and prepares any missing Dreamstime metadata using the
configured Auto Chain. It uploads the matched JPEGs and metadata CSV using the
same Dreamstime FTP and history verification as a normal run. Final submission
is manual. **Open Logs** shows unresolved filenames and the scan and upload
results. Click the same button again to continue after resolving an error.

Choose **Nano Banana Pro** (default) or **Nano Banana 2.1** in the
**Image model** dropdown. The choice overrides `IMAGE_MODEL` for that run
and applies only to new generation. Both cloud models try the installed, signed-in
`gflow` CLI first, one image at a time per run. After receiving an image ID, the
worker logs a random wait before requesting the 2K upscale. Set **gflow pre-upscale (s)**
to edit the 30–120 second default. The **Pause every** controls default to a
15–30 minute pause after every 10 successful gflow generations and upscales.
Enter 0 images to disable batch pauses. A batch pause delays the next gflow
image while metadata and other allowed work can continue.
Flow ignores the queue's `resolution` setting and checks for at least 4,000,000 pixels
and the requested aspect ratio. Flow manifests report `resolution: 2K` and keep
the original queue value under `queue_resolution` when available. After an ordinary Flow
generation or upscale failure, the Vertex AI API uses the queue's original
resolution and API sampling settings for a five-minute cooldown. The next new
image after cooldown tries gflow again. If Flow reports unusual activity, the
worker pauses for a random time in the **gflow unusual activity pause (min)**
range (30–60 minutes by default), then retries the same generation or upscale
once. If the retry reports unusual activity again, Vertex AI handles the rest
of the run. The Activity Log records
the source, fallback, and recovery. Completed images are reused. **Model Calls**
shows total, succeeded, and failed attempts for each step, provider, and model.
Retries count separately, and metadata rejected by validation counts as failed.
The lane panel shows live countdowns for gflow waits, the Vertex AI fallback
cooldown, and timed retries for model requests.

For new metadata, **NIM** is the default. It sends a JPEG preview of the saved image.

| Upload platform | Metadata model order |
| --- | --- |
| Adobe Stock | Step 5 Preview → Nemotron 3.5 Super VL → Gemini 4 Hydrogen (Vertex AI) → Gemini 3.8 Flash (Vertex AI) |
| Dreamstime | Mistral Large 4 → Step 5 Preview → Nemotron 3.5 Super VL → Gemini 3.8 Flash (Vertex AI) |

Set `NIM_API_KEY` (or `NVIDIA_API_KEY`) in the repository's `.env`. The first
model that returns metadata passing validation wins. NIM models that report access
denied, unavailable, or rate limited are skipped for the rest of that run.
Select `gemini-3.8-flash` in the dropdown to use it
directly, or select `gemini-4-hydrogen` to use the configured Vertex AI client.
If directly selected Hydrogen returns HTTP 503, metadata falls back to
`gemini-3.8-flash` through Vertex AI. These selections work with local and cloud
image generation. Offline test mode makes no metadata calls.

The three NIM models in the preset receive a strict JSON Schema for the selected
upload platform. Local metadata validation still checks the result. The Activity
Log records the finish reason returned by NIM, including token-limit stops.

**Parallel assets** runs up to 1, 2, or 3 assets from the active queue at
once. Default is 1. Each asset runs image generation, QC, and metadata in
order. The dashboard shows one progress card per slot with the asset's position
across the selected queues, theme, and current stage. **Show Activity Log** opens
the live raw log in a separate window. The image limit applies to the whole run.
When stopped, active assets finish and queued assets wait for the next run.
Adobe upload starts after all selected queues pass the existing quality gate.
The asset cards then give way to the current Adobe step and the number of drafts
verified in that upload attempt.
The first image generation HTTP 429 stops the run automatically. Active assets
can finish, and Adobe upload is skipped. The manager shows **Rate Limited**.
Use **Retry Failed** later to resume and reuse images already saved.

For Nano Banana Pro, **Temperature** defaults to 1.0 and **Top-p** to 0.95.
Nano Banana 2.1 disables these controls. The **Thinking level** dropdown offers
Minimal, Medium, and High for Nano Banana 2.1, and High for Nano Banana Pro.
**Default** uses Google's model setting (Medium for 2.1 and High for Pro).
In Both mode this setting applies to cloud images only.

**Max new images** works with both:
leave it blank for unlimited, or enter a positive whole number. The limit is
per confirmed run, across the selected queues. One slot is used per asset that starts generation,
even if it fails. Images
already on disk do not use a slot. Select that queue again to resume deferred assets.
The combined upload waits if a selected queue still has unfinished work. The queue's
resolution and one-image-per-asset behavior are unchanged.

The checkout must be on a **clean local main** with
`KY-2000/google-img-generation` as `origin`. The manager fast-forwards from
`origin/main` when possible. If the branches diverge, it creates a local merge
only when the remote changes exclusively add new JSON files under
`queues/incoming/` and those paths do not collide with local files. Other
divergence, an invalid branch or remote, and network errors stop before queue
discovery. Review and integrate code changes locally before starting a live run.
**Push to main** syncs with `origin/main` first, then publishes the committed
tip of local `main` to `origin/main`. It uses the same GitHub credentials as
Git and reports success or rejection in the activity log. A successful
push makes the commit hash open its GitHub diff.

The default CDP endpoint is `http://127.0.0.1:9222`. When upload is ready, the
manager reuses a connected Edge session or starts Edge with the user profile
`.edge-xhs-adobe-automation` in your home directory. Sign in to Adobe if the
profile's session has expired. Clear the CDP field to let Playwright launch
the repository's persistent `.pw-edge-adobe-profile` instead. Set
`ADOBE_USER_DATA_DIR` to override the launch profile in either mode, or
`ADOBE_CDP` to override the default endpoint. Resume with the same Adobe account.

Double-click `start_stock_manager.bat` or run:

~~~powershell
.\start_stock_manager.bat
~~~

To pin a Windows launcher, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\build_stock_manager_launcher.ps1`.
Right-click `output/stock_manager/Adobe Stock Batch Manager.exe` and choose
**Show more options → Pin to taskbar**. Keep the EXE there; the launcher
uses this checkout's existing Python virtual environment.

The window opens with **Offline test** selected. **Run Offline Test** validates
`commercial_background_queue_2026W44_r02.json`, then simulates asset progress
with the selected number of **Parallel assets** cards and the switch to the
selected upload destination. Choose **Dreamstime** under **Upload to** to test a
missing Uploads history table during JPEG upload. The real desktop alert and
Windows sound run, then the simulated table returns after about six seconds.
The test continues through CSV confirmation. It writes a local report and runs
without Git sync, API requests, browser access, FTP, or SQLite updates.
Uncheck **Offline test** to run live with the Git safety checks.

### Run Adobe Stock and Dreamstime in sequence

1. With **Offline test** off, select **Adobe Stock** under **Upload to** and set the generation options for that task. Click **Check Queues**, select the JSON files in **Queue Preview**, then click **Add to Run Queue**. The first task starts automatically after the preview worker exits.
2. When **追加任务** is available, switch **Upload to** to **Dreamstime**, set its generation options, and add its JSON selection. The manager uses each task's saved settings and starts it after the previous worker exits successfully or reaches its configured new-image limit.

You can also append tasks while a live run is generating images or uploading. Set the next task's platform and generation options, click **追加任务**, then select the JSON files and click **Add to Run Queue**. The preview reads the local checkout and the new task goes to the end of the queue. This works for a run started with **Start Selected** as well as a queued run. If the current task finishes successfully while the preview is open and the queue is empty, adding the task starts it immediately.

Use **Pause Run Queue** to request a stop at a safe boundary. A stopped or failed queued task stays at the head of the queue. Click **启动队列** to retry it with saved progress, or select it and click **移除选中任务** to remove it. If a directly started run fails or is stopped, any tasks you appended wait for you to start the queue. If a selected JSON changes after you add it, review and add the updated selection again. Keep the manager open while the queue runs. Pending tasks are held for the current app session.

### Production generation routes

Choose **Cloud**, **Local (MiniMax)**, or **Both** under **Production images**. Both routes
let you select their JSON queues independently and share the existing QC, metadata, staging,
and draft upload pipeline. Cloud uses the selected Google image model and
metadata model. Local generates with MiniMax H3 Image at the queue's resolution
and aspect ratio, then uses the same selected metadata model and fallback as Cloud.
Local processes one asset at a time. **Max new images** applies separately to
each selected route. Cloud retains the **Parallel assets** setting.

**Both** generates images concurrently. The first batch to finish preparation
starts uploading. The other batch waits for that upload to finish. Cloud and
Local tabs show their own totals, generation, metadata, and upload progress.
Select **Both** before confirming queues to run the two routes together. The
manager holds a shared production lock, so a second window cannot add a separate
Cloud run to an active Local-only run.

To generate on the local GPU while a separate cloud batch is running, select
**Local (MiniMax)** and enable **Prepare only · upload later**. This uses the
current clean local `main` checkout and a separate local production lock. It
saves the images, QC, and metadata in the regular production registry. After
the cloud batch is finished, turn off the option and select the same platform
and queues to upload the prepared assets. The regular Local run reuses those
images. Only one job can use the local production slot at a time.

The top counters combine both routes. A failure in one route leaves the other route running. Resume
reuses each route's saved images and uploaded-draft receipts independently.
Local variants receive distinct AST IDs in the existing registry, so both
images can be uploaded with distinct filenames. Local upload receipts live
under `output/stock_manager/adobe_receipts/local`.

Cloud and Local upload through the same configured Adobe Edge session in
sequence. The default CDP endpoint is **9222**. With Local selected, a blank
endpoint also uses **9222**. Each run's `cloud` and `local` folders contain its lane reports
and logs. The parent report contains both outcomes. Production images remain
under `output/assets/<AST ID>`.

### Move stock output to an H drive

Close Batch Manager and stop any scripts writing to `output`. In PowerShell at
the repository root, run `powershell -NoProfile -ExecutionPolicy Bypass -File
.\tools\move_stock_output.ps1` to preview the copy. Run the same command with
`-Apply` to copy and verify the files, then switch `output` to a Windows directory
junction pointing at `H:\StockAssets\google-img-generation\output`.
Use `-Destination` for a different dedicated, empty folder.

New files written through `output` then land on H. The existing registry paths
still work, and existing junctions to archived assets remain in place. The C
drive copy is retained as `output-before-stock-migration`. Open the Gallery and
check the existing Adobe and Dreamstime batches before removing that backup.
The registry under `data` stays in the repository.

For a manual copy, use `robocopy` with `/E /SJ /SL /COPY:DAT /DCOPY:DAT /R:0 /W:0`
to preserve existing links. Run it again with `/L` and check for exit code 0
before renaming `output` to `output-before-stock-migration` and creating the
junction with `New-Item -ItemType Junction -Path .\output -Target <destination>`.
If a previous local generator left an inaccessible scratch folder, verify the
asset's saved `original.png` first. The script accepts
`-SkipGeneratorScratch assets\AST123456\local-example` for that specific
scratch folder, which remains in the backup.

**Offline test** simulates the selected routes without API calls or uploads.
**Local Image Test** remains a preview-only mode with a default of one image.

### Local image test

Select **Local Image Test (MiniMax H3)**, click **Run Local Image Test**, and
select a queue JSON from `queues/incoming`. This uses the same prompt builder
as production. **Max new images** is optional and defaults to one in this mode.
Previews use a 2048-pixel long edge and keep the queue's aspect ratio. The app
runs one local image at a time and displays elapsed time and the six sampling
steps in the progress card. **Open Output Folder** opens the local results.
Local previews and logs stay in the selected run's `local_images` directory and
parent run directory. The test requires no cloud generation, metadata API, Git
sync, Adobe upload, or production registry access.

Configure the following paths in the repository's `.env`. Use a Windows build
of [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp/releases)
with MiniMax H3 Image support and the three files listed in the
[Unsloth model card](https://huggingface.co/unsloth/MiniMax-H3-Image-GGUF).

```dotenv
LOCAL_SD_CLI=C:/AI/stable-diffusion/sd-cli.exe
LOCAL_H3_DIT=C:/AI/models/minimax_h3_image_pruned-Q4_K_M.gguf
LOCAL_H3_TEXT_ENCODER=C:/AI/models/qwen3vl_32b_minimax_h3-Q4_K_M.gguf
LOCAL_H3_TEXT_ENCODER_Q2=C:/AI/models/qwen3vl_32b_minimax_h3-Q2_K_M.gguf
LOCAL_H3_TEXT_ENCODER_Q4=C:/AI/models/qwen3vl_32b_minimax_h3-Q4_K_M.gguf
LOCAL_H3_VAE=C:/AI/models/diffusion_pytorch_model.safetensors
```

**Local text encoder** selects Q2 or Q4 for Local Image Test and the Local
production route. The desktop defaults to Q4.

**Image model** selects the local image weights in Local mode and Local Image
Test. In **Both** mode, use **Local model**. The current Q4 weights use
`LOCAL_H3_DIT`, with `LOCAL_H3_DIT_Q4` available as an override. Set
`LOCAL_H3_DIT_Q5` or `LOCAL_H3_DIT_Q8` to the corresponding GGUF file to add
that model to the picker.

`LOCAL_SD_CLI` may be omitted if `sd-cli` is on `PATH`. The runner uses CPU
offload, memory mapping, and VAE tiling. The text encoder executes on CPU,
while the diffusion model and tiled VAE use CUDA with a 5 GiB GPU budget.
VAE tiles default to **1024×1024** in preview and production modes.
The diffusion model requests native CUDA SageAttention, with the runtime's
flash/default attention fallback for unsupported operations.

The local `work_io/topic_finder/manager_baseline.json` snapshot skips the
existing queue contents except r02 in live runs. It does not mark anything
uploaded. New or changed content is considered normally. To create the initial
snapshot on another installation, use `stock_batch_manager.py --snapshot-baseline`
with the project's Python. The command refuses to overwrite an existing snapshot.

In live mode, **Check Queues** syncs Git and opens a read-only preview.
If the worktree is dirty, the worker checks again every five seconds and opens
a fresh preview when Git is clean. Use **Cancel Queue Check** to stop waiting.
It reports new and updated JSONs pulled in that sync, pending queues, themes,
the total images in each queue, and how many are estimated to need generation.
All queues start unchecked. Click the Cloud or Local status checkbox to choose
individual JSON files for that route. Each route has its own **All** and
**Clear** controls, and its selected JSON and image counts appear below the
table.
**Start Selected** authorizes paid model calls and upload to Adobe drafts for
the checked queues in each route. Closing the preview cancels the run. If the checkout, queues, or
their previewed progress change while it is open, check queues again.
Final Submit is always manual. **Retry Failed** opens the same preview.
**Stop After Active Assets** and closing the window wait for a safe boundary;
a request already running may finish.

## Files, state, and ordering

- Scan `queues/incoming/` recursively. Production objects and Finder arrays
  must pass the repository JSON Schemas and Python contracts. A wholly
  unnumbered production queue is allowed; mixed IDs are an error. Files ending
  in `.example.json` are listed as templates and never generated or uploaded.
- Sources sort by `generated_at`, then path. Finder arrays use the synced
  commit time. Identical copies are skipped. Incompatible contents for a
  known `run_id`, duplicate AST IDs, and partial overlaps with another
  Finder batch are blocked. A complete, unchanged legacy Finder batch
  adopts its original run and AST IDs. Use a new run ID for a new batch.
- Production copies live under `work_io/topic_finder/runtime_queues/`.
  Missing IDs are allocated there, considering local queues, asset outputs,
  SQLite assets, candidate reservations and the allocator's high watermark.
  Finder conversion uses a content-derived run ID, so distinct batches on
  the same date do not collide. Original JSON files are left untouched.
  Git-ignored local JSON can run; tracked incoming JSON still syncs.
- Queue and asset states are stored in `data/stock_pipeline.sqlite`. Completed
  assets are reused. Invalid files are visible in the preview and cannot be
  selected. Discovery checks conflicts across all incoming queues before
  selection. Any selected queue that fails or stays incomplete blocks the
  combined upload for that selection.
- Images and metadata retain their existing paths under `output/assets/`.
  Combined manifests and CSVs are in `output/adobe_batches/BATCH_COMBINED_*/`.
  Every manifest row identifies the source file, commit, content hash, run,
  asset, and prepared image hash.
- Activity logs, JSON and Markdown reports are under
  `output/stock_manager/runs/`. **Open Logs** opens the current run folder.
- **Open ChatGPT + Copy Error Log** refreshes the redacted excerpt from the
  current run, or the most recent run with an error, and opens the local chat configured in
  `output/stock_manager/support_chat.txt`. Paste it into the composer with
  **Ctrl+V**. To change the destination, save the chat's desktop deep link in
  that file.

## Draft recovery and limits

Managed upload reuses Playwright and reconciles exact filenames. It records
an attempt for each PNG before sending an image batch, imports CSV metadata, sets Illustrations
and Generative AI, saves, then reloads to verify the filename, title,
keywords, category and flags. It writes a saved receipt under
`output/stock_manager/adobe_receipts/` **before** updating SQLite. If a
database update fails, Start replays the receipt without sending the file
again. Existing legacy `UPLOADED_DRAFT` states are respected.
During upload, a stop request takes effect between image batches or drafts.
With Playwright 1.58 or newer, Batch Manager uses local file paths over CDP
and groups PNGs into batches of up to 120 MB. Older Playwright versions use
the 45 MB batches. The Adobe upload wait for larger batches scales with size.

- **Login expired:** sign in again with the same account/profile and retry.
  Local generation is reused.
- **Partial upload:** retry. An attempted file still visible by exact name
  resumes metadata and save without re-upload. An untracked draft is only
  adopted if its saved fields and flags already match.
- **Attempted file not visible:** stop and check drafts and submission history.
  It might have been accepted, submitted, deleted, or hidden by the page.
  Only after confirming Adobe never accepted it, move the corresponding
  `*.attempt.json` out of the receipt folder if you want to retry.
  Never remove a `*.saved.json` to retry a confirmed draft.
- **Grid filters or DOM changes:** the worker scans every page of the English
  **Uploaded Files → New → File types: All** grid before uploading. If it
  cannot account for the reported draft count or verify a saved field, check
  the page filter and the inventory counts in the run log.
- **Sudden shutdown:** the next Start reuses local artifacts and saved
  receipts. A model request interrupted before its result was written
  locally may need to be retried. Do not run the manual pipeline or other
  upload jobs against the same assets while the manager is running.

## Scheduled Cron Jobs (Windows & macOS)

The **定时任务 (Cron)** tab manages any number of recurring scheduled jobs identically on Windows and macOS:

- **Storage**: Saved locally in `output/stock_manager/cron_jobs.json` (one JSON store shared by the UI and CLI).
- **Multiple runs per day**: Each job accepts multiple `HH:MM` time slots (e.g., `08:30, 14:30, 21:00`) plus weekday selection (`每天` / `工作日` / `周末` / custom days), and you can create as many independent jobs as needed.
- **Configurable per job**:
  - **Task type**: Image generation & upload (`generate`), Topic research & queue planning (`research`), or combined research + generation (`research_and_generate`).
  - **Generation method**: `gflow` (cloud with saved fallback), `gflow_only` (zero paid Vertex API fallback), `vertex` (direct Vertex AI API), or `local` (MiniMax H3 `Q4`/`Q8`).
  - **Target platform**: `Adobe Stock`, `Dreamstime`, or `both` (Adobe + Dreamstime sequentially), with optional draft upload toggle (never clicks final Submit).
- **Native OS scheduler sync**:
  - **Windows**: Registers/updates/removes multi-trigger tasks (`StockBatchManager_<job_id>`) in **Windows Task Scheduler** under your interactive user logon.
  - **macOS**: Writes/loads/unloads native LaunchAgents (`~/Library/LaunchAgents/com.ky2000.stockbatchmanager.<job_id>.plist`) with multi-slot `StartCalendarInterval` arrays and `ProcessType: Interactive`.
  - Both OS schedulers execute the identical cross-platform runner: `tools/run_scheduled_job.py --job-id <id>`, writing per-run logs to `output/stock_manager/cron_runs/<job_id>/`.

## Offline checks

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
node --test tests/adobe_managed_upload.test.mjs tests/adobe_upload_playwright.test.mjs
~~~

The integration tests exercise real temporary SQLite and the existing pipeline
with mock image/metadata generation and mock upload. JavaScript tests simulate
Adobe and check receipt-based recovery. Neither test uses paid generation or
a live Adobe account.

### Mac 与 Windows 同时生图

- 两台机器先停止旧版任务，更新到相同版本，再重新启动。已经运行的旧进程不会自动获得保护。各用独立的本地 SQLite 数据库，保留本地运行队列。不要复制或同步数据库、运行队列和生成目录。
- 自动编号按操作系统分段。Mac 使用 AST1000000–AST4999999，Windows 使用 AST5000000–AST8999999，其他系统使用 AST9000000–AST9999999。每段按一台设备设计，区间用尽即停止。既有编号和手填编号不改写。新队列建议留空编号。
- 批处理、定时任务和 run_stock_pipeline.py 在提交图片前，通过 origin 的 stock-queue-claims-v1 分支竞争领取。只在首次领取时写入摘要，不发布选题、图片或本机路径。两端都需要对同一 GitHub 仓库有非交互读写权限。连接失败时停止，恢复后重跑。不要合并、改写或删除领取分支。
- 队列内容和运行编号分别登记。相同队列即使变更文件名、排序或分配了不同编号，也只由一个设备和运行批次处理。另一端显示 CLAIMED_ELSEWHERE 并继续下一队列。领取整队后即使只完成一部分也不自动过期，需在原设备用同一数据库和原路线续跑。需要重试旧任务时，先从原队列运行以登记归属。
- 已完成的历史任务不会自动补登。此机制不能识别两份不同队列中仅部分重复的素材，也不处理服务端生成成功而本地下载失败后的重复请求。跨设备同步新选题仍需正常提交源队列。
