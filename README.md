# Spark 图纸处理工具集

一套在本机运行的 PDF / BOM 批处理工具，通过本地 Web 页面操作。所有处理都在本机完成，文件不会上传到外部网络。

## 功能模块

| 模块 | 说明 |
| --- | --- |
| **pdf2png** | 把 PDF 按页渲染成 PNG，支持缩略图预览、勾选和批量保存。 |
| **diffpdf** | 逐页渲染并比较两个 PDF，生成可批注的 HTML 差异报告；也支持 CSV 清单批量比对。 |
| **addtrialmark** | 批量为 PDF 加盖或删除红色「试做图纸」印章。 |
| **renamepdf** | 为 PDF 图纸增加或删除文件名前后缀。 |
| **noname** | 读取 PDF 文件名与标题栏零件名，在 PDF 所在目录生成 `namelist.xlsx`。 |
| **mkbom** | 从 BOM PDF 图纸或 CSV 清单读取零件表，递归展开生成多层级 BOM 表，支持 CSV / Excel 输出。 |
| **diffbom** | 比较两个 CSV 或 Excel BOM 文件的内容差异，生成可在浏览器打开的 HTML 对比报告。 |
| **clearbom** | 按层级规则删除 BOM 中的行，另存为 `<原名>_clear`。 |
| **tolcal** | 读取 CSV 尺寸公差，计算极值法与 RSS 结果并生成 HTML 报告。 |
| **commentpdf** | 把 PDF 生成可批注的网页（方框、圆、箭头、铅笔、文字），批注后保存为 `<原名>_annotated.pdf`。 |

## 环境要求

- Windows（带图形界面，需要系统文件选择框）
- Python 3.10+
- 依赖：

  ```powershell
  pip install pymupdf typer pillow numpy pdfplumber openpyxl
  ```

## 启动

```powershell
cd E:\WORK\10_spark
python server.py
```

默认访问地址 `http://127.0.0.1:8000`，启动后会自动打开浏览器。

常用参数：

```powershell
python server.py --port 8010     # 换端口（默认取 config.json）
python server.py --host 0.0.0.0  # 允许内网其他电脑访问
python server.py --no-open       # 启动后不打开浏览器
```

停止服务按 `Ctrl+C`。

## 配置

编辑根目录的 `config.json`，修改后需重启服务：

- `site_title` / `site_subtitle`：首页标题与副标题。
- `version`：工具集版本号，用于在线更新对比。
- `server`：监听地址、端口、是否自动打开浏览器。
- `update`：在线更新源与是否在打开首页时检查更新。
- `modules`：启用的模块清单，`enabled: false` 可临时隐藏某个模块。

## 在线更新

在 `config.json` 的 `update.remote_base_url` 填入更新源后，首页检测到新版本会显示更新横幅：

- 填 HTTP 地址（如 `http://192.168.1.100:8000`）：对方运行着本工具，通过接口拉取文件。
- 填共享目录（如 `Z:\spark` 或 `\\nas\share\spark`）：直接读取共享盘中的文件，无需对方运行服务。
- 留空则不检查更新。

更新只覆盖 `core_files` 与各模块声明的脚本/页面，本机的 `server`、`update` 设置会被保留，更新后需重启服务。

## 目录结构

```
server.py          服务入口：路由、静态资源、模块加载、在线更新
webcore.py         公共能力：文件/文件夹令牌、原生选择框、任务锁、输出捕获
common/            跨模块共用：lightbox.py 与 lightbox.css / .html / .js（报告页样式与灯箱）
config.json        站点、服务、更新与模块配置
web/               共享前端资源（首页、样式、通用脚本）
pdf2png/           PDF 转 PNG
diffpdf/           PDF 差异比对
addtrialmark/      PDF 加盖试做印章
renamepdf/         PDF 批量重命名
noname/            PDF 零件名提取
mkbom/             BOM 汇总
diffbom/           BOM 内容差异比对
clearbom/          BOM 按层级清理
tolcal/            尺寸链计算
commentpdf/        PDF 批注并写回 PDF
temp/              运行时临时文件（不进 Git）
reports/           默认差异报告输出目录（不进 Git）
```

每个模块目录内包含：命令行核心脚本、`web.py`（页面接口）、`index.html`（页面），以及报告模板/样式/脚本（如 `diffpdf/report.html`）。这些资源在生成报告时内联，输出仍是单文件。

## 开发说明

界面设计原则、模块契约、共享前端能力和验证方式见 [AGENTS.md](AGENTS.md)。

## 许可

内部使用工具，未附带开源许可证。
