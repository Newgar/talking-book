# 绘本 v3 大纲、单页重写与多角色生图 设计规格

> 面向实现者：先读 `AGENTS.md` 第五节「架构边界」。本规格的所有接口都必须满足：
> win_app 只连 win_py；win_py 只转发业务结果、不接触上游密钥；new-api / 百炼 / 豆包 key 只在 server；
> 计费只在 server 完成。

**目标：** 把 `book.json` 升级到 v3，页面从「单个动物 + 中英台词」改为「核心单词 + 1–3 个角色 +
中文台词 + 画面描述 + 最终生图提示词」，并让创建绘本时的插画风格贯穿大纲、换页、重新生成提示词和多角色生图。

**方案：** 文本模型只负责产出画面主体和页面文案；画风、角色一致性、固定约束由 server 程序注入。
v2 数据在 win_py 读取/保存时自动迁移到 v3，win_app 不需要处理旧结构。

---

## 1. 目标与范围

**做：**

- `schema_version = 3`：新增 `meta.art_style`，页面新增 `character_ids`、`word_cn` / `word_en`、
  `visual_description`、`image_prompt`、`transcript_cn`。
- 新建绘本时选择插画风格，风格随书冻结在 `meta.art_style`。
- 大纲由 LLM 一次输出全部页面的单词、角色、画面描述、生图主体和中文台词。
- 程序把画风、全部角色外形锚点、固定约束拼成最终 `image_prompt`。
- 换页（`mode=content`）与只重写提示词（`mode=prompt`）两个单页接口。
- 多角色参考图：GPT 类合成带序号的一张图；豆包 / Seedream 传多图；不支持时回退合成图。
- 配音台词固定为「中文单词，英文单词，中文台词」，音色取本页第一个角色。
- v2 → v3 自动迁移，旧字段在 v3 中拒绝。

**不做：**

- 不改版式模板与拼版逻辑。
- 不做英文台词，不支持旧 `transcript_en`。
- 不做跨书共享画风快照；每本书各自冻结 `meta.art_style`。
- 不在 win_app 或 win_py 保存任何上游 key。

## 2. v3 数据模型

`book.json` 顶层：`schema_version`、`meta`、`style`、`characters`、`pages`。

```json
{
  "schema_version": 3,
  "meta": {
    "id": "0f5c3f8e-1f2a-4c3d-9e4f-5a6b7c8d9e0f",
    "title_cn": "佩奇逛动物园",
    "title_en": "Peppa Visits the Zoo",
    "theme": "佩奇逛动物园",
    "page_count": 3,
    "template_id": "peppa-zoo",
    "template_version": 1,
    "style_id": "default",
    "art_style": {
      "id": "watercolor",
      "name": "水彩",
      "prompt": "soft watercolor picture book illustration, clean lines"
    },
    "created_at": "2026-11-07T10:00:00Z"
  },
  "style": { "border": {}, "page": {}, "cover": {} },
  "characters": [{ "id": "peppa", "name_cn": "佩奇", "name_en": "Peppa" }],
  "pages": [
    {
      "number": 1,
      "character_ids": ["peppa", "george"],
      "word_cn": "大象",
      "word_en": "Elephant",
      "visual_description": "佩奇和乔治在草地上向大象挥手",
      "image_prompt": "ART STYLE / 画风:\n...",
      "transcript_cn": "哇，好大的大象！乔治你快看呀！",
      "image": "",
      "audio": "",
      "status": { "script": "done", "image": "pending", "audio": "pending" }
    }
  ]
}
```

页面字段约束：

| 字段 | 约束 |
|---|---|
| `number` | 1–30，从 1 连续递增 |
| `character_ids` | 1–3 个、不重复，且必须存在于 `characters` |
| `word_cn` / `word_en` | 均必填，1–100 字符 |
| `visual_description` | 0–2000 字符，可为空 |
| `image_prompt` | 0–4000 字符，最终由程序拼接 |
| `transcript_cn` | 0–1000 字符，可为空 |
| `image` / `audio` | 项目内相对路径，或 `""` / `null` 表示未生成 |
| `status` | `script` / `image` / `audio`，取值 `pending` / `running` / `done` / `failed` |

`character_ids[0]` 是本页的说话角色，`transcript_cn` 只写它说出口的话；多角色页面中其它角色只出现在画面里。
配音时音色也取 `character_ids[0]`，因此顺序决定谁来说这句台词。

