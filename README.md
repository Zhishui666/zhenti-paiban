# 真题排版

把一份 **DEX 1.5 整卷或节选** 排成 A4 PDF 和可编辑 Word。同一份输入可以打印学生版、教师卷末版和教师题后版。排版和验收都在本地运行，无需模型、密钥或联网。

| 学生版 | 教师版 · 卷末另页 | 教师版 · 题后 |
| --- | --- | --- |
| [![自编练习学生页](docs/student.png)](docs/student.png) | [![自编练习卷末答案](docs/end.png)](docs/end.png) | [![自编练习题后答案](docs/inline.png)](docs/inline.png) |
| 只保留题面和题图 | 默认教师模式。整卷之后按题号附答案及已有解析 | 答案跟在对应作答项的选项、插图和要求之后 |

上图均来自仓库内的 [自编练习](zhenti-paiban/assets/mini-source.txt)。工具按课堂打印需求重排，未取得任何考试机构的内部制卷规范，也不认证原卷真伪。通用仓库不收录学校试卷、历年试题、题库或字体。

## 安装成 Codex Skill

在 Codex 中发送以下请求。

> 请用 $skill-installer 安装 https://github.com/Zhishui666/zhenti-paiban/tree/v1.0.0/zhenti-paiban ，在本地准备 scripts/requirements.txt 的 Python 依赖，用自带样卷试排并复验。

也可以直接下载 [独立安装包](https://github.com/Zhishui666/zhenti-paiban/releases/tag/v1.0.0)，解压后将包含 `SKILL.md` 的 `zhenti-paiban` 文件夹放入个人技能目录。安装后重启 Codex。在新会话中可直接说“用 $zhenti-paiban 排这份 DEX，教师版答案放在卷末”。

## 单独运行

需要 Python 3.11 或更高版本，以及本机可用的中文 TrueType 字体。以下命令适用于 macOS 或 Linux，Windows 可把 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。如果显示缺字，请先查看 [字体配置](zhenti-paiban/references/contract.md#运行环境)。

```sh
git clone --branch v1.0.0 --depth 1 https://github.com/Zhishui666/zhenti-paiban.git
cd zhenti-paiban
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
SKILL=zhenti-paiban
P="$SKILL/scripts/paiban.py"
F="$SKILL/assets/mini.dex.json"
.venv/bin/python "$P" check "$F"
.venv/bin/python "$P" build "$F" -o out
.venv/bin/python "$P" build "$F" --teacher -o out
.venv/bin/python "$P" build "$F" --answers inline -o out
.venv/bin/python "$P" verify "out/mini-教师版-验收.json" --source "$F"
```

每次生成 PDF、Word 和同名验收文件。可加 `--format pdf` 或 `--format docx`。只要一种格式时仍会在临时目录内检查两种格式。重复运行请换输出目录，程序不会覆盖成品。打印以 PDF 为准，Word 会随字体和办公软件重排。

## 录入和复核

- 从 [最小 DEX 示例](zhenti-paiban/assets/mini.dex.json) 和 [字段说明](zhenti-paiban/references/contract.md) 开始。只有扫描件、PDF 或 Word 时，需先对源整理题组、图片、作答项和答案。工具不做 OCR，也不生成答案。
- 分开核算全卷、板块、题组、母题和作答项。未知小分填 `null`。例如翻译题只给合计 8 分，两个分项都可以为空。作文只在有明确依据时计分。分值冲突、漏题、坏图或答案错绑会阻止导出。答案不齐可出学生版。
- 检查题号和材料编号。能由结构确定的编号差错仅在排印副本上校正。用 `check "$F" --json` 可查看逐题分值、来源及校订前后记录。
- [组件规则](zhenti-paiban/scripts/components.json) 覆盖加点字、下划线、波浪线、填空、上标和断句框。PDF 按字形轮廓居中，600 dpi 检查断句框偏心。教师卷末版在 300 dpi 与独立学生版逐页比较正文像素，排除页眉的版别及页脚总页数。
- 验收能检查结构和成品的一致性。原文中已经写错的答案、图里含有的答案及学科正误仍需编辑复核。给学生时只分发学生版文件。

运行 `.venv/bin/python -m unittest discover -s tests -v` 可复跑自编样卷、异常输入、离线排版、版本隔离和文件变更测试。提交问题时请用最小自编例子复现，避免上传真实试题和个人信息。
