# 角色音色生成与孤儿音色回收 设计规格

> 面向实现者：先读 `AGENTS.md` 第五节「架构边界」。本规格的所有接口都必须满足：
> win_app 只连 win_py；win_py 不带上游密钥；new-api / 百炼 / 豆包 key 只在 server。

**目标：** 新建角色增加第 3 步「音色生成」，必填；支持无参考音频（文本描述生成）和有参考音频（复刻）两条路径，产出可试听的试音音频；同时回收未被任何角色绑定的云端音色。

**方案：** 云端提供同步的音色预览接口，内部完成「文本模型 → 音色创建 → 试音合成」；win_py 只做转发与本地草稿落盘；win_app 只调 win_py。

**技术栈：** React + FastAPI（win_py）+ FastAPI（server）+ 百炼 `qwen-audio-3.1-tts-flash`

---

## 1. 现状

- `CharacterDialog` 目前 2 步：资料 → 形象。
- 第 2 步参考图可上传、可预览，但没有删除按钮。
- 弹窗点击遮罩会关闭。
- 角色库卡片点击进入编辑（`Characters.tsx` 的 `openEdit`）。
- `Character` 已有 `voice_file` / `voice_id` 字段，但没有生成链路；绘本配音用 `voice_preset`。
- `win_py` 已有 `POST /characters/{id}/voice`（保存参考音频），没有生成、没有试音、没有绑定上报。

## 2. 范围

**做：**

- 第 3 步音色生成（设计 / 复刻两条路径）。
- 标准试音文本、试音音频、重抽。
- 第 2 步参考图删除。
- 弹窗禁止遮罩关闭。
- 前端隐藏角色编辑入口（后端编辑能力保留）。
- 云端音色预览接口、试音重抽接口、绑定同步接口。
- `bailian_voices` 增加绑定/软删除字段，每日清理任务。

**不做：**

- 角色资料或音色的编辑。
- 无参考音频角色的「重新建一个音色」（后续增强）。
- 多设备账号合并、跨账号迁移。
- 音色跨模型复用。

## 2.1 角色资料字段

`traits` 拆成 `personality` + `appearance`，并新增结构化维度：

| 字段 | 类型 | 必填 | 用途 |
|---|---|---|---|
| `name_cn` | string | 是 | 名字 |
| `species_type` | `human` / `humanoid_animal` / `animal` / `fantasy` / `other` | 是 | 生图、大纲 |
| `species_name` | string | 非 `human` 时是 | 如“猪”“兔子”“龙” |
| `gender` | `female` / `male` / `neutral` / `unspecified` | 是 | 生图、音色 |
| `age_group` | `child` / `teen` / `young_adult` / `middle_aged` / `elderly` / `unspecified` | 是 | 生图、音色 |
| `personality` | string | 是 | 叙事、表演、音色 |
| `appearance` | string | 是 | 体型、发型/毛色、服装、配饰、主色 |
| `voice_style` | string | 否 | 音调、语速、口音、情感 |

三条链路共用：

- 大纲：`normalize_characters` 保留全部字段，LLM 能看到角色设定。
- 生图：`character_digest` 拼「人形动物·猪，女性，儿童，穿红色连衣裙」作为跨页锚点。
- 音色：文本模型接收完整资料，不再靠名字猜性别和年龄。

## 3. 架构与数据流

```
win_app (renderer)
  └─ HTTP ──> win_py (127.0.0.1:8765)
                └─ HTTP ──> server (云端)
                              ├─ new-api（文本模型）
                              └─ 百炼（建音色 / 合成）
```

- win_app 不保存云端地址、不保存任何 key。
- win_py 只透传业务结果；不接收也不保存 new-api / 百炼 key。
- server 按用户查 new-api 令牌，调用并计费。

## 4. UI

### 4.1 第 2 步：角色形象

这里创建的是**儿童绘本角色**，不是通用角色卡。角色形象图是这本书的固定视觉锚点：它会用于后续每页插图的参考，并与第 3 步生成的音色一起承担绘本配音。因此形象要贴近绘本、可跨页复用，而不是写实人像或设定图。

步骤标题：`第 2 步 / 共 3 步 · 生成角色形象`。上传统一限制 png / jpg / webp、不超过 10MB。

**已有角色：上传即形象**

- 上传一张图后**直接作为角色形象图**，不调用生图接口，也不产生图片费用。
- 上传区提示：只有该角色一人、没有其他人物、背景简洁；这张图会同时作为后续生图参考。
- 上传成功后显示预览，可「更换」或「删除」；删除只清空本次引用，不关闭弹窗，`_drafts` 临时文件保留由 win_py 定期清理。
- 编辑态上传新图直接替换角色形象；删除后回退显示原头像。
- 在来源单选里切换来源时清空已生成的草稿，避免把另一来源的图带过来。