`meta.art_style` 固定包含 `id`（slug）、`name`（1–100）、`prompt`（1–1000）。

`meta.theme` 是创建绘本时输入的故事主题（可选，0–200 字符）：大纲生成成功后写入本次请求的
`theme`，换页时优先作为整本绘本的主题；缺失或为空白时回退 `meta.title_cn` / `meta.title_en`。
以下 v2 字段已删除：`character_id`、`animal_cn`、`animal_en`、`transcript_en`。
schema 设置了 `additionalProperties: false`，出现旧字段会被直接拒绝。

## 3. 大纲生成

### 3.1 流程

```
win_app 新建向导（标题/页数/模板/角色/插画风格）
  → win_py 创建 book.json（meta.art_style 快照）
  → win_py 转发云端 POST /api/v1/books/outline
  → server 调文本模型 → 规范化 pages[]
  → server 为每页拼接最终 image_prompt
  → win_py 保存并校验 v3 book.json，成功后把本次请求的 theme 写入 meta.theme
```

`characters` 会带上角色资料（`name_cn`、`name_en`、`species_type`、`species_name`、`gender`、
`age_group`、`personality`、`appearance`、`voice_style`），让 LLM 能写对角色动作和画面。

### 3.2 System 提示词

```text
你是儿童英语点读书的分页策划助手。根据用户给出的主题、页数、角色列表和插画风格，输出严格合法的 JSON，不要输出 markdown 代码块、注释或额外文字。

输出格式为 {"pages": [...]}。pages 中每一项必须按下面的字段填写（示例中的值是对该字段的要求，输出时替换成实际内容）：
{
  "number": "页码，从 1 开始",
  "character_ids": "从给定角色列表中选 1 到 3 个角色 id 组成的数组；绝大多数页面只选 1 个，数组第一个必须是本页说台词的角色",
  "word_cn": "本页核心单词的中文（动物、交通工具、食物、日常用品等）",
  "word_en": "本页核心单词的英文",
  "visual_description": "中文画面描述，写清角色在做什么、和核心物体怎样互动",
  "image_prompt": "英文画面提示词主体，只描述场景、角色动作与互动、核心物体和构图",
  "transcript_cn": "本页说话角色说出口的中文台词，只写说话内容本身"
}

规则：
1. 每页核心单词不得重复；word_cn / word_en 不能是角色名字。
2. 整本书大多数页面（至少三分之二）只选 1 个角色；只有核心物体需要互动或情节需要时，才选 2 到 3 个角色。
3. 多角色页面只是画面里有多个角色，台词仍然只由 1 个角色说。character_ids[0] 就是说话角色，其余角色只出现在画面里。
4. transcript_cn 只写说话角色说出口的话：不要写“XX说”“XX喊”“XX拉着YY……”这类叙述、动作或场景，不要加引号、冒号、角色名前缀；可以保留问号和感叹号。
5. transcript_cn 必须包含本页核心单词，用孩子会说的口语，带情绪、疑问、请求或小情节，不要平铺直叙地介绍画面或物品；长度 15 到 40 个汉字，不要英文。
6. transcript_cn 必须符合说话角色的身份、性格、年龄和物种，例如孩子用孩子的口吻，动物不会说人类的复杂句子。
7. image_prompt 不要写画风、纯白背景、无文字、无其他角色等固定约束，程序会自动注入。

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：故事主题，决定整本书的背景和场景；
- page_count：需要生成的页数，输出 pages 的长度必须等于它；
- characters：可用角色数组，每项包含 id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style；character_ids 只能从这里的 id 中选，台词和动作要符合对应角色的资料；
- style：插画风格，包含 id、name、prompt；只用来把握画面基调，不要写进 image_prompt。
```

### 3.3 User 消息

```json
{
  "task": "outline",
  "theme": "佩奇逛动物园",
  "page_count": 12,
  "characters": [
    {
      "id": "peppa",
      "name_cn": "佩奇",
      "name_en": "Peppa",
      "species_type": "humanoid_animal",
      "species_name": "猪",
      "gender": "female",
      "age_group": "child",
      "personality": "爱笑、喜欢跳泥坑",
      "appearance": "穿红色连衣裙",
      "voice_style": null
    }
  ],
  "style": {
    "id": "watercolor",
    "name": "水彩",
    "prompt": "soft watercolor picture book illustration, clean lines"
  }
}
```

### 3.4 模型输出与程序规范化

模型只输出：

