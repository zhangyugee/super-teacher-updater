---
name: super-teacher-updater
description: >-
  自动更新配置中心的 superTeacher（premierTeacher.conf）教师名单。
  当用户发送包含飞书表格链接的更新消息时，自动从飞书提取教师 ID 列表，
  然后调用配置中心 API 更新 international-gw 的 premierTeacher.conf。
  Use when the user sends messages containing feishu.cn/wiki URLs with
  "名单" and "更新"/"添加"/"辛苦添加", or mentions 更新superTeacher,
  更新premierTeacher, 圈定老师, super teacher updater.
---

# SuperTeacher 更新 Skill

自动化更新配置中心 `international-gw`（appId=144）中的 `premierTeacher.conf` 教师名单。
本 skill 自包含，无需依赖其他 skill。

## 触发条件

以下任一场景应使用此 skill：
- 用户消息包含飞书链接 + "名单" + "更新"/"添加"/"辛苦"
- 用户提到"更新 superTeacher"或"更新 premierTeacher"或"圈定老师"
- 消息格式类似："Hello，KSA Major名单{url}， trial名单{url} 今日有更新哦~辛苦添加"

## 环境准备（首次使用）

```bash
# 1. 安装 Python 依赖
pip3 install requests pycookiecheat playwright

# 2. 安装 Playwright 浏览器（飞书提取用）
python3 -m playwright install chromium

# 3. 配置中心 cookie（自动管理，无需手动操作）
#    脚本会自动从 Chrome 读取 cookie（通过 pycookiecheat），
#    过期时也会自动刷新。只需确保已在 Chrome 中登录过配置中心即可。
```

Cookie 自动管理机制：
- 首次运行时，自动从 Chrome 浏览器读取配置中心 cookie 并缓存到 `~/.config-center/cookie-<env>.txt`
- 后续运行直接使用缓存，无需重复获取
- 当 cookie 过期（API 返回 302 登录重定向）时，自动从 Chrome 重新读取并刷新缓存
- 刷新失败时提示用户在 Chrome 中重新登录配置中心
- 备用方案：`python3 SKILL_DIR/scripts/update_config.py --env prod --action save-cookie --curl "cURL命令"`

## 路径约定

- `SKILL_DIR` = 本 SKILL.md 所在目录的绝对路径
- `scripts/extract_ids.py` — 飞书表格 ID 提取
- `scripts/update_config.py` — 配置中心读取/对比/更新/cookie 管理（含 diff 功能）

## premierTeacher.conf 格式

```json
{
  "sa": {
    "TRIAL": [60157417, 60223551, ...],
    "OTHER": [59919918, 59925877, ...]
  },
  "k2": {
    "TRIAL": [...],
    "OTHER": [...]
  }
}
```

- 第一层 key：国家 code
- 第二层 key：`TRIAL`（试听课）或 `OTHER`（正式课/Major）
- 值：教师 ID 列表（Long 数组）

## 国家映射

| 用户消息关键词 | 国家 code |
|--------------|----------|
| KSA | sa |
| Korea / KR | k2 |

如果无法识别国家，停止并询问用户。

## 类型映射

| 名称关键词（不区分大小写） | 配置 key |
|------------------------|---------|
| trial | TRIAL |
| Major | OTHER |

## 完整工作流

### Step 1: 解析用户消息

从用户消息中提取：
1. **飞书 URL 列表**：所有 `https://xxx.feishu.cn/wiki/xxx?sheet=xxx` 格式的链接
2. **名称标签**：每个链接前面紧邻的描述词（如 "KSA Major名单" 中取 "KSA Major"）
3. **国家 code**：根据国家映射表转换（如 KSA → sa）
4. **类型 key**：根据类型映射表转换（如 Major → OTHER，trial → TRIAL）
5. **mapping 参数**：根据上述解析生成 `"Name=country.TYPE"` 格式的映射列表

