# stock-2d-json-rules

Private Agent Skill for [`KY-2000/google-img-generation`](https://github.com/KY-2000/google-img-generation) — codifying hard production rules for Adobe Stock / Dreamstime image JSON queues.

## 核心红线 / Core Rules

1. **风格化非写实美术红线（Stylized Non-Photorealistic Art Only）**
   - **允许**：2D 矢量/扁平/Duotone/Monoline 线稿、水彩、水粉、版画、2D 无缝纹样与 4-Icon 设计师套件，**以及**风格化 2.5D / 3D 卡通、软陶黏土（Claymation/Claymorphism）、盲盒哑光潮玩 3D、羊毛毡/毛绒、针织钩织、立体剪纸、等轴 2.5D/3D 图标与手绘插画。
   - **严禁**：拟真写实照片、日常纪实摄影、棚拍微距静物、写实产品展台/石材/金属/玻璃摄影、超写实 3D 渲染，以及相机/镜头/景深术语。
2. **严格零文字 / 防“粉红大象效应”（Strict Zero-Text Prompt Hygiene）**
   - 禁止在正向 `prompt` 中出现诱发文字排版的词（`poster`、`menu`、`flyer`、`checklist`、`headline`、`copy field` 等）、徽章缩写/年份/货币符号及大写分段标题。
   - `negative_prompt` 仅保留结构性排除词，严禁填入具体假文字样例。
3. **设计师 4-Icon 生产规范（4-Icon-Per-Image Standard）**
   - `1:1` 4K、纯白底隐形 2×2 四象限（无网格线/方框/杂乱背景），默认 2D 矢量按 Duotone / Flat / Monoline 均衡配比，也可按需轮换 3D Claymorphism / Isometric 2.5D / Matte Vinyl 卡通图标；全库查重 0 冲突，通过 `validate_topic_queue()`、`prepare_queue_asset_ids()`、`batch_manager.discover()` 与 GitHub SHA-256 回读验证。

## 目录结构 / Repository Layout

```text
stock-2d-json-rules/
├── SKILL.md                              # Agent Skill 主指令文件（含 YAML frontmatter）
├── references/
│   ├── style_catalog.json                # 从 GitHub Top 3 高星 Skill 蒸馏的 21 种非写实美术风格配方
│   └── trends_keywords_stylized.txt      # 统一管理的 Google Trends 买家意图种子词包
├── scripts/
│   └── audit_2d_queue.py                 # 零依赖 0-Token Python 门禁 + 单 Icon 查重校验脚本
└── README.md
```

## 快速用法 / Quick Usage

### 1) 队列门禁 + 0-Token 全库主题/单 Icon 双层查重
```bash
python3 scripts/audit_2d_queue.py --dedup-repo /path/to/google-img-generation /path/to/google-img-generation/queues/incoming/agy_icon_set_crawler_*.json
```
返回码 `0` 表示全部通过非写实美术风格、零文字与主题/单 Icon 查重门禁；返回码 `1` 会逐条列出违规条目与撞车图标。

### 2) 校验风格配方目录自身合规性
```bash
python3 scripts/audit_2d_queue.py --audit-style-catalog references/style_catalog.json
```

### 3) 本地一键调用 Skill 词包跑 Google Trends
```powershell
python tools/fetch_google_trends.py --keywords-file ..\stock-2d-json-rules\references\trends_keywords_stylized.txt --preset none --skip-rss --skip-categories --gprop images --timeframe "today 3-m" --include-related
```