```json
{
  "pages": [
    {
      "number": 1,
      "character_ids": ["peppa", "george"],
      "word_cn": "大象",
      "word_en": "Elephant",
      "visual_description": "佩奇和乔治在草地上向大象挥手",
      "image_prompt": "Peppa and George wave at a friendly elephant on a sunny meadow",
      "transcript_cn": "哇，好大的大象！乔治你快看呀！"
    }
  ]
}
```

server 规范化规则：

1. 页数不足时按页数补齐；每页 `number = index + 1`。
2. `word_cn` / `word_en` 缺失时用内置动物词表兜底；同一本书内核心单词重复时追加页码去重。
3. `character_ids` 只保留角色列表中存在的 id，去重后最多 3 个；一个都没有时回退第一个角色。
4. `image_prompt` 为空时退回 `visual_description`；两者都为空时用通用主体兜底。
5. `visual_description`、`transcript_cn` 按长度截断。
6. 每页用程序拼接最终 `image_prompt`（见第 6 节），并初始化 `image=""`、`audio=""`、
   `status={script:"done", image:"pending", audio:"pending"}`。

## 4. 换页（`mode=content`）

### 4.1 触发与计费

win_app 单页「换一个」弹窗支持两种方式：

- `specified`：用户填写想换成的中文内容，例如「消防车」。
- `random`：不填写内容，由 LLM 换一个同主题、不同于当前页的核心单词。

`specified` 未填写内容时 win_py 直接返回中文校验错误，不提交云端。
接口为 `POST /api/v1/books/page`，body `mode=content`。server 通过 `TaskType.PROMPT` 预扣积分，
成功后按实际文本用量结算，失败退款。该操作会重写整页内容，旧插图和旧音频在 win_py 保存时失效。

### 4.2 System 提示词

```text
你是儿童英语绘本的分页策划。根据主题、页码、角色列表、插画风格和当前页内容，重写这一页。
只输出严格合法的 JSON，不要 markdown 代码块、注释或额外文字。
输出字段：number, character_ids, word_cn, word_en, visual_description, image_prompt, transcript_cn。
规则：
- word_cn / word_en 是本页核心单词（物体、动物、交通工具等），不能是角色名。
- replacement.mode=specified 时 word_cn 必须使用用户指定内容，并给出对应英文。
- replacement.mode=random 时换一个同主题但不同于 current.word_cn 的核心单词。
- character_ids 从角色列表选 1 到 3 个；绝大多数页面只选 1 个，只有核心物体需要互动或情节需要时才选 2 到 3 个。
- 多角色页面只是画面里有多个角色，台词仍然只由 1 个角色说；character_ids[0] 是本页说话角色。
- transcript_cn 只写说话角色说出口的话，不要叙述、动作或场景描写，不要加引号、冒号、角色名前缀；
  必须包含核心单词，用孩子会说的口语，带情绪、疑问或请求，不要平铺直叙地介绍画面或物品；
  长度 15 到 40 个汉字，不要英文，并符合说话角色的身份、性格、年龄和物种。
- visual_description 是中文画面描述。
- image_prompt 是英文生图主体提示词，只写场景、角色动作/互动、核心物体、构图；
  不要写画风、白底、无文字等固定约束，程序会注入。

用户消息（role=user）是一个 JSON 对象，字段如下：
- theme：整本绘本的主题，优先取 `meta.theme`，缺失时回退 `meta.title_cn` / `meta.title_en`；
- page_number：要重写的页码；page_count：整本页数；
- characters：可用角色数组，字段含义同大纲（id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style）；
- style：插画风格 {id, name, prompt}，只用来把握画面基调，不要写进 image_prompt；
- current：当前页的旧内容 {number, character_ids, word_cn, word_en, visual_description, image_prompt, transcript_cn}；
- replacement：换页要求 {mode, word_cn}；mode=specified 时必须使用 word_cn，mode=random 时不要沿用 current.word_cn。
```

### 4.3 User 消息

```json
{
  "theme": "佩奇逛动物园",
  "page_number": 4,
  "page_count": 12,
  "characters": [
    { "id": "peppa", "name_cn": "佩奇", "name_en": "Peppa", "appearance": "穿红色连衣裙" }
  ],
  "style": {
    "id": "watercolor",
    "name": "水彩",
    "prompt": "soft watercolor picture book illustration, clean lines"
  },
  "current": {
    "number": 4,
    "character_ids": ["peppa"],
    "word_cn": "大象",
    "word_en": "Elephant",
    "visual_description": "佩奇在草地上向大象挥手",
    "image_prompt": "Peppa waves at an elephant on a meadow",
    "transcript_cn": "大象你好！你可以用鼻子碰碰我的帽子吗？"
  },
  "replacement": { "mode": "specified", "word_cn": "消防车" }
}
```

