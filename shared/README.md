# shared/ —— 跨端契约

`server/`、`win_py/`、`win_app/`、`admin_web/` 共用的 JSON Schema。所有 schema 使用
**JSON Schema Draft 2020-12**，文件内 `$id` 仅用于引用解析，不联网。

| 文件 | 约束对象 | 用途 |
|---|---|---|
| `schema/book.schema.json` | `books/<id>/book.json` | 单本绘本的完整项目文件：元数据、冻结样式、角色、页面与生成状态 |
| `schema/template.schema.json` | `templates/<id>/template.json` | 模板清单：`id + version + sha256` 用于本地/云端一致性校验，`page_template`、`cover_templates` 指向包内 docx |
| `schema/style.schema.json` | `templates/<id>/style.json`、`book.json.style` | 版式样式：`border` + `page`/`cover` × `en`/`cn`，与 M0 的 `templates/peppa-zoo/style.json` 同构 |

## 版本策略

- **book**：`schema_version` 是必填整数，当前为 `2`。字段新增、删除、类型或语义变化都视为破坏性变更：
  递增 `schema_version`，同时提供迁移函数（旧 `content.json` → v2 的迁移在 `win_py` 的 `/projects/{id}/import`）。
  同一 `schema_version` 内只允许修正描述、放宽约束，不允许新增必填字段。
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
   `pages/NNN.png`、`audio/NNN.mp3` 形式的相对路径。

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

测试覆盖：三份 schema 通过 `Draft202012Validator.check_schema`；合法 book/template/style 通过；缺
`schema_version`、`schema_version != 2`、绝对路径/盘符/UNC/`..` 资源路径、`page_count` 越界、页码为 0、
模板 sha256/version/路径非法均被拒绝；`templates/peppa-zoo/style.json` 原文件可直接通过 style schema。
