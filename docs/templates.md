# 模板约定

## 一句话

**一份排好的成品 docx 就是一份模板**，不需要占位符。

内置模板 `templates/peppa-zoo` 的显示名是「中英单词绘本」，新建向导、项目列表等界面按显示名展示；
模板目录名与 `template_id` 仍是 `peppa-zoo`，不要改名。

## 要求

模板必须包含两部分：

| 部分 | 要求 |
|---|---|
| 封面 | 1 页，含 **1 张图** + **1 个文本框**（中文标题和英文标题都放在里面） |
| 内页 | 1 页，含 **N 张图**（N=1 或 2，2 表示左右两页拼一张纸）+ **N 个文本框** |

程序按以下规则自动识别，**不用改名、不用加 `{{}}`**：

- 文档里第一个带图的段落 = 封面原型，第二个带图的段落 = 内页原型；
- 图片按文档顺序对应第 1 张、第 2 张；
- 文本框按文档顺序对应第 1 张、第 2 张图；
- 文本框里的中文（CJK 字符）当作中文词，英文（拉丁字母）当作英文词；
- 页面尺寸、页边距、裁剪辅助线、图片裁切（`srcRect`）、字体、字号全部原样保留。

## 新增一套版式

1. 在 WPS/Word 里排好一张封面 + 一张内页（其余页删掉，留下空段落没关系）；
2. 另存为 `xxx.docx`；
3. 丢进：
   ```
   templates\
     peppa-zoo\           # 一套版式一个文件夹
       template.docx      # 封面 + 内页原型可以放在同一个文件里
   ```
4. 命令行传 `--template templates\peppa-zoo\template.docx` 即可。

## 单节 vs 多节模板

两种都能用，程序会自动适配：

- **多节模板**（旧 `final.docx`）：每张纸自带分节符；
- **单节模板**（新 `final - 副本.docx`）：分节符只在文末，封面和内页之间夹着一堆空段落。

对单节模板，程序会忽略空段落，并自动补一个分节段，保证封面和每张纸各占一页。
所以模板里残留的空行不会变成空白页。

## 模板清洗（推荐）

手动删页容易留下空段落、多余页面。用清洗工具生成一份干净模板：

```powershell
python win_py\scripts\extract_template.py `
  --src "output\pdf\final - 副本.docx" `
  --out "templates\peppa-zoo\template_clean.docx"
```

输出特点：

- 正好 **2 页**：封面 + 一个内页原型；
- 空段落全部删除，只保留封面后的一个分节段；
- 只保留被引用的图片（示例：4.0 MB → 2.0 MB）；
- 裁剪线原样保留（它们和图在同一个段落里）。

已生成 `templates\peppa-zoo\template_clean.docx`：2 页，结构与导出结果 0.000% 一致。

## 运行时对残留内容的处理

即使模板没洗过，导出也不会出错：

| 情况 | 行为 |
|---|---|
| 中间有 N 个空段落 | 忽略，不进入输出 |
| 有第 3 个及以后的带图段落 | 只用前两个，并打印提示 |
| 空段落 > 2 个 | 提示可用 `extract_template.py` 清洗 |

## 样式可改：边框与字体

模板旁边放一个 `style.json`，导出时套用。**只改样式，不动版式**（位置/大小/裁切比例仍由模板决定）。

```json
{
  "border": { "color": "#1F4E79", "dash": "sysDot", "width_pt": 6 },
  "page": {
    "en": { "family": "Ranchers", "size_pt": 36, "letter_spacing_pt": 2, "line_spacing": 1.2, "color": null },
    "cn": { "family": "纳挼崩音黑", "size_pt": 24, "letter_spacing_pt": 1, "line_spacing": 1.2, "color": null }
  },
  "cover": {
    "en": { "family": "Ranchers", "size_pt": 26, "letter_spacing_pt": 0, "line_spacing": null, "color": null },
    "cn": { "family": "纳挼崩音黑", "size_pt": 26, "letter_spacing_pt": 0, "line_spacing": null, "color": null }
  }
}
```

- `color: null` 表示保持模板原值（边框当前是主题色 `accent1`，不动它就不会偏色）；
- `letter_spacing_pt`：**字间距**，单位 pt，可负（收紧要字）；`null` = 保持模板；
- `line_spacing`：**行间距倍数**，1 = 单倍；作用在该段的段落上，封面中英在同一段时优先用中文设置；
- 线型只能取 Word 内置值：`solid / dot / sysDot / dash / sysDash / lgDash / dashDot / sysDashDot / lgDashDot / sysDashDotDot / lgDashDotDot`；
- 字体要求本机已安装；
- 套用与模板完全一致的样式是**像素级 no-op**（已实测 11 页 0.000% 差异）。

命令行也能临时覆盖：

```powershell
python win_py\scripts\export_docx.py ... `
  --style "templates\peppa-zoo\style.json" `
  --border-color "#C00000" --border-dash dash --border-width 3 `
  --font-en "Arial" --size-en 30 --spacing-en 2 --line-en 1.4 `
  --font-cn "微软雅黑" --size-cn 20 --spacing-cn 1 --line-cn 1.4
```

封面用 `--title-font-en/cn`、`--title-size-en/cn`、`--title-spacing-en/cn`、`--title-line-en/cn`。

定位规则（不依赖形状名，因为 `矩形 2` 这种名字克隆后会重复）：

- **页边框** = `prstGeom=rect` + 无填充 + 有描边 + 文本框里没有文字；
- **英文/中文** = 按 run 内容判断：含中日韩走中文字体，含拉丁字母走英文字体，纯标点/空格保持原样。

暂不支持：裁剪辅助线（`直接连接符`）的颜色/线型，目前跟随模板。

## 常见坑

- **裁剪线必须在同一个组合里**：如果拆散了，替换图片时可能错位；
- **文本框不要设成"固定大小且不自动调整"**：长单词（`Polar Bear`、`Flamingo`）会溢出。程序会自动加 `normAutofit` 兜底，但模板本身留足宽度更稳；
- **图片请用正方形**：内页原型按 1:1 显示，非方图会被拉伸；
- 封面允许 `srcRect` 裁切（现有模板就是裁掉上下白边），内页不做裁切。

## 从现有项目提取模板

```powershell
# 以《佩奇一家去动物园》为例：它本身就是合格模板
python win_py\scripts\export_docx.py `
  --content "...\content.json" `
  --images  "...\无字图" `
  --template "...\final.docx" `
  --out     "output\demo.docx"
```

后续会加 `scripts/extract_template.py`，一键把多页成品拆成 `cover.docx` + `page.docx`。

## 文字是怎么填进去的

不是简单"整个替换"，而是**按原 run 的字符占比重新分配**：

- 每个 run 保留自己的颜色、描边、字号，所以封面那种"逐字变色"的标题不会丢；
- 文字长度和原来一致时是 1:1 对应，改词也不会串色；
- 中文/英文各占自己的段落，标点和空格参与分配，不会重复渲染。

## 已验证

- 旧模板 `final.docx`（多节，每张纸自带分节符）
- 新模板 `final - 副本.docx`（单节，新裁剪辅助线，中间夹空段落）

两套都生成 11 页，与各自原件转 PDF 逐页对比：**0.000% 结构差异**。
当前默认模板：`templates\peppa-zoo\template.docx`。