`random` 时 `replacement` 为 `{"mode": "random", "word_cn": null}`。

### 4.4 返回值收敛

- `specified`：`word_cn` 强制使用用户输入；`word_en` 优先用 LLM 结果，缺失时退回请求里的
  `word_en`，再退回中文本身。
- `random`：LLM 返回的单词为空或与 `current.word_cn` 相同时，用内置词表换一个不同单词。
- `character_ids` 只保留合法角色，最多 3 个，兜底第一个角色。
- `visual_description` 缺失时用当前页，再缺用通用描述。
- `transcript_cn` 缺失时用包含核心单词的一句纯口语台词，不写叙述或动作描写。
- `image_prompt` 主体为空时退回 `visual_description`，然后由程序拼接最终提示词。
- 返回整页字段：`number`、`character_ids`、`word_cn`、`word_en`、`visual_description`、
  `image_prompt`、`transcript_cn`，另带 `charged_points` / `balance`。

## 5. 只重写提示词（`mode=prompt`）

编辑器里修改「画面描述」后，只有点击「重新生成提示词」才调用 LLM；仅保存画面描述不会发起云端请求。
接口仍为 `POST /api/v1/books/page`，body `mode=prompt`，按文本生成计费。该模式只更新
`image_prompt`，不改单词、角色、台词、画面描述，也不自动生图。

### 5.1 System 提示词

```text
你是儿童绘本生图提示词助手。根据画面描述、角色资料和插画风格，输出英文生图主体提示词。
只输出 JSON：{"image_prompt":"..."}
只写场景、角色动作/互动、核心物体、构图；不要写画风、白底、无文字等固定约束，程序会注入。
用户消息（role=user）是一个 JSON 对象，字段如下：
- page：当前页内容 {word_cn, word_en, visual_description, transcript_cn, character_ids}；
- characters：可用角色数组，每项包含 id、name_cn、name_en、species_type、species_name、gender、age_group、personality、appearance、voice_style；
- style：插画风格 {id, name, prompt}，只用来把握画面基调，不要写进 image_prompt。
以 page.visual_description 为主要依据写画面主体；page.character_ids 决定画面里出现哪些角色。
```

### 5.2 User 消息

```json
{
  "page": {
    "word_cn": "消防车",
    "word_en": "Fire engine",
    "visual_description": "佩奇戴上红色头盔，爬上消防车，乔治在下面拍手",
    "transcript_cn": "乔治你看，我爬上消防车啦！",
    "character_ids": ["peppa", "george"]
  },
  "characters": [
    { "id": "peppa", "name_cn": "佩奇", "name_en": "Peppa", "appearance": "穿红色连衣裙" },
    { "id": "george", "name_cn": "乔治", "name_en": "George", "appearance": "穿蓝色上衣" }
  ],
  "style": {
    "id": "watercolor",
    "name": "水彩",
    "prompt": "soft watercolor picture book illustration, clean lines"
  }
}
```

### 5.3 返回值收敛

- 只接受 `{"image_prompt":"..."}`。
- `image_prompt` 为空时依次退回 `visual_description`、当前页 `image_prompt`；仍为空则返回中文错误。
- 拿到主体句后同样经过第 6 节的程序拼接，返回完整最终提示词。
- win_py 只把 `image_prompt` 写回页面；其它字段保持不变。

## 6. 最终 `image_prompt` 结构

最终提示词固定由四段组成，段与段之间空一行：

```text
ART STYLE / 画风:
{meta.art_style.prompt，缺失时用 name，再缺失用 id}

PAGE SCENE:
{LLM 输出的英文画面主体}

CHARACTER CONSISTENCY:
角色{name_cn}（{character_digest}）的外形、发型和服装必须保持前后一致；
角色{name_cn}（{character_digest}）的外形、发型和服装必须保持前后一致；

FIXED CONSTRAINTS:
纯白色背景；画面中不要出现任何文字、字母、数字或水印；
主体完整入镜、居中构图；儿童绘本插画风格，线条干净、色彩明亮；
只出现以上角色和本页核心物体，不要出现其他角色或多余道具。
```

规则：

