# Graphify 知识图谱与仓库架构总览 (`google-img-generation`)

本仓库已集成 **Graphify** 本地知识图谱（`graphifyy` CLI + Antigravity Skill + Git Hooks），用于将代码 AST 结构与项目文档语义映射为可快速检索的持久化图谱，大幅降低阅读代码与跨模块排障的上下文开销。

---

## 1. 扫描概览与指标

- **扫描范围**：144 个核心文件（117 个代码/配置/Schema 文件 + 27 份 Markdown/Prompt 文档，约 21.1 万词）
  - 已通过仓库根目录 [`.graphifyignore`](../.graphifyignore) 排除 `queues/`（批量生产队列数据 JSON）、`work_io/`、`data/`、`adobe_upload_test_2160x3840/`、`tmp*/` 等非架构数据目录，保持图谱轻量与高信噪比。
- **图谱规模**：**2,703 个节点**、**8,645 条边**、**106 个语义社区**、**9 条跨模块超边（Hyperedges）**
- **边置信度分布**：92% `EXTRACTED`（确定性 AST / 显式文档引用） · 8% `INFERRED`（语义推断，平均置信度 0.87）
- **循环依赖检测**：`graphify cycles` 检测结果为 **0 个循环导入依赖**
- **Token 压缩基准**：`graphify benchmark` 实测平均单次查询约 1,852 tokens（相比全量阅读 ~176,133 tokens 减少 **95.1x**）

---

## 2. 系统架构拓扑

```mermaid
flowchart TB
    subgraph UI["桌面端与调度入口"]
        Desktop["Desktop GUI<br/>stock_batch_manager.py:869"]
        PlannerTab["PlannerTab (Tab 1 规划)<br/>stock_pipeline/manager_planner.py:488"]
        VideoTab["VideoManagerTab (视频队列)<br/>stock_pipeline/manager_video.py:305"]
        StatsTab["StatsRecoveryTab (统计恢复)<br/>stock_pipeline/manager_stats_tab.py"]
        CronTab["CronSchedulerTab / CronJob<br/>stock_pipeline/cron_scheduler.py:183"]
    end

    subgraph Planning["选题研究与队列规划"]
        Trends["GoogleTrendsCollector<br/>stock_pipeline/google_trends.py"]
        Planner["plan_stock_queue()<br/>stock_pipeline/queue_planner.py:3366"]
        Contracts["Contracts & Queue IDs<br/>stock_pipeline/contracts.py · queue_ids.py"]
        Catalogs["Creative Catalogs & Prompts<br/>config/visual_styles.json · config/prompts/"]
    end

    subgraph Core["核心生产与恢复引擎"]
        RunMgr["run_manager()<br/>stock_pipeline/batch_manager.py:311"]
        Recovery["run_recovery()<br/>stock_pipeline/manager_stats.py:660"]
        Lanes["Multi-Lane Execution<br/>stock_pipeline/manager_lanes.py"]
        Pipeline["StockPipeline<br/>stock_pipeline/orchestrator.py:47"]
        Registry[("Registry (SQLite 状态核心)<br/>stock_pipeline/registry.py:56")]
        GitSync["Clean Main Git Sync<br/>stock_pipeline/manager_runtime.py"]
    end

    subgraph Providers["模型路由与生成后端"]
        GFlowImg["GFlowImages & GFlowPacing<br/>stock_pipeline/gflow_image.py:823"]
        GFlowVid["GFlowVideos & Video QC<br/>stock_pipeline/gflow_video.py · video_qc.py"]
        VertexLocal["Vertex AI / Local MiniMax H3<br/>main.py · stock_pipeline/local_image_test.py"]
        MetaChain["CLI / NIM / OpenRouter Metadata Chain<br/>stock_pipeline/cli_metadata.py · cli_models.py"]
        Usage["CliUsageTracker & Billing<br/>stock_pipeline/cli_usage.py · ai_usage.py"]
    end

    subgraph Delivery["平台交付与独立工作流"]
        Adobe["Adobe Stock Draft Uploader (Playwright)<br/>stock_pipeline/adobe_uploader.py · tools/adobe_upload_playwright.mjs"]
        Dreamstime["Dreamstime FTP & Rejections Transfer<br/>stock_pipeline/managed_dreamstime.py · dreamstime_rejections.py"]
        XHS["XHS Wallpaper Batch Workflow<br/>xhs_wallpaper_workflow.py · tools/xhs_download_playwright.mjs"]
    end

    Desktop --> PlannerTab & VideoTab & StatsTab & CronTab
    PlannerTab --> Trends & Planner & Catalogs
    Planner --> Contracts
    Desktop --> RunMgr & Recovery & GitSync
    CronTab --> RunMgr
    RunMgr --> Lanes --> Pipeline --> Registry
    Recovery --> Registry
    Pipeline --> GFlowImg & GFlowVid & VertexLocal & MetaChain
    MetaChain --> Usage
    Planner --> Usage
    Pipeline --> Adobe & Dreamstime
    XHS --> VertexLocal & Adobe
```