**原创角色：多视角参考表**

- 选择画风后生成一张**多视角角色参考表**，每个角色只保留这一张图；实现见 `win_py/app/services/character_sheet.py`。
- 提示词开头明确写 `Character reference sheet for a CHILDREN'S PICTURE-BOOK CHARACTER`，并显式否定：不是真人照片、不是时尚模特、不是游戏角色设定图、不是漫画封面。
- 末尾中文护栏同样强调「这是儿童绘本角色，不是真人照片、时尚模特或游戏角色设定图」。
- 版式：
  - 左约 1/3：脸部特写（竖版，脸尽量大、少留白）；
  - 右约 2/3：从上到下 正面全身、侧面全身（90°）、背面全身、服装/材质细节；
  - 分栏用细浅灰线，背景纯白（RGB 255,255,255），无环境与多余道具。
- 全表统一身份、年龄、发型、服装、比例与光线；不做动作姿势。
- **不生成任何标题、文字、标签、说明、水印、logo**；末尾追加中文护栏，弱化真人感，禁止照片级写实真人脸。
- 画风以 `ART STYLE / 画风: {style_prompt}` 拼在提示词开头，`style_prompt` 为空时不加画风头。
- 可「重新生成」；新图与当前图并排对比，必须明确选择一张才能继续，另一张丢弃。

**缺失校验**

| 来源 | 未出图时点「下一步」 |
|---|---|
| 已有角色 | 提示「请先上传角色形象图」 |
| 原创角色 | 提示「请先生成并选择角色形象」 |

### 4.2 弹窗禁止 mask-close

- 移除遮罩点击关闭。
- 「关闭」「取消」按钮保留；生成 / 上传 / 保存中仍然禁用。
- Esc 不关闭。

### 4.3 隐藏编辑入口

- `Characters.tsx` 去掉卡片点击进编辑、去掉 `editing` 状态、更新页面描述。
- `CharacterDialog` 的 `editing` 分支和 `PUT /characters/{id}` 保留，只是暂时没有入口。

### 4.4 第 3 步：音色生成

步骤标题：`第 3 步 / 共 3 步 · 生成角色音色`。

状态：

| 状态 | 界面 |
|---|---|
| idle | 可选上传参考音频；「生成音色」按钮 |
| generating | 进度提示：`正在分析角色特点…` / `正在生成音色…` / `正在合成试音…`；禁止关闭 |
| ready | 显示 `voice_prompt`（设计路径）、试音音频播放器、「重抽」、「上一步」、「保存」 |
| error | 错误横幅 + 重试 |

规则：

- 没有 `voice_key` 或没有试音音频时，**保存按钮禁用**。
- 「上一步」回到第 2 步，已生成的音色和试音保留；再次进入第 3 步不重新生成。
- 参考音频可选；上传后走复刻路径，不填走设计路径。
- 已生成音色后，再上传/更换参考音频 → 提示「重新生成音色」会创建新音色（额外 0.01）。
- 「重抽」只重新合成试音，不新建音色。
- 试音音频用 `<audio controls>` 播放。

标准试音文本（固定常量，前后端共用）：

```
你好，很高兴认识你。希望我的声音，能陪你读完这个温暖的故事。
```

30 字，满足百炼声音设计 `preview_text` 的 15–200 字限制。

### 4.5 画风字典

内置 9 个默认画风，只保留 `id` 与名称（提示词存在服务端）：

| id | 名称 |
|---|---|
| `3d` | 3D |
| `modern` | 现代 |
| `flat` | 平面 |
| `watercolor` | 水彩 |
| `storybook` | 手绘绘本 |
| `ink` | 国风 |
| `comic` | 卡通描边 |
| `clay` | 黏土 |
| `oil` | 油画 |

- 公共接口 `GET /api/v1/styles` 只返回启用项，按 `sort, id` 排序，字段为 `id / name / prompt`。
- win_py 生成原创角色时按 `id` 取 `prompt`，拼进多视角参考表提示词；取不到时依次回退 `description` → `name` → `id`。
- 后台 `GET/POST/DELETE /api/v1/admin/styles` 仍可增删改画风：`POST` 按 `id` 新增或更新，`DELETE` 为停用（软删除，保留历史引用）；`active` 控制是否下发，`sort` 控制顺序。
- 默认画风由 `seed_defaults()` 幂等写入，老库启动时自动补齐。
- 画风只改变绘本角色的绘制风格（3D、水彩、黏土等），不改变「这是儿童绘本角色」的定位：无论选哪种画风，多视角参考表的提示词与中文护栏都保留这一前提。