1. `ART STYLE / 画风` 段只使用本书 `meta.art_style`，不会读取模板或角色画风。
2. `PAGE SCENE` 段是 LLM 唯一负责的内容，只写场景、动作、互动、核心物体和构图。
3. `CHARACTER CONSISTENCY` 段为本页 `character_ids` 中每个角色生成一行；`character_digest` 由
   「角色类型·物种、性别、年龄、外形」拼成，例如「人形动物·猪，女性，儿童，穿红色连衣裙」。
4. `FIXED CONSTRAINTS` 段是固定常量，所有页面完全一致。
5. 没有角色时省略 `CHARACTER CONSISTENCY` 段；没有画风时省略 `ART STYLE / 画风` 段；
   `FIXED CONSTRAINTS` 始终存在。
6. 拼接是幂等的：如果传入的文本已经包含这四个标题中的任意一个，只提取 `PAGE SCENE` 主体后重新拼接，
   不会重复堆叠画风、角色或约束。

## 7. 多角色参考图

### 7.1 win_py 准备

- 按页面 `character_ids` 顺序读取角色形象，最多 3 个；角色不存在或没有图时跳过。
- 取图顺序：`characters/<id>/character.json` 的 `avatar` → `ref_images[0]`。
- 读取时校验路径在角色目录内、文件存在、非空、不超过 10MB；任一项失败只跳过该角色，不阻断本页生图。
- 同一次生图任务内按角色 id 缓存，避免重复读盘。
- 随任务发送 `character_refs: [{id, name, image_b64}]`；旧字段 `ref_image_b64` 仍兼容。

### 7.2 server 选择策略

| 条件 | 策略 |
|---|---|
| 有 `character_refs`，模型名包含 `doubao` / `seedream`，且 provider 有 `edit_many` | 直接传多张参考图，提示词前加 `Image N = 角色名` 映射 |
| 有 `character_refs`，其它模型（GPT 类等） | 把 1–3 张图合成一张带序号的白底参考图，再走 `images/edits` |
| 多图渠道调用失败，或没有 `edit_many` | 记录日志，回退到合成参考图 |
| 没有 `character_refs`，但有旧 `ref_image_b64` | 保持旧行为，单图透传，不改提示词 |
| 没有任何参考图 | 走文生图（`images/generations`） |

合成图规则：

- 1 张输出 512×512；2 张输出 1024×512（1×2）；3 张输出 1024×1024（2×2）。
- 每格 512×512，白底，图片等比缩放居中，左上角画黑底白字序号 `1` / `2` / `3`，不遮挡人物主体。
- 合成失败（图片无法识别、超过 3 张）返回中文错误，该页任务失败，不影响其它页。

参考图身份映射提示词：

- 合成图：`REFERENCE IDENTITY MAP:`，说明每个格子左上角序号对应的角色，并要求只用该格子的脸/身份。
- 多图：`REFERENCE IMAGE MAP:`，逐行写 `Image N = 角色名`，同样要求不交换身份。
- 映射块放在最终提示词最前面，后面接第 6 节拼好的完整提示词。

## 8. 编辑器交互

- **新建向导**：选择插画风格，提交 `art_style {id,name,prompt}`；创建成功后 `meta.art_style` 固定，
  后续改画风字典不影响旧书。
- **单页角色**：复选框多选，至少 1 个、最多 3 个；达到上限后未选角色禁用；保存时只提交合法角色。
- **单词**：中文单词、英文单词均必填；空值由 win_py 拒绝。
- **台词**：只保留中文台词 `transcript_cn`，没有英文台词输入框。
- **画面描述**：普通文本域；保存不会调用 LLM，也不会自动改 `image_prompt`。
- **生图提示词**：只读展示；没有提示词时提示可点「重新生成提示词」。
- **重新生成提示词**：先保存当前页草稿，再调用 `/pages/{number}/prompt`；成功后只刷新 `image_prompt`，
  不自动生图。
- **换一个弹窗**：标题为「换一个 · 第 N 页」；可选「指定内容」或「随机内容」；指定内容为空时不能确认；
  弹窗明确警告会覆盖现有单词、台词、画面描述和提示词，旧插图/音频会失效。生成过程中禁用取消和确认。
- **内容变更失效**：`character_ids`、`word_cn`、`word_en`、`visual_description`、`transcript_cn`
  任一实际变化后，win_py 清空 `image` / `audio` 并把对应状态重置为 `pending`。