---

## 3. 核心枢纽节点（God Nodes）

以下节点在图谱中连接度最高，是理解、修改和排障本仓库时的核心锚点：

| 排名 | 符号 | 连接边数 | 定义位置 | 核心职责 |
|---:|---|---:|---|---|
| 1 | `Registry` | 143 | [`stock_pipeline/registry.py:56`](../stock_pipeline/registry.py#L56) | SQLite 资产状态机核心，负责 AST ID 幂等分配、断点续传、批次记录与统计数据源 |
| 2 | `ManagerTests` | 102 | [`tests/test_batch_manager.py`](../tests/test_batch_manager.py) | Batch Manager 端到端行为与恢复测试集 |
| 3 | `Desktop` | 86 | [`stock_batch_manager.py:869`](../stock_batch_manager.py#L869) | Tkinter 桌面主界面，串联规划、生产队列、预览筛选、活动日志与平台交付 |
| 4 | `StockPipeline` | 83 | [`stock_pipeline/orchestrator.py:47`](../stock_pipeline/orchestrator.py#L47) | 单资产/批次生产编排器（Prompt 渲染 → 出图 → QC → 元数据 → 打包） |
| 5 | `run_recovery()` | 80 | [`stock_pipeline/manager_stats.py:660`](../stock_pipeline/manager_stats.py#L660) | 队列状态巡检、缺失文件识别与失败资产一键恢复 |
| 6 | `run_manager()` | 79 | [`stock_pipeline/batch_manager.py:311`](../stock_pipeline/batch_manager.py#L311) | 批量生产主循环，协调多平台/多线路执行、断点检查与失败回退 |
| 7 | `GFlowImages` | 73 | [`stock_pipeline/gflow_image.py:823`](../stock_pipeline/gflow_image.py#L823) | Google Flow 多账号 Profile 轮换、直连路由（`direct_http`）、403/47 限流冷却与生图/放大封装 |
| 8 | `PlannerTab` | 71 | [`stock_pipeline/manager_planner.py:488`](../stock_pipeline/manager_planner.py#L488) | Tab 1 交互式选题研究、风格配置、草稿编辑与队列移交 |
| 9 | `plan_stock_queue()` | 67 | [`stock_pipeline/queue_planner.py:3366`](../stock_pipeline/queue_planner.py#L3366) | 结合 Google Trends、历史去重与局部修复的 AI 队列规划入口（图片/视频/Remix） |
| 10 | `VideoManagerTab` | 49 | [`stock_pipeline/manager_video.py:305`](../stock_pipeline/manager_video.py#L305) | 视频队列管理、GFlow 认证检查与视频批处理界面 |
| 11 | `GFlowPacing` | 47 | [`stock_pipeline/gflow_image.py:666`](../stock_pipeline/gflow_image.py#L666) | GFlow 单账号节流冷却、防 WAF 切换、配额冷却持久化与重试策略 |
| 12 | `CronJob` | 43 | [`stock_pipeline/cron_scheduler.py:183`](../stock_pipeline/cron_scheduler.py#L183) | 跨平台定时任务模型（Windows Task Scheduler / macOS launchd / Linux crontab） |

---

## 4. 生成的知识图谱产物（`graphify-out/`）

`graphify-out/` 下的可移植核心产物**已纳入 Git 跟踪并同步到远端**（方便 Windows 与 macOS 拉取后直接查看图谱与 Wiki）；仅本机缓存与平台相关文件（`cache/`、`.graphify_python`、`.graphify_root`、日期备份目录等）在 `.gitignore` 中忽略。主要产物如下：

| 文件 / 目录 | 说明 |
|---|---|
| `graphify-out/graph.json` | 完整 GraphRAG 知识图谱 JSON（供 CLI 与 AI Agent 毫秒级结构化查询） |
| `graphify-out/GRAPH_REPORT.md` | 架构审计报告（God Nodes、跨社区惊喜连接、知识缺口、建议探索问题） |
| `graphify-out/graph.html` | 交互式力导向图谱（直接在浏览器打开） |
| `graphify-out/GRAPH_TREE.html` | D3 v7 可折叠层级架构树（直接在浏览器打开） |
| `graphify-out/google-img-generation-callflow.html` | 中文 Mermaid 架构与调用链可视化页面（16 张交互式 Mermaid 图 + 调用表） |
| `graphify-out/wiki/index.md` | Agent 友好型 Wiki 导航入口（共 119 篇按社区拆分的 Markdown 文章） |
| `graphify-out/manifest.json` | 增量更新文件指纹清单 |

---

## 5. 常用查询与维护命令

### 精准结构化查找（极低 Token 消耗）

```powershell
graphify def StockPipeline            # 查找符号定义位置与源码行
graphify callers run_manager          # 查找所有调用点（内置 rg 交叉校验）
graphify callers Registry --depth 2   # 向上追踪多层调用链
graphify callees plan_stock_queue     # 查找内部调用了哪些函数
graphify chain Desktop run_manager    # 查找两个符号之间的最短调用路径
graphify importers stock_pipeline/registry.py  # 查找导入该模块的所有文件
graphify tests GFlowImages            # 查找覆盖该符号的测试文件
graphify outline stock_pipeline/batch_manager.py  # 列出文件符号大纲
```

### 架构级探索与健康检查

```powershell
graphify query "How does Adobe Stock draft upload handle retries and recovery?"
graphify path "PlannerTab" "Registry"
graphify explain "GFlowPacing"
graphify god-nodes --top 15
graphify cycles
graphify benchmark
```

### 手动更新与导出

```powershell
graphify update .                       # 增量更新代码 AST 图谱（纯本地，零 LLM 成本）
graphify export html                    # 重新导出 graph.html
graphify export wiki                    # 重新导出 graphify-out/wiki/
graphify tree                           # 重新导出 GRAPH_TREE.html
graphify export callflow-html --lang zh-CN  # 重新导出中文调用链 HTML
```

> 若修改了 Markdown 文档 / Prompt 模板并希望同步刷新文档的语义节点，请在 Antigravity 中运行 `/graphify . --update`。

---

## 6. Git 提交自动触发机制

本仓库已通过 `graphify hook install` 安装以下 Git Hooks（位于 `.git/hooks/`）：

- **`post-commit`**：每次执行 `git commit` 后自动检测本次提交的变更文件（`git diff --name-only HEAD~1 HEAD`），在后台以无弹窗独立进程增量重建代码图谱（更新 `graphify-out/graph.json`、`graph.html`、`GRAPH_REPORT.md`、`google-img-generation-callflow.html`），**不会阻塞 `git commit` 返回**；若某次提交**仅修改 `graphify-out/`**，Hook 会自动跳过以避免循环重建。
  - 提示：由于 `graphify-out/` 已跟踪以便多端同步，提交代码后等待后台重建完成即可顺手提交更新后的 `graphify-out/`，保持工作区干净以通过 `stock_batch_manager.py` 的 Clean Main Git Sync 检查。
- **`post-checkout`**：切换分支时自动后台重建代码图谱。
- **`post-merge` / `post-rewrite`**：完成 `git merge` 或 `git rebase` 后自动刷新代码图谱。

### 排查与控制命令

```powershell
graphify hook status                    # 检查所有 Git Hook 与 merge driver 状态
graphify hook install                   # 重新安装或升级 Git Hooks
graphify hook uninstall                 # 卸载 Git Hooks
```

- **后台重建日志**：`~/.cache/graphify-rebuild.log`（`C:\Users\tanke\.cache\graphify-rebuild.log`）
- **单次临时跳过 Hook**：设置环境变量 `GRAPHIFY_SKIP_HOOK=1` 后再执行 `git commit`
- **Antigravity 自动规则**：已安装全局技能 `~/.gemini/config/skills/graphify/SKILL.md` 及仓库级常驻规则 [`.agents/rules/graphify.md`](../.agents/rules/graphify.md)，后续对话中 Antigravity 会自动优先查询知识图谱。