## 5. 生成流程

### 5.1 无参考音频（声音设计）

```
win_py POST /characters/voice/preview
  → server POST /api/v1/voices/preview
      1. 文本模型：完整角色资料（名字/类型/物种/性别/年龄/外形/性格/音色补充）→ voice_prompt（≤500 字）
      2. 百炼 create_voice：
           model=voice-enrollment
           action=create_voice
           target_model=qwen-audio-3.1-tts-flash
           voice_prompt=<上一步>
           preview_text=<标准试音文本>
      3. 返回 voice_id + preview_audio（Base64 WAV）
  → 返回 voice_key + voice_prompt + preview_audio_b64
```

文本模型的 system prompt 固定为：

```
你是儿童绘本的角色音色设计师。根据角色名字与性格特点，输出一段中文音色描述，
覆盖性别、年龄、音调、语速、情感、特点、用途，不超过 120 字；
只输出描述本身，不要解释，不要模仿具体人物。
```

模型失败或返回空时，用固定兜底：

```
温柔自然的儿童绘本角色声音，吐字清晰，语速适中，语气亲切。
```

一次调用同时完成建音色和试音。

### 5.2 有参考音频（声音复刻）

```
win_py POST /characters/voice/preview（带参考音频）
  → server POST /api/v1/voices/preview
      1. 百炼 create_voice：
           model=voice-enrollment
           action=create_voice
           target_model=qwen-audio-3.1-tts-flash
           audio=data:audio/...;base64,...
      2. 用 voice_id 合成标准试音文本（随机 seed）
      3. 返回 voice_key + preview_audio_b64
```

复刻接口不返回试音，必须再合成一次。

### 5.3 重抽

```
win_py POST /characters/voice/reroll { voice_key }
  → server POST /api/v1/voices/{voice_key}/preview
      1. 校验归属、status=ok
      2. 用随机 seed 重新合成标准试音文本
      3. 更新 last_used_at
  → 返回新的 preview_audio_b64 + seed
```

只收合成费，不重建音色。

### 5.4 保存角色

- 前端把 `voice_key`、`voice_prompt`、`voice_seed`、试音草稿路径一起提交。
- win_py 校验：`voice_key` 必须是 `bv_`，试音文件必须存在。
- 复制试音到 `characters/<id>/voice/preview.wav`。
- 写 `character.json`：
  - `voice_id = "bv_12"`
  - `voice_prompt = "..."`
  - `voice_preview = "voice/preview.wav"`
  - `voice_seed = 12345`
  - 参考音频走复刻时 `voice_file` 保存到 `voice/reference.wav`
- 保存成功后触发一次 `POST /voices/sync`。

草稿阶段 win_py 落盘位置：

```
characters/_drafts/voice/<draft_id>.wav
characters/_drafts/voice/<draft_id>.json   # voice_key / voice_prompt / seed / preview_text
```

`draft_id` 由 win_py 生成；保存或取消后由现有草稿清理逻辑回收。

### 5.5 取消

- 已创建的音色保留，计入孤儿回收；0.01 不退。

### 5.6 绘本生图使用角色形象图

整本绘本每页生图时，win_py 按页面 `character_id` 读取该角色的唯一形象图：

```
页面 character_id → characters/<id>/character.json
                    ├─ avatar（优先）
                    └─ ref_images[0]（avatar 为空或不可读时回退）
       → Base64 → 该页 ref_image_b64 → server
```

- 只读一张：先 `avatar`，失败再回退 `ref_images[0]`；同一次任务里同一角色只读一次（任务内缓存）。
- 读取时校验：路径必须落在该角色目录内（防越界）、文件存在、非空、不超过 10MB。
- 不满足任一条件（角色不存在、图缺失、越界、空文件、超限、读盘失败）就**跳过参考图**，不带 `ref_image_b64`，不阻断本页生图。
- server 收到 `ref_image_b64` 时走 `images/edits`（带参考图）；没有该字段时走 `images/generations`（文生图）。
- server 侧会再校验一次 Base64 与 10MB 上限；win_py 已提前跳过非法图，正常流程不会触发本次校验失败。

## 6. 接口

