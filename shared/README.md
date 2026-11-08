# shared/ —— 跨端契约

`server/`、`win_py/`、`win_app/`、`admin_web/` 共用的 JSON Schema。所有 schema 使用
**JSON Schema Draft 2020-12**，文件内 `$id` 仅用于引用解析，不联网。

| 文件 | 约束对象 | 用途 |
|---|---|---|
| `schema/book.schema.json` | `books/<id>/book.json` | 单本绘本的完整项目文件：元数据、插画风格、封面、冻结版式、角色、页面与生成状态 |
| `schema/template.schema.json` | `templates/<id>/template.json` | 模板清单：`id + version + sha256` 用于本地/云端一致性校验，`page_template`、`cover_templates` 指向包内 docx |
| `schema/style.schema.json` | `templates/<id>/style.json`、`book.json.style` | 版式样式：`border` + `page`/`cover` × `en`/`cn`，与 M0 的 `templates/peppa-zoo/style.json` 同构 |

## book.json v4 数据模型

v4 的页面是「核心单词 + 1–4 个角色 + 中文台词 + 画面描述 + LLM 生图提示词」；
整本书新增顶层 `cover`（封面角色、画面描述、提示词与封面图），并在 `meta` 上记录创建时选择的插画风格。
版式样式仍放在顶层 `style`（`style.schema.json`），与插画风格 `meta.art_style` 是两件事。

### 顶层与 `meta`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema_version` | integer | 是 | 固定为 `4`；传 `2`、`3` 或其它值会被拒绝 |
| `meta` | object | 是 | 书籍元数据 |
| `style` | object | 是 | 创建时冻结的版式样式快照，见 `style.schema.json` |
| `characters` | array | 是 | 本书使用的角色，`id` 对应 `characters/<id>/` |
| `cover` | object | 是 | 封面：角色、中文画面描述、最终提示词、封面图与生图状态 |
| `pages` | array | 是 | 3–30 页，`pages[i].number == i + 1` 由应用层保证 |

`meta` 必填：`id`、`title_cn`、`title_en`、`page_count`、`template_id`、`template_version`、
`style_id`、`art_style`、`created_at`。

`meta.art_style` 是创建绘本时选择的插画风格，结构固定为：

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | string | slug，1–64 | 画风 id，如 `watercolor` |
| `name` | string | 1–100 | 画风名称，如「水彩」 |
| `prompt` | string | 1–1000 | 英文画风提示词，注入每页最终 `image_prompt` 的 `ART STYLE / 画风` 段 |

`meta.theme` 是创建绘本时输入的故事主题（可选，0–500 字符）：大纲生成成功后写入，
换页时优先作为主题；缺失或为空白时回退 `meta.title_cn` / `meta.title_en`。
新建向导要求主题 20–500 字，这是应用层校验，schema 只限制上限 500。

### `cover`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `character_ids` | string[] | 1–4 个、不重复 | 封面出现的角色 id，必须存在于 `characters`；大纲默认取全部角色，最多 4 个 |
| `visual_description` | string | 0–2000 | 中文封面画面描述，编辑器主要编辑字段 |
| `image_prompt` | string | 0–4000 | 最终封面提示词，由程序按画风/角色/固定约束拼成 |
| `image` | string \| `""` \| `null` | 项目内相对路径 | 未生成时为空或 `""`；完成后写 `pages/000.png` |
| `status` | object | 仅 `image` | 状态取值 `pending` / `running` / `done` / `failed` |

封面没有 `transcript_cn` / `audio`，也不参与配音；schema 的 `additionalProperties: false`
会拒绝往 `cover` 里塞页面字段。

