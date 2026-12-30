# AGENTS.md

给在本仓库工作的 AI 编码代理的项目说明。动手改代码前先读完本文件。

## 项目概览

- 本机运行的 Web 工具集：`server.py` 提供 HTTP 服务，浏览器访问 `http://127.0.0.1:8000`。
- 6 个功能模块，每个模块一个目录，包含命令行核心脚本、`web.py` 接口和 `index.html` 页面。
- 全部在本机处理，不上传文件；前端无构建步骤，是原生 HTML/CSS/JS。

## 运行与调试

```powershell
python server.py                # 读取 config.json 的 host/port
python server.py --port 8010    # 临时换端口
python server.py --host 0.0.0.0 # 允许内网访问
python server.py --no-open      # 不自动打开浏览器
```

- `config.json` 中的模块在启动时由 `server.py` 导入，**改代码后必须重启服务**。
- 临时产物在 `temp/`（pdf2png 启动时清空），`reports/` 与临时产物都不进 Git；页面生成的差异报告默认保存到输入目录。

## 目录结构

```
server.py          唯一入口：路由、静态资源、模块加载、在线更新
webcore.py         公共能力：文件/文件夹令牌、原生选择框、任务锁、输出捕获、打开文件夹
common/            跨模块共用代码：lightbox.py 与其 lightbox.css / .html / .js（报告页样式与灯箱）
config.json        站点信息、服务设置、更新源、模块清单
web/               共享前端：home.html、style.css、complete.js
pdf2png/           模块：核心脚本 + web.py + index.html + 报告模板/样式/脚本
diffpdf/
diffbom/
addtrialmark/
renamepdf/
mkbom/
```

`.py` 里不写内联的 HTML / CSS / JS：页面骨架放模板文件（如 `diffpdf/report.html`、`diffbom/report.css`、`tolcal/chart.js`），
跨模块共用的放 `common/`，模块专属的放模块目录，都由脚本读取后内联进输出，保证报告仍是可单独拷走的单文件。

## 模块契约

新增或修改模块时遵守以下约定：

1. `config.json` 的 `modules` 中声明：`id`、`name`、`description`、`version`、`entry`、`web`、`page`，改功能后同步提升 `version`；`enabled: false` 可临时停用。模块目录里除这三个文件外还有规则、帮助文档、报告模板等附属文件（如 `clearbom/rules.json`、`diffpdf/report.html`），必须写进该模块的 `assets` 数组，否则在线更新不会下载它们；`.py` 里不写内联 HTML / CSS / JS，一律放到模块目录或 `common/`。
2. `web.py` 暴露统一入口：

   ```python
   def handle(action: str, payload: dict, query: dict, raw: bytes = b"") -> dict
   ```

   - 页面请求地址为 `/m/<id>/api/<action>`，多数模块只实现 `run`；pdf2png 是 `convert-path` 和 `download`。
   - 参数校验失败抛 `ValueError`，运行失败抛 `RuntimeError`，`server.py` 会转成 HTTP 400 与 `{"ok": false, "error": "..."}`；其他异常返回 500。
   - 返回的 `error`/`log` 文本会直接显示给用户，必须是中文且可读。

3. 处理结果：
   - 可预览/下载的文件用 `webcore.register_file(path)` 登记，返回 `/api/output/<token>`。
   - 处理后需要"打开文件夹"时用 `webcore.register_folder(dest)` 返回 `open_folder_token`，页面端调用 `openFolder(token)`。
   - 不要把本机绝对路径暴露在 URL 中。

4. 并发：脚本大量使用 `print` 和全局统计，所有批处理必须在 `webcore.job_lock` 或 `webcore.capture_output()` 内执行（全局串行）。

5. pdf2png 的输出目录由页面通过系统目录选择框取得并作为 `dest_dir` 传入；diffpdf、addtrialmark、renamepdf、mkbom、diffbom 不弹保存位置选择框，默认写入输入文件所在目录，完成后返回保存路径及对应的 `open_folder_token` 供结果链接打开。