### 6.1 win_py（只给 win_app）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/characters/voice/preview` | 透传云端音色预览；body 含 `character` 对象与 `ref_audio_b64?` |
| POST | `/characters/voice/reroll` | 透传重抽；body `{voice_key}` |
| POST | `/characters` | 扩展 `voice_id/voice_prompt/voice_preview/voice_seed` |
| （内部） | — | 启动、创建/删除角色后调用云端 `POST /voices/sync` |

`win_py` 不新增任何暴露给 win_app 的云端地址或密钥字段。

### 6.2 server

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/voices/preview` | 设计/复刻 + 试音，同步返回 |
| POST | `/api/v1/voices/{voice_key}/preview` | 同音色重抽 |
| POST | `/api/v1/voices/sync` | 替换该用户的绑定集合 |

#### POST /api/v1/voices/preview

```json
{
  "character": {
    "name_cn": "佩奇",
    "species_type": "humanoid_animal",
    "species_name": "猪",
    "gender": "female",
    "age_group": "child",
    "personality": "爱笑、喜欢跳泥坑",
    "appearance": "穿红色连衣裙，粉色主色",
    "voice_style": null
  },
  "ref_audio_b64": "data:audio/wav;base64,... 或 null"
}
```

成功：

```json
{
  "voice_key": "bv_12",
  "voice_prompt": "活泼的儿童音……",
  "preview_text": "你好，很高兴认识你。……",
  "preview_audio_b64": "UklGR...",
  "seed": 41723,
  "charged_points": 3,
  "balance": 897
}
```

失败：400/402/502，中文 detail。

#### POST /api/v1/voices/{voice_key}/preview

```json
{ "seed": null }
```

`seed` 为空时随机；返回同上，但 `voice_prompt` 为 null（不重建）。

#### POST /api/v1/voices/sync

```json
{ "voice_keys": ["bv_1", "bv_7"] }
```

```json
{ "bound": 2, "unbound": 5 }
```

- 只接受属于当前用户的 `bv_` 键；未知键忽略并计数。
- 先置该用户全部 `bound=0`，再置列表内 `bound=1, bound_at=now`。

## 7. 数据模型

### 7.1 `characters/<id>/character.json`

角色资料（新增/替换）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `species_type` | string | `human` / `humanoid_animal` / `animal` / `fantasy` / `other` |
| `species_name` | string | 非人类时必填 |
| `gender` | string | `female` / `male` / `neutral` / `unspecified` |
| `age_group` | string | `child` / `teen` / `young_adult` / `middle_aged` / `elderly` / `unspecified` |
| `personality` | string | 性格 / 特点（原 `traits`） |
| `appearance` | string | 体型、发型/毛色、服装、配饰、主色 |
| `voice_style` | string \| null | 音色补充 |

音色相关：

| 字段 | 类型 | 说明 |
|---|---|---|
| `voice_id` | string | 应用层音色键 `bv_<id>`；旧数据为空 |
| `voice_prompt` | string \| null | 设计路径的音色描述 |
| `voice_preview` | string \| null | `voice/preview.wav` |
| `voice_seed` | int \| null | 最近一次试音的 seed |
| `voice_file` | string | 复刻路径的参考音频（已有字段） |

`traits` 不再写入；旧文件读取时映射到 `personality`。
`voice_preset` 保留，兼容旧角色。

### 7.2 `bailian_voices` 新增

| 字段 | 类型 | 说明 |
|---|---|---|
| `voice_prompt` | Text \| null | 设计路径的描述 |
| `bound` | Boolean 默认 0 | 是否被角色引用 |
| `bound_at` | DateTime \| null | 最近一次绑定时间 |
| `deleted_at` | DateTime \| null | 软删除时间 |

`status` 增加取值 `deleted`。

### 7.3 配置

| 变量 | 默认 | 说明 |
|---|---|---|
| `VOICE_CLEANUP_INTERVAL_SECONDS` | 86400 | 清理任务间隔 |
| `VOICE_CLEANUP_DRY_RUN` | `true` | 首次上线先只记录不删；观察 3 天后再关 |

## 8. 计费

| 项 | 价格来源 | 说明 |
|---|---|---|
| 建音色 | 系统设置 `voice_create_cost_yuan`（0.01） | 只在真正新建时收 |
| 试音合成 | `audio` 价格（元/秒） | 按返回 WAV 的实际秒数 |
| 文本模型 | `text` 价格（元/M token） | 仅设计路径；量很小 |

流程：

1. 预扣：建音色 + 按字数估算的试音秒数 + 文本 token。
2. 成功：按实际秒数 / token 结算，多退少补。
3. 失败：全额退款（建音色未成功时）。
4. 取消弹窗：已成功创建的 0.01 不退。

所有账本行沿用现有 `ai_usage_ledger`，`unit` 分别为 `voice` / `second` / `mtoken`。

## 9. 错误与重试

| 场景 | 行为 |
|---|---|
| 文本模型失败 | 用模板拼 `voice_prompt`（「{年龄/性别}声，{特点}，语速适中」）兜底，不阻断 |
| 文本模型返回超长 | 截断到 500 字 |
| 建音色失败 | 退款 + 中文错误；保留失败行供排查 |
| 试音合成失败 | 音色保留，提示「音色已生成，试音失败，可重抽」 |
| 重抽失败 | 保留旧试音，提示重试 |
| 同步失败 | win_py 只记日志，下次启动/角色变更再试 |
| 清理删除失败 | 记日志，下次重试；行保持未删除 |

## 10. 孤儿音色回收

每日任务：

```
选出 status != 'deleted'
  AND bound = 0
  AND voice_id IS NOT NULL
  AND created_at <= now - 1 天
  AND (last_used_at IS NULL OR last_used_at <= now - 3 天)
