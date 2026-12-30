# 重页 RePage

RePage 是一个本地命令行工具，把有文字层的单栏中文 PDF 重排为可调字号、可搜索的 EPUB 3。转换不上传文件，不需要大模型、API Key 或 Calibre。

**适合**：能复制出正常文字的小说、非虚构图书，以及从 Word、浏览器等导出的单栏图文 PDF。
**不支持**：整本只有扫描图片、没有可提取文字的 PDF。RePage 不做 OCR，也不会把整本扫描件打包成图片版 EPUB。

## 快速开始

需要 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。项目要求 Python 3.11 或更高版本，`uv` 可以自动下载合适的 Python 并创建项目虚拟环境。首次安装需要联网。

### 1. 安装工具

已有 Git 和 uv 可以跳过。macOS 使用 Homebrew：

```bash
brew install git uv
```

Windows 使用 PowerShell（尚未在 Windows 实机验证）：

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
```

### 2. 拉取仓库并安装依赖

重新打开终端，执行：

```bash
git clone https://github.com/coffee-kiana/RePage.git
cd RePage
uv sync --locked
uv run repage --help
```

后续命令都在 `RePage` 目录下执行，无需手动激活虚拟环境。

### 3. 转换第一本书

以 macOS 下载目录中的 `我的书.pdf` 为例：

```bash
uv run repage convert "$HOME/Downloads/我的书.pdf"
open output
```

也可以在终端输入 `uv run repage convert`，加一个空格，把 PDF 从 Finder 拖入终端，再按回车。

Windows 示例：

```powershell
uv run repage convert "D:\Books\我的书.pdf"
explorer output
```

成功后会生成 `output/我的书.epub`。原 PDF 保持不变；如果 EPUB 已存在，新文件名会追加序号。`output/` 已被 Git 忽略，不会随仓库同步。

## 分析与复核

想先判断一本书是否适合转换，可以只分析、不导出。以下示例假设 `book.pdf` 在当前目录：

```bash
uv run repage inspect book.pdf
```

终端会输出 JSON，包含页数、正文字号、行距、过滤行数、插图数量及 `warnings`。例如 `"no_text": [1, 12]` 表示第 1、12 页没有提取到文字，可能是封面或整页插图。

如果有警告，`convert` 默认暂停，不生成 EPUB。请先打开原 PDF 核对列出的页码。确认这些页面可以按图片保留、其他风险也可接受后，再执行：

```bash
uv run repage convert book.pdf --accept-review
```

`--accept-review` 只是确认已复核，不能修复乱码、纠正多栏阅读顺序，也不能绕过纯扫描件限制。

### 常用命令

```bash
# 保存分析报告。报告目录必须已存在，JSON 文件不能重名。
uv run repage inspect book.pdf --report book-analysis.json

# 指定 EPUB 输出目录，同时保存转换报告
uv run repage convert book.pdf --out ./exports --report book-result.json

# 查看所有转换参数
uv run repage convert --help
```

退出码：`0` 成功，`1` 输入、转换或校验失败，`2` 有页面需要复核。

## 转换效果与限制

RePage 根据字号、行距和页面坐标恢复自然段，尝试识别标题、过滤重复页眉页脚、保留插图并生成目录。导出后会回读 EPUB，检查正文、图片和目录引用。

报告中的 `verified: true` 表示内部检查通过，不代表排版已经人工校对。建议抽查章节开头、跨页段落和长图。双栏论文、复杂表格、代码、公式及脚注可能出现错序或断行。

当前版本一次处理一个文件，仅导出 EPUB。桌面界面、批量转换及 Markdown、TXT 导出属于规划功能。

## 更新与测试

```bash
git pull --ff-only
uv sync --locked
uv run python -m unittest discover -s tests -v
```

项目文档：[产品需求](docs/PRD.md) · [技术方案](docs/technical-design.md)