## 共享前端能力

页面统一引入 `/assets/style.css` 与 `/assets/complete.js`，使用：

| 方法 | 用途 |
| --- | --- |
| `postJson(url, body)` | POST JSON，失败时抛出带中文信息的错误 |
| `pickPath(options)` | 打开本机原生文件/目录选择框，返回路径；取消返回空串 |
| `pickPaths(options)` | 多选文件，返回路径数组；支持 Ctrl/Shift 多选与鼠标框选 |
| `openFolder(token)` | 打开处理后的输出文件夹 |
| `attachComplete(input, kind)` | 路径输入自动补全，`kind` 为 `pdf` / `csv` / `bom` / `bom-compare` |
| `showProgress()` / `hideProgress()` | 顶部加载进度条 |

约定：每个主处理请求开始前调用 `showProgress()`，并在 `finally` 中调用 `hideProgress()`，避免异常后进度条残留。

报告页若要复用 diffpdf 的排版与灯箱，脚本里 `from common.lightbox import CSS, LIGHTBOX`（先把仓库根目录加入 `sys.path`），按 diffpdf 的 `.pg` / `.shot` / `img.zm`（含 `data-gal`、`data-w`、`data-h`）结构输出图片即可；要换保存动作或文案时，在引入 LIGHTBOX 之前设置 `window.LB_SAVE` / `window.LB_FAB` / `window.LB_HINT` / `window.LB_DRAFT_KEY`（见 `common/lightbox.js` 开头说明）。

## UI 规范

1. **极简文案**：只保留标题和操作必需的控件，不写技术实现、隐私说明、输出规则等解释性文字；输入框不单独放 label，用途与示例写进 placeholder。
2. **一种功能只保留一种使用方式**：不并存多个入口；只剩一个选项时连选项卡一起删掉。
3. **操作区靠右、严格对齐**：参数控件与主按钮同一行靠右，输入框与按钮统一 42px 高度；结果的批量操作按钮放工具栏最右侧。
4. **结果可视化**：用缩略图卡片 + checkbox 呈现，工具栏提供全选与"已选 n 项"，勾选状态与按钮可用性实时联动。
5. **按约定保存**：pdf2png 由系统目录选择框显式选择保存位置；diffpdf、addtrialmark、renamepdf、mkbom、diffbom 默认保存到输入文件所在目录。生成新文件时重名追加序号，不覆盖已有文件。
6. **路径输入提供自动补全**：前缀过滤、目录优先、最多 50 条，支持 ↑/↓/Enter/Esc。
7. **全中文、示例具体**：文案使用中文，示例贴近真实使用场景（如 `E:\图纸\零件图.pdf`）。

## 代码风格

- 注释与 docstring 使用中文，说明"为什么"而非复述代码。
- 新文件加 `from __future__ import annotations`，使用标准库优先；引入第三方依赖前先确认确有必要。
- 保持函数小而聚焦；出错时给出可执行的提示，不要吞掉异常。

## 新增模块清单

1. 新建 `<id>/`，放入核心脚本、`web.py`、`index.html`。
2. 在 `config.json` 的 `modules` 中登记（含 `version`）。
3. 页面引入共享 CSS/JS，接入 `showProgress()` / `hideProgress()`，需要时返回 `open_folder_token`。
4. 重启 `server.py`，用真实请求验证成功与失败两条路径。

## 验证方式

```powershell
python -m compileall -q server.py webcore.py
node --check web/complete.js
```

页面内联脚本可单独提取后用 `node --check` 检查。接口验证：启动服务后请求 `POST /m/<id>/api/run`，确认返回结构与页面渲染一致。

## 其他注意

- 在线更新源配置在 `config.json` 的 `update.remote_base_url`，支持 HTTP 服务地址或共享目录；更新只覆盖 `core_files` 与各模块声明的 `entry`/`web`/`page`/`assets` 文件，并保留本机 `server`、`update` 设置。
- 新增文件后检查是否应加入 `.gitignore`（临时产物、报告、压缩包均不入库）。