```

对每条：

1. `VOICE_CLEANUP_DRY_RUN=true` → 只写日志，不改状态。
2. 否则调用百炼 `delete_voice`。
3. 成功或上游 404 → `status='deleted'`、`deleted_at=now`，行保留。
4. 其它失败 → 日志 + 下次重试。

只处理 `bailian_voices` 表里的行，不碰账号下手动创建的音色。

## 11. 测试

**server（162 通过）**

- 设计路径：文本模型 → `voice_prompt` → 建音色 payload 正确。
- 复刻路径：`audio` payload 正确，试音合成被调用。
- 试音音频 Base64 解码、时长、seed。
- 计费：建音色 + 试音 + 文本三条 usage。
- 重抽：不新建音色、seed 变化、只收合成费。
- 同步：先清零后置位，未知键忽略。
- 清理：命中/不命中边界（1 天、3 天、bound），软删除，dry-run。
- 架构边界：响应里不出现任何 key。
- 画风字典：公共 `/api/v1/styles` 返回 9 个默认画风，字段含 `id/name/prompt`，且只返回启用项。
- 每页参考图：`ref_image_b64` 的 `data:` 前缀与 10MB 边界；带图走 `images/edits`，无图走 `images/generations`。

**win_py（87 通过）**

- 预览转发原样透传，不落任何 key。
- 试音草稿落盘、保存时复制。
- 角色字段写入与 `_voice_for` 优先级（`voice_id` > `voice_preset` > id）。
- 启动/创建/删除后触发同步；同步失败不影响主流程。
- 多视角参考表 prompt：分栏版式、无文字/水印、末尾护栏，画风 `prompt` 拼在最前。
- 整本生图：按页 `character_id` 取形象图，优先 `avatar`、回退 `ref_images[0]`；越界/缺失/空/超 10MB 跳过且不中断。

**win_app（53 通过）**

- 3 步切换；第 3 步未完成不能保存。
- 已有角色上传即形象（不触发生图），编辑态上传新图直接替换；上传/更换/删除交互。
- 原创角色生成多视角参考表，重新生成后可对比选择。
- 缺图提示按来源区分。
- 遮罩点击不关闭。
- 编辑入口消失。
- 重抽复用同一 `voice_key`。

## 12. 验收

1. 无参考音频：填名字/特点 → 生成 → 显示描述 + 试音 → 保存成功，角色卡有 `bv_` 与试音。
2. 有参考音频：上传 → 生成 → 试音 → 保存，`voice_file` 与 `bv_` 都在。
3. 重抽：音色不变，音频变化（seed 不同）。
4. 第 3 步未生成时保存按钮不可用。
5. 参考图可删除，删除后可重新上传。
6. 点遮罩不关闭弹窗。
7. 角色库无编辑入口。
8. 保存后 `bailian_voices.bound=1`；删除角色并同步后变 0。
9. 满足条件的孤儿音色被删除且行保留为 `deleted`。
10. 已有角色上传图片后直接成为角色形象，不触发生图。
11. 原创角色生成多视角角色参考表，图内无任何文字、标签、水印。
12. 整本生图请求按页带角色参考图（`ref_image_b64`），缺图时正常降级为文生图。
13. 全量测试 `run_all_tests.py` 退出码 0。

## 13. 开放问题

- 百炼「声音设计」HTTP 返回的确切字段名（`output.voice` vs `output.voice_id`、`preview_audio` 的结构）需用真实 Key 实测一次确认。
- `delete_voice` 的 action 名和返回体需实测确认。
