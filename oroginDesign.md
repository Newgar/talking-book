这份Markdown文档为你总结了整个项目的核心逻辑、生产流程、技术栈要求以及数据结构。你可以直接将以下内容复制，保存为 `.md` 文件（例如 `PointReading_PictureBook_Project.md`），作为你后续开发自动化Agent的系统提示词或项目开发文档。

---

# 自制点读笔绘本自动化生成项目说明 (Project Specification)

## 1. 项目概述
本项目旨在通过程序化、自动化的方式，生成用于自制点读笔（如JOJO点读笔+DIY贴纸）的儿童双语绘本。工作流涵盖：**内容策划 -> AI生图 -> AI配音 -> 排版合成 -> 点读包映射**。
Agent需要能够根据用户输入的主题、页数、排版要求等，输出结构化的数据，并调用相应的API或生成指令。

## 2. 输入模式（支持两类IP）
Agent需要支持处理两种类型的输入需求：
*   **模式 A：复刻现有IP**（如小猪佩奇）。要求极高的角色一致性、还原原作画风，同时需规避AI的版权审查（使用特征描述法，如“穿红裙子的粉色小猪”）。
*   **模式 B：原创IP**。用户提供角色设定（外貌、服装、性格）和画风要求，Agent需生成角色设定卡（Character Sheet），并在后续所有页面中保持一致性。

## 3. 绘本排版与视觉规范 (Layout & Visual Rules)
*   **页面布局**：参考模板为「上方主图（占约70%） + 下方纯白留白区（占约30%）」。下方留白用于后期人工排版中英文文本，右下角为点读贴纸预留安全区。
*   **画面元素**：1个主体角色 + 少许配角/动物 + 互动动作。动作必须丰富（如击掌、喂食、刷牙、滑行、打雪仗等），杜绝单纯的“站立”或“手指”。
*   **文字隔离**：**绝对禁止**AI在生成的图片中生成任何文字、字母或水印。
*   **背景规范**：主图必须为**纯白背景 (Pure white background, isolated on white)**，无场景、无阴影、无多余的颜色蔓延至画布边缘。
*   **特征隔离**（针对复刻模式）：必须严防“特征污染”。例如小猪佩奇一家的特征是猪鼻子，绝不能将猪鼻子泛化到旁边的大象、老虎、考拉等动物脸上。
*   **通用画风控制词**：`A cute 2D flat cartoon style, thick bold black outlines, flat bright colors, minimalist 2D vector style.`

## 4. 核心生产流水线 (Pipeline)

### 4.1 内容生成 (Content Generation)
*   **结构**：每页需包含：页码、出场角色、动物/核心元素、画面描述、生图提示词(英文)、双语台词（中英连贯）、音频编号/贴纸编号。
*   **台词要求**：适合2-5岁儿童，中文+英文对照（如：`大象，Elephant。哇，大象的鼻子像滑梯一样，还会喷水呢！`），语言需配合画面动作。

### 4.2 图像生成 (Image Generation)
*   **接口**：FoxAPI 的 `/v1/images/edits` (图生图/Edit接口，模型：`gpt-image-2`)。
*   **cURL 参考范例**：
```bash
curl -X POST "https://api.foxapi.com/v1/images/edits" \
  -H "Authorization: Bearer YOUR_FOXAPI_KEY" \
  -F "model=gpt-image-2" \
  -F "image=@./character_reference.png" \
  -F "prompt=[英文提示词：包含特征描述、动作互动、特征隔离警告、纯白背景要求]" \
  -F "size=1024x1024" \
  -F "n=1"
```

### 4.3 音频合成 (Audio Generation)
*   **TTS方案**：可使用 VoxCPM2、阿里百炼（Qwen3-TTS-VC）、F5-TTS 等支持零样本音色克隆的模型。
*   **多语言混读避坑**：VoxCPM 等模型在读取中英混排文本时容易出现发音错误（如英文单词读成中文谐音）。
    *   **解决方案**：对于难以纠正的词汇，可使用音素输入模式 `{K OW1 AA0 L AH0}`，或直接使用谐音/拼音引导，或**拆分文本片段生成音频后，在剪辑软件（如PR）中拼接**。
*   **后期处理**：按角色音色分类生成（如佩奇、乔治、旁白）。最终需导出为序列命名的单声道音频文件（如 `001.mp3` 至 `020.mp3`）。

### 4.4 排版与物理制作 (Layout & Physical)
*   **排版工具**：WPS Word / PPT。
*   **字体**：推荐圆润无衬线体（中文：汉仪玛奇朵/站酷快乐体；英文：Fredoka/Varela Round）。
*   **字距与排版**：英文字体稍微加宽，中英文居中。如需特效，可在PPT中使用“文本效果-转换-拱形”做扇形排版，完成后截图或导出图片。
*   **导出要求**：WPS保存时务必勾选“将字体嵌入文件”，防止排版错乱。
*   **物理制作**：使用 A4过塑机 + **7丝或8丝** 的塑封膜（注意：1丝 = 0.01毫米）。塑封后裁剪为圆角，贴入点读贴纸。

## 5. Agent 数据输出规范 (JSON & OBJ)

### 5.1 页面数据结构 (JSON)
Agent 需输出标准 JSON 供自动化脚本读取：
```json
{
  "book_project": {
    "title": "绘本名称",
    "total_pages": 20,
    "pages": [
      {
        "page_number": 1,
        "character": "佩奇 (Peppa)",
        "animal_cn": "大象",
        "animal_en": "Elephant",
        "visual_description": "画面中文描述...",
        "image_prompt": "A cute 2D flat cartoon pink pig character... (包含纯白背景、特征隔离提示)",
        "point_reading_script": "大象，Elephant。哇，大象的长鼻子真厉害，像个小喷泉！",
        "sticker_id": "001"
      }
    ]
  }
}
```

### 5.2 角色音频分类结构 (OBJ/Dict)
为了后期批量处理不同角色的音色，Agent 需生成按角色分类的映射对象：
```json
{
  "角色名 (如 Peppa)": [
    {
      "page_number": 1,
      "point_reading_script": "大象，Elephant。大象的长鼻子真厉害，像个小喷泉！"
    }
  ]
}
```

## 6. 对 Agent 的下一步开发指令
请根据上述规范，在后续对话中：
1. 接受用户的“绘本需求输入”（IP类型、角色、主题、页数、动物列表等）。
2. 自动编排每一页的剧情与互动（需尽量生动、不重复）。
3. 生成带有防污染机制的精准英文 Prompt 和点读双语台词。
4. 按需输出对应的 JSON 或按角色分类的 OBJ 格式数据。