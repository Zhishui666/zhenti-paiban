# 字段、环境与验收

## 运行环境

推荐 Python 3.11 至 3.14。将 `scripts/requirements.txt` 安装到本地虚拟环境，使用同一解释器执行程序。依赖安装完成后不需要网络、密钥、Office 或 AI 模型。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r "$SKILL/scripts/requirements.txt"
.venv/bin/python "$SKILL/scripts/paiban.py" build "$SKILL/assets/mini.dex.json" -o ./sample-print
```

Windows 的解释器路径通常为 `.venv\Scripts\python.exe`。macOS 优先查找宋体、楷体、黑体和 Times New Roman。Windows 查找 SimSun、SimHei、KaiTi，Linux 查找 AR PL UMing、UKai、文泉驿正黑与 Liberation Serif。也可将环境变量 `ZHENTI_FONTS` 指到自定义 JSON。路径以配置文件所在目录为基准，单字体可直接填文件名，字体集用文件名和从零开始的序号。

```json
{
  "song": ["fonts/serif.ttc", 0],
  "bold": "fonts/bold.ttf",
  "hei": "fonts/sans.ttf",
  "kai": "fonts/kai.ttf",
  "latin": "fonts/latin.ttf"
}
```

使用本机可嵌入、有 TrueType 轮廓和所需汉字的字体。仓库不附字体。缺字会停止输出。不同平台和字体的换行可能不同。

## 整卷组装清单

完整输入见 [自编例卷](../assets/mini.dex.json)。顶层字段如下。

| 字段 | 含义 |
|---|---|
| schema、format_version | `liumoxuan.dex.assembly`，推荐 `1.5.0`。软件补丁号与数据契约分开。 |
| paper_id、source_sha256 | 试卷标识与来源文件的 SHA-256。保留能回查的来源，哈希只证明文件对应关系。 |
| paper | 题名 title、学科 subject、范围 scope、学期 semester、满分 total_score。范围为 paper 或 excerpt。无依据时满分用 JSON null。 |
| groups | 以题组标识为键，列出母题号 questions 和材料标识 materials。可选 teacher_notes 保存全组共用的教师补充。 |
| items | 以唯一作答项标识为键，每项列出 question、part、group、material_refs、points、answer、answer_status、analysis 和 analysis_status。 |
| flow | 按 order 从 1 连续排列的正文块，含 id、kind、text、page。section、group、question、item 指向已声明的上级。 |
| assets | 以题图标识为键，data 只接受内嵌 PNG 或 JPEG 的 data URI，sha256 对解码字节求摘要，alt 描述图片。 |

可选的 `question_scores` 以母题号字符串为键。可选的 `section_scores` 是由 `section` 和 `score` 构成的数组。section 引用标题块的 id。两层都接受 null，与题面、已知下级分数相互校验。若母题分值完整、子题分值缺失，`question_sum` 与 `known_sum` 可以不同。

```json
{
  "question_scores": {"1": 3, "2": 4, "3": 5, "4": 3, "5": 5},
  "section_scores": [{"section": "f3", "score": 12}, {"section": "f17", "score": 8}]
}
```

完整试卷从第 1 题开始，确有其他起始号时可用 `paper.first_question`。节选保留原题号。一个作答项对应一个 stem。母题分值与小题分值相互核验，只累计一次。多道小题共享一个分数时可在 parent 保留合计，把未给的小分留空。已知零分与未知分值分开记录。作文无统一分值，只有卷面或结构字段给出明确依据时才采用。

答案和解析独立标注为 `source_provided`、`reviewed` 或 `missing`。缺失内容用 null。没有解析时仅印答案。答案未齐时保留学生版，教师版停止发布并列出缺项。教师答案编号取母题号和小题号，不把数据库主键印到卷面。

卷头用 school、title、meta。正文用 section、instruction、parent、material、credit、stem、option、sentence_bank 和 note。多段材料可按换行拆分。材料可带 role 指明 title、author、verse 等语义。图片用 image，anchor.after 指向紧邻前块，placement 为 below，align 取 left、center 或 right，width_ratio_of_text 为大于零且不超过 1 的数。table.rows 为 1 至 7 列矩形文字数组，整表同页。原始页号可空。显式 break_before 或原始页码改变触发分页，长内容允许自然续页。

选项型作答区 `response.kind=choice` 的 count 表示候选数，select 表示需要选择的个数。断句题使用 sentence_bank 中的候选字母。题图需要左图右文时，在紧跟题干的 image 上增加 `composition=left_of_stem`，图片宽度不超过正文的 45%，题干须为单段。其余图片在前一块下方。

`items` 中可用 `answer_type` 标出 reference、sample 或 model_essay。顶层 `teacher_supplements` 为补充资料数组，每项含 group、blocks 和可选 asset。blocks 每段用 text 保存。组补充仅在该组最后一道答案之后印一次，教师专用图片不能以相同图片字节出现在题面。

## 行内组件

| 原文标记 | 排印效果 |
|---|---|
| `{{visual:a|underline|岸边}}` | 下划线 |
| `{{visual:b|wave|一潮又一潮}}` | 波浪线 |
| `{{visual:c|emphasis-dot|缓缓}}` | 逐字加点 |
| `{{visual:d|blank|________}}` | 连续作答横线，普通下划线也可识别 |
| `{{visual:e|slot|A}}` | 带居中编号的填空线 |
| `{{visual:f|box|B}}` | 断句候选框，按字形轮廓居中 |
| `{{visual:g|superscript|①}}` | 上标注码 |

后三种为兼容扩展。旧读写器若仅支持四种基础标记，应先验证互操作。断句题的 sentence_bank 中，连续出现的 A、B、C 等候选字母也会自动识别。普通选择题选项保持文本。嵌套标记和无法无损重排的复杂表格需要先对照原件处理。

## 验收依据

1. 结构校验覆盖题组材料、唯一题干、选项顺序、图像锚点和答案状态。只改印刷层中可由绑定关系或单一编号异常确定的错误，`check --json` 返回完整校订记录。
2. 检查整卷、大题、题组、母题与作答项的计分关系。可验证的和须一致，部分已知时不得超过上级。未标分项不填零，不用剩余分数倒推均分。
3. 先在临时目录生成并核验两个格式。PDF 逐页回读文字、页码、标线、题图和页边。卷末版另起页前的题面与独立生成的学生版正文逐页按 300 dpi 比对。300 dpi 测净空，600 dpi 测候选框字形中心。校验 Word 正文、表格、图片数、特殊标记和卷末分页属性。
4. 通过后才写入输出文件和验收摘要。目标已存在时停止。复验时提供同一份 DEX。摘要用于检测意外变化，不是电子签名，也不能判断原卷答案在学科上是否正确。

按同一份原始 DEX 在相同引擎、依赖和字体下复现。若来源本身把正确答案写进了题干或图像，程序无法可靠识别全部语义泄漏。正式下发前仍应复核来源。程序仅排版已有材料，不提供官方原版认定。