### `pages[]`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `number` | integer | 1–30 | 页码，从 1 连续递增 |
| `character_ids` | string[] | 1–4 个、不重复 | 本页出现的角色 id，必须存在于 `characters` |
| `word_cn` | string | 1–100 | 本页核心中文单词，不能为空 |
| `word_en` | string | 1–100 | 对应英文单词，不能为空 |
| `visual_description` | string | 0–2000 | 中文画面描述，编辑器主要编辑字段 |
| `image_prompt` | string | 0–4000 | 最终生图提示词，由程序按画风/场景/角色/约束拼成 |
| `transcript_cn` | string | 0–1000 | 中文点读台词 |
| `image` | string \| `""` \| `null` | 项目内相对路径 | 未生成时为空；完成后写 `pages/NNN.png` |
| `audio` | string \| `""` \| `null` | 项目内相对路径 | 未生成时为空；完成后写 `audio/NNN.mp3` 或 `audio/NNN.wav` |
| `status` | object | `script` / `image` / `audio` | 状态取值 `pending` / `running` / `done` / `failed` |

以下 v2 旧字段已删除，schema 的 `additionalProperties: false` 会直接拒绝：
`character_id`、`animal_cn`、`animal_en`、`transcript_en`。

## 版本策略

- **book**：`schema_version` 是必填整数，当前为 `4`。字段新增、删除、类型或语义变化都视为破坏性变更：
  递增 `schema_version`，同时提供迁移函数。旧 `content.json` → v2 的迁移在 `win_py` 的
  `/projects/{id}/import`；v2 / v3 → v4 由 `win_py` 读取/保存 `book.json` 时自动完成。
  同一 `schema_version` 内只允许修正描述、放宽约束，不允许新增必填字段。
- **v2 → v3 迁移**：`win_py` 的 `store.get_project()` 与 `store.save_book()` 都会调用
  `migrate_v2_to_v3()`（函数名保留兼容，目标版本已是 v4），在内存中升级后再做 schema 校验，
  调用方无需额外处理。映射规则：

  | v2 字段 | v3 处理 |
  |---|---|
  | `pages[i].character_id` | 转成 `character_ids: [character_id]`；缺失时回退到本书第一个角色 |
  | `pages[i].animal_cn` / `animal_en` | 转成 `word_cn` / `word_en`；仍为空时回退角色名或 `待填写` / `TBD` |
  | `pages[i].transcript_en` | 删除，只保留 `transcript_cn` |
  | `meta.art_style` 缺失 | 合并默认画风，保证 `id` / `name` / `prompt` 都非空 |
  | `meta.theme` 缺失或空白 | 用 `meta.title_cn` 回填，其次 `meta.title_en`，截断 500 字符；已有非空值保持不变 |

- **v3 → v4 迁移**：读取或保存旧书时补齐顶层 `cover`，并统一收紧每页角色上限。

  | v3 状态 | v4 处理 |
  |---|---|
  | 缺 `cover` | 用本书前 4 个角色填 `character_ids`；`visual_description` / `image_prompt` / `image` 为空字符串；`status.image = pending` |
  | `cover.character_ids` 缺失或为空 | 回退到本书前 4 个角色 |
  | `cover.character_ids` 超过 4 个 | 只保留前 4 个 |
  | `pages[i].character_ids` 超过 4 个 | 只保留前 4 个 |
  | `meta.theme` 超过 500 字符 | 截断到 500 字符 |

  已是 v4 的数据只补缺失的 `cover` 字段并截断超限数组，其余字段原样返回；迁移不会把旧文件降级。
  v1 `content.json` 先由 `migrate_v1()` 产出 v2，再统一经过 `save_book()` 的 v2 → v4 迁移。
- **style**：没有独立版本号，随 `book.schema.json` 的 `schema_version` 走；`book.json.style` 是创建项目时的
  样式快照，模板升级不会改动旧书。
- **template**：`version` 是模板内容版本（整数，变更 docx/样式即递增）；`sha256` 是模板文件的 64 位小写
  十六进制摘要（建议对 `page_template` 指向的 docx 计算），用于校验与缓存失效。云端 `TemplateMeta` 与本地清单
  必须一致。
- 三份 schema 都设置了 `additionalProperties: false`（顶层与关键对象）。未知字段会被拒绝，因此新增字段必须
  走版本升级，避免跨端静默丢字段。

## JSON Schema 表达不了、由应用层保证的规则

`book.schema.json` 只能约束单页字段，以下规则请在 `win_py` 的 store/校验层实现（服务端返回大纲时也应校验）：

1. `meta.page_count == len(pages)`（3–30）。
2. `pages[i].number == i + 1`，即从 1 开始连续递增、不重复。`pages` 数组上的 `uniqueItems: true`
   只能拦截完全相同的页对象，不能替代按 `number` 去重。
3. `image` / `audio` 若是非空字符串，必须是项目根目录内的相对路径（schema 已禁止绝对路径、盘符、UNC、`..`）；
   落盘前仍需 `Path.resolve()` 后确认位于项目根目录内，防止符号链接逃逸。
4. `image` / `audio` 允许 `""` 或 `null`，表示“尚未生成”的草稿页；生成完成后写回
   `pages/NNN.png`、`audio/NNN.mp3` 形式的相对路径。封面图固定写 `pages/000.png`，并同步写入
   `cover.image`。
5. `pages[i].character_ids` 必须引用 `book.characters` 中已存在的角色 id；schema 只校验数量（1–4）
   与去重，不校验角色归属。
6. `cover.character_ids` 必须 1–4 个且都存在于 `book.characters`；`cover.image` 与页面图片一样受
   项目根目录路径约束，`cover.status.image` 只允许四种任务状态。
7. `meta.art_style` 在创建后不再随画风字典变化；它只影响最终 `image_prompt` 的
   `ART STYLE / 画风` 段，不参与版式渲染。

路径正则禁止：以 `/`、`\` 开头，`X:` 盘符，任何 `..` / `.` 路径段，以及 Windows 保留字符
`\ / : * ? " < > |`；路径分段不能为空（不允许结尾分隔符）。

## 用法

book schema 通过相对 `$ref` 引用 `style.schema.json`，校验时需要把三份 schema 注册到同一个 registry：

```python
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

schema_dir = Path("shared/schema")
schemas = [json.loads(p.read_text(encoding="utf-8")) for p in schema_dir.glob("*.json")]
registry = Registry().with_resources(
    (s["$id"], Resource.from_contents(s, default_specification=DRAFT202012))
    for s in schemas
)
book_schema = next(s for s in schemas if s["$id"].endswith("/book.schema.json"))
book = json.loads(Path("books/demo/book.json").read_text(encoding="utf-8"))
Draft202012Validator(book_schema, registry=registry).validate(book)
```

`referencing` 是 `jsonschema` 自带的依赖，不需要额外安装。

## 测试

```bash
python -m pytest shared/tests -q
```

测试覆盖：三份 schema 通过 `Draft202012Validator.check_schema`；v4 合法 book（含 `cover`、
`meta.art_style`、每页 1–4 个角色、`meta.theme` 500 字）通过；缺 `schema_version`、
`schema_version != 4`、缺 `cover`、缺 `meta.art_style`、`character_ids` 为空或超过 4 个、
`cover.character_ids` 为空或超过 4 个、`cover` 出现页面专属字段（如 `transcript_cn` / `audio`）、
`cover.status` 缺 `image`、`meta.theme` 超过 500 字、`word_cn` / `word_en` 为空、页面出现
`animal_cn` 等 v2 旧字段、绝对路径/盘符/UNC/`..` 资源路径、`page_count` 越界、页码为 0、
模板 sha256/version/路径非法均被拒绝；`templates/peppa-zoo/style.json` 原文件可直接通过 style schema。
`server/tests` 另覆盖大纲标题（`title_cn` 4–16 个汉字、`title_en` 2–8 个单词且不超过 60 字符）与
封面对象生成。
