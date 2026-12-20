---
name: zhenti-paiban
description: 真题排版。将中文 DEX 1.5 整卷或节选组装清单排成学生版、教师卷末答案版或教师题后答案版，输出 A4 PDF 和可编辑 Word，复核题号、分值、材料、答案与特殊标记。用户要给真题、校卷、高考语文卷重排、切换答案位置、核对整卷与小题分数时使用。只接受已有结构化内容，不负责 OCR、解题或编写答案。
---

# 真题排版

以本目录为技能根目录。命令里的 `$SKILL` 指本目录的绝对路径。先检查工作区是否已有接入了此排版引擎的试卷库。若有，优先使用原库的导入、排版和验收入口，让版本与分值记录一起保存。没有接入时，直接运行本技能。

## 输入与版本

- 读取原始 DEX JSON。需要 `schema=liumoxuan.dex.assembly` 和 1.5 组装数据。确认是整卷还是节选。只收到 PDF、Word、扫描件或旧版题块时，先说明需要对源整理成组装清单。不要只改版本号。
- 默认生成学生版。用户指定教师版且未说明答案位置时，将答案与解析按题面顺序另起一页附在卷末。指定题后时，答案排在本作答项最后一个选项、图表或附属材料之后。需要两种教师版时分别生成。
- 排版时不调用模型，不访问网络，不补造分数和答案。未确认的分值保留空值。只根据明确的计分说明补齐有唯一依据的分数。发现冲突就停止发布。
- 原稿只读。为本次任务使用新的输出目录。学生交付只取学生版文件，不附原始 DEX、教师文件或内部校订记录。

## 运行

使用已安装依赖的 Python 3.11 或更新版本。缺包、字体或需要查看 DEX 字段时，读 [运行和字段](references/contract.md)。可先在新目录用 `assets/mini.dex.json` 验证环境。

```sh
python3 "$SKILL/scripts/paiban.py" check "$INPUT" --json
python3 "$SKILL/scripts/paiban.py" build "$INPUT" -o "$OUT"
python3 "$SKILL/scripts/paiban.py" build "$INPUT" --teacher -o "$OUT"
python3 "$SKILL/scripts/paiban.py" build "$INPUT" --answers inline -o "$OUT"
python3 "$SKILL/scripts/paiban.py" verify "$RECEIPT" --source "$INPUT"
```

只执行需要的版本。可加 `--format pdf` 或 `--format docx`。验收文件与版本同名，后缀为 `-验收.json`。编排参数和组件定义见 `scripts/settings.json`、`scripts/blocks.json` 和 `scripts/components.json`。

## 交付

确认退出码、输出文件和验收记录一致。检查题图所在页、首尾页、答案起始处和复杂标记页。可编辑 Word 会随字体和办公软件重排，打印优先使用内嵌字体的 PDF。分别报告母题数、作答项数、满分、已知小分合计、空值数、校订项和教师答案起始页。没有明确满分时区分分项推算值和未给出。遇到阻断先指出原卷位置和具体原因，保留原稿，不绕过验收。