- **导出**：仍显示中文单词 + 英文单词；不使用已删除的 `animal_*` 或 `transcript_en`。

## 9. 迁移与兼容

- `win_py` 的 `store.get_project()` 和 `store.save_book()` 都会调用 `migrate_v2_to_v3()`。
  迁移在内存中完成，保存前统一做 v3 schema 校验；已是 v3 的数据原样返回。
- `pages[i].character_id` → `character_ids: [character_id]`；已有 `character_ids` 时只取前 3 个。
  两者都缺失时回退本书第一个角色。
- `pages[i].animal_cn` / `animal_en` → `word_cn` / `word_en`；仍为空时回退第一个角色的中英文名，
  再回退 `待填写` / `TBD`。
- `transcript_en`、`character_id`、`animal_cn`、`animal_en` 迁移后删除，不写回 v3。
- `meta.art_style` 缺失或字段不全时合并默认画风，保证 `id` / `name` / `prompt` 均满足 schema。
- `meta.theme` 对所有版本的书都做补齐：已有非空字符串保持不变；缺失、非字符串或空白时用
  `meta.title_cn` 回填，其次 `meta.title_en`，截断 200 字符。大纲生成成功后由 win_py 写入本次请求的 theme。
- v1 `content.json` 仍由 `POST /projects/{id}/import` 调用 `migrate_v1()` 产出 v2，再经
  `save_book()` 自动升级到 v3。
- v3 schema 的 `schema_version` 是常量 `3`，v2 文件不迁移直接校验会失败；win_py 不做降级写回。

## 10. 测试与验收

### 10.1 自动化测试

```bash
cd E:\Media\点读书\program
.\.venv\Scripts\python.exe -m pytest shared/tests -q
.\.venv\Scripts\python.exe -m pytest server/tests -q
```

覆盖点：

- shared：v3 合法 book 通过；缺 `schema_version`、`schema_version != 3`、缺 `art_style`、
  `character_ids` 为空或超过 3 个、`word_cn` / `word_en` 为空、旧字段 `animal_cn` 均被拒绝。
- server 大纲：输出字段完整；最终提示词含且仅含一个 `ART STYLE / 画风:`、`PAGE SCENE:`、
  `CHARACTER CONSISTENCY:`、`FIXED CONSTRAINTS:`；角色 digest 全部注入。
- server 单页重写：`specified` 使用用户单词，`random` 与当前单词不同；`prompt` 模式只返回
  `image_prompt`；提示词拼接幂等。
- server 多角色参考图：多图渠道走 `edit_many`；不支持时走合成图；合成失败回退/报错边界；
  1/2/3 张输出尺寸与序号正确。
- win_py：新建绘本写入 `schema_version=3` 与 `art_style`；大纲成功后写入 `meta.theme`；
  换页优先使用 `meta.theme`；v2 → v3 迁移字段映射与 `meta.theme` 回填；页面内容变化
  清空旧图旧音；配音文本为「中文单词，英文单词，中文台词」，音色取第一个角色。
- win_app：多选 1–3 个角色；画面描述保存不调用 LLM；点「重新生成提示词」调用
  `/pages/{n}/prompt`；「换一个」指定/随机请求体正确；内容变更提示覆盖旧资源。

### 10.2 验收标准

1. 新建绘本的 `book.json` 为 `schema_version=3`，`meta.art_style` 有完整 `id/name/prompt`；
   大纲生成成功后 `meta.theme` 等于本次请求的主题。
2. 大纲返回每页 `word_cn`、`word_en`、`character_ids`、`visual_description`、`image_prompt`、
   `transcript_cn`，且最终 `image_prompt` 四段结构正确、没有重复堆叠。
3. 「换一个」指定内容时页面核心单词等于用户输入；随机内容时与当前单词不同。
4. 点「重新生成提示词」只改变 `image_prompt`，不自动生图；只保存画面描述不触发云端。
5. 多角色生图按页面 `character_ids` 带参考图；豆包 / Seedream 传多图，GPT 类使用带序号合成图，
   缺图时正常降级为文生图。
6. 配音朗读文本以中文单词开头、包含英文单词和中文台词；同一页只用第一个角色的音色。
7. 打开 v2 旧书能自动迁移到 v3 并通过校验，旧字段不再出现在 `book.json`。
8. 导出仍显示中文单词 + 英文单词。
9. `shared/tests`、`server/tests`、`win_py/tests`、`win_app` 全部测试通过。