**解析示例：**
> Hello，KSA Major名单https://xxx.feishu.cn/wiki/xxx?sheet=hs2zvM， trial名单https://xxx.feishu.cn/wiki/xxx?sheet=hMlj0h 今日有更新哦~辛苦添加

解析结果：
- URL1 → 标签 "KSA Major" → 国家 `sa`，类型 `OTHER` → mapping: `"KSA Major=sa.OTHER"`
- URL2 → 标签 "trial" → 国家 `sa`（继承前一个的国家），类型 `TRIAL` → mapping: `"trial=sa.TRIAL"`

### Step 2: 从飞书提取教师 ID（存到临时文件）

**原理**：自动从 Chrome 读取飞书 Cookie → Playwright headless 打开飞书表格 → 全选复制(⌘A + ⌘C) → 剪贴板读取 → 解析 A 列中 5 位及以上纯数字 ID

**前置条件**：用户已在 Chrome 浏览器中登录飞书（脚本通过 pycookiecheat 自动读取 Chrome cookie）

**重要**：使用 `>` 重定向将输出存到临时文件，避免在 Agent 上下文中传递大量 ID 数据。

```bash
python3 SKILL_DIR/scripts/extract_ids.py \
  --urls "url1" "url2" \
  --names "KSA Major" "trial" \
  > /tmp/feishu_ids.json
```

单链接模式：
```bash
python3 SKILL_DIR/scripts/extract_ids.py \
  --url "https://xxx.feishu.cn/wiki/xxx?sheet=yyy" \
  > /tmp/feishu_ids.json
```

**输出格式**（stdout JSON，重定向到文件）：
```json
[
  {"sheet_id": "hs2zvM", "name": "KSA Major", "count": 22, "ids": [59919918, ...]},
  {"sheet_id": "hMlj0h", "name": "trial", "count": 15, "ids": [60157417, ...]}
]
```

**错误处理：**
- `login_required` → 提示用户在 Chrome 中重新登录飞书
- `empty_clipboard` → 页面可能未完全加载，重试一次
- macOS Keychain 弹窗 → 提示用户点击"允许"（首次运行的正常行为）
- 数据量大的表格可能需要更长加载时间
- Cookie 过期后在 Chrome 中重新登录飞书即可

### Step 3: 对比差异并生成合并配置（一步完成）

使用 `update_config.py --action diff` 一条命令完成「读取配置中心 → 对比差异 → 展示预览 → 生成合并配置」：

```bash
python3 SKILL_DIR/scripts/update_config.py --env prod --action diff \
  --feishu-file /tmp/feishu_ids.json \
  --mapping "KSA Major=sa.OTHER" "trial=sa.TRIAL" \
  --output /tmp/premierTeacher_new.json
```

**脚本自动完成：**
1. 从 `/tmp/feishu_ids.json` 读取飞书提取数据
2. 直接复用内部 `read_config` 读取配置中心现有配置（无 subprocess 开销）
3. 根据 `--mapping` 参数对比每个国家+类型的 ID 列表
4. 展示变更预览（新增/移除数量和具体 ID）
5. 如果有变更且指定了 `--output`，将合并后的完整配置写入文件

**输出示例：**
```
=== premierTeacher.conf 变更预览 ===

sa.OTHER: 22个 → 25个（+3 新增, -0 移除）
  新增: [12345678, 12345679, 12345680]
sa.TRIAL: 15个 → 18个（+5 新增, -2 移除）
  新增: [60001111, 60002222, ...]
  移除: [60003333, 60004444]

其他国家/类型（k2, ae）不变。
```

**如果无变更**，脚本输出 `✓ 配置已是最新，无需更新。` 并以 exit code 0 退出，**流程到此结束**。

**如果有变更**，向用户展示预览并等待确认后才继续。

### Step 4: 通过 API 更新配置中心

用户确认后，使用 Step 3 生成的合并配置文件更新配置中心：

```bash
python3 SKILL_DIR/scripts/update_config.py --env prod --action update \
  --content-file /tmp/premierTeacher_new.json
```

**API 说明：**
- 读取：`GET /config/list?app=144&env=prod_ali&name=premierTeacher.conf`
- 更新：`POST /config/edit`，body `{id, appId, name, envCode, type, content}`
- 脚本自动先读取获取 id 等元数据，然后发送更新请求
- 成功返回 `{"status": "ok"}`，失败返回非零退出码

### Step 5: 验证更新

```bash
python3 SKILL_DIR/scripts/update_config.py --env prod --action read
```

对比返回的 JSON 与预期内容。输出更新摘要：

```
✓ premierTeacher.conf 更新成功

更新摘要：
- sa.OTHER: 25个教师ID（替换）
- sa.TRIAL: 18个教师ID（替换）
- 其他国家/类型: 未变更
```

## 脚本说明

| 脚本 | 用途 |
|------|------|
| `scripts/extract_ids.py` | 从飞书表格第一列提取教师 ID（需 pycookiecheat + playwright） |
| `scripts/update_config.py` | 配置中心读取/对比/更新/cookie 管理（需 requests + pycookiecheat） |

### extract_ids.py 命令

```bash
# 单个 URL（输出存到临时文件）
python3 scripts/extract_ids.py --url "https://xxx.feishu.cn/wiki/xxx?sheet=yyy" > /tmp/feishu_ids.json

# 多个 URL + 名称（输出存到临时文件）
python3 scripts/extract_ids.py --urls "url1" "url2" --names "Name1" "Name2" > /tmp/feishu_ids.json
```

### update_config.py 命令

| action | 说明 |
|--------|------|
| `read` | 读取 premierTeacher.conf 当前内容，输出 JSON |
| `diff` | 对比飞书提取结果与配置中心，展示变更预览，可生成合并配置文件 |
| `update` | 更新配置内容（`--content` 或 `--content-file`） |
| `save-cookie` | 手动从 cURL 命令提取 cookie 并缓存（`--curl`），作为备用方案 |

**diff action 参数：**

```bash
python3 scripts/update_config.py --env prod --action diff \
  --feishu-file /tmp/feishu_ids.json \
  --mapping "KSA Major=sa.OTHER" "trial=sa.TRIAL" \
  --output /tmp/premierTeacher_new.json

# 也支持 stdin 管道输入
python3 scripts/extract_ids.py --urls ... | python3 scripts/update_config.py \
  --env prod --action diff --mapping "KSA Major=sa.OTHER" "trial=sa.TRIAL"
```

| 参数 | 说明 |
|------|------|
| `--feishu-file` | 飞书提取结果 JSON 文件路径（不提供则从 stdin 读取） |
| `--mapping` | 名称到配置路径映射，格式: `"Name=country.TYPE"`（可多个） |
| `--output` | 可选，输出合并后的新配置 JSON 到指定文件 |

## 安全规则

- **更新前必须展示 diff 并等待用户确认**，绝不自动保存
- **只修改用户指定的国家+类型**，不影响其他国家/类型
- **如果脚本执行失败，立即停止并报告**，不做自动重试
- **默认更新 prod_ali 环境**，除非用户指定其他环境
- **不删除任何国家/类型的整个配置**，只替换其中的 ID 列表

## 注意事项

- 用户需在 Chrome 中保持飞书登录状态（extract_ids.py 需要）和配置中心登录状态（update_config.py 需要）
- 首次运行飞书脚本可能触发 macOS Keychain 授权弹窗，提示用户点击"允许"
- Cookie 缓存在 `~/.config-center/cookie-<env>.txt`，pre 和 prod 共用登录态（同域名）
- 配置中心 cookie 自动管理：缺失时自动从 Chrome 获取，过期时自动刷新，无需手动操作
- premierTeacher.conf 是 realtime 类型配置，保存后实时生效
