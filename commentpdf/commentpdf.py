"""commentpdf：把 PDF 页面渲染成可批注的 HTML，并把批注写回 PDF。

流程：
    1. 收集目标 PDF（单个文件、多个文件或文件夹内的 PDF）；
    2. 用 PyMuPDF 逐页渲染成 JPEG，内联成一个自包含的 HTML 批注页，
       版面与灯箱沿用 diffpdf 的报告页，只是每页只有一张图；
    3. 在灯箱里批注（方框 / 圆 / 箭头 / 铅笔 / 文字，可调线宽、线色、
       字高、字色、底色和透明度，支持选中拖动、缩放、复制粘贴与删除），
       操作与 diffpdf 完全一致；
    4. 保存时前端用灯箱同一套 canvas 绘制函数把每页批注重绘成透明 PNG，
       服务端把图片整页盖到原始 PDF 上，输出 <原名>_annotated.pdf，
       与网页所见保持一致。

批注坐标一律用“相对页面的 0~1 比例”存储，线宽与字号按页面宽度的千分比
存储，字段名与 diffpdf 的灯箱一致（color / lw / fs / bg / bgA）。
导出图片按 300 DPI 栅格化，页宽上限 3600 px，避免大图纸占用过多内存。
"""

from __future__ import annotations

__version__ = "1.2.0"

import base64
import html
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Iterable, Optional, Sequence

import pymupdf
import typer

MODULE_DIR = Path(__file__).resolve().parent

# 报告页的样式与灯箱与 diffpdf 共用同一份（项目根目录的 lightbox.py）
_ROOT = MODULE_DIR.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from lightbox import CSS, LIGHTBOX  # noqa: E402

DEFAULT_DPI = 110
JPEG_QUALITY = 82
MAX_PAGES = 200          # 一次性渲染页数上限，避免生成几百 MB 的 HTML
MAX_FILES = 40


def collect_pdfs(paths: Sequence[Path]) -> list[Path]:
    """展开输入的路径：文件取本身，文件夹取其中所有 PDF（不递归子目录）。"""
    found: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        found.append(resolved)

    for raw in paths:
        target = Path(raw).expanduser()
        if not target.exists():
            raise ValueError(f"路径不存在：{target}")
        if target.is_dir():
            pdfs = sorted(
                (item for item in target.glob("*.pdf") if item.is_file()),
                key=lambda item: item.name.lower(),
            )
            if not pdfs:
                raise ValueError(f"文件夹里没有 PDF：{target}")
            for item in pdfs:
                add(item)
        elif target.is_file():
            if target.suffix.lower() != ".pdf":
                raise ValueError(f"选择的文件不是 PDF：{target.name}")
            add(target)
        else:
            raise ValueError(f"无法处理该路径：{target}")
    return found


def unique_path(target: Path) -> Path:
    """重名时追加序号，不覆盖已有文件。"""
    if not target.exists():
        return target
    index = 2
    while True:
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def render_file(path: Path, dpi: int = DEFAULT_DPI) -> dict:
    """把一个 PDF 的每一页渲染成 JPEG base64，并记录页面点尺寸。"""
    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # 加密、损坏的文件都会在这里失败
        raise RuntimeError(f"无法打开 PDF：{path.name}（{exc}）") from exc
    pages = []
    try:
        if doc.page_count == 0:
            raise RuntimeError(f"PDF 没有页面：{path.name}")
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            raw = pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
            pages.append({
                "image": base64.b64encode(raw).decode("ascii"),
                "width": round(page.rect.width, 2),
                "height": round(page.rect.height, 2),
            })
    finally:
        doc.close()
    return {"path": path, "name": path.name, "pages": pages}


def _esc(text: str) -> str:
    return html.escape(str(text), quote=True)


CB_CSS = """
/* 批注页沿用 diffpdf 的排版与灯箱，这里只补四处：每页一张图撑满、保存结果条、提示行间距 */
.shots.one{grid-template-columns:1fr}
.saved{display:none;margin:0 0 20px;padding:10px 14px;border:1px solid #e8eaef;
 border-left:3px solid #1a8b4a;border-radius:6px;background:#f7fdf9;font-size:12.5px;color:#4e5969}
.saved.on{display:block}
.saved .st{color:#3d4249;font-weight:600;margin-right:10px}
.saved .sp{margin-right:14px;white-space:nowrap;color:#0b57c2;text-decoration:none}
.saved .sp:hover{text-decoration:underline}
.sumsub{margin:-14px 0 22px}
"""

# 批注页面自己的保存动作：把灯箱里的批注交给服务端写回 PDF。
# 这段必须在 LIGHTBOX 之前执行：灯箱启动时读取 window.LB_* 覆盖默认文案与保存方式。
CB_SCRIPT = r"""<script>
(function () {
  var META = window.CP_META || {};
  var api = META.api || '/m/commentpdf/api/save';
  var busy = false;

  function toast(msg, hold) {
    var el = document.querySelector('.toast');
    if (!el) { return; }
    el.textContent = msg;
    el.classList.add('on');
    clearTimeout(toast.t);
    toast.t = setTimeout(function () { el.classList.remove('on'); }, hold || 2400);
  }

  // 每页用灯箱同一套绘制函数重绘成透明 PNG，后端整页贴图，保证与网页所见一致
  function snapshot(img, list) {
    var wPt = parseFloat(img.getAttribute('data-w'));
    var hPt = parseFloat(img.getAttribute('data-h'));
    if (!(wPt > 0) || !(hPt > 0)) { return ''; }
    var W = Math.min(3600, Math.max(1, Math.round(wPt * 300 / 72)));
    var H = Math.max(1, Math.round(W * hPt / wPt));
    return window.LB_SNAPSHOT(list, W, H);
  }

  // 灯箱按图片 id 存批注，这里换算成 {文件序号: {页码: "data:image/png;base64,…"}} 交给后端
  function collect(items) {
    var byFile = {}, out = [];
    Array.prototype.forEach.call(document.querySelectorAll('img.zm'), function (img) {
      var list = items[img.id];
      if (!list || !list.length) { return; }
      var file = parseInt(img.getAttribute('data-f'), 10);
      var page = parseInt(img.getAttribute('data-p'), 10);
      if (file !== file || page !== page) { return; }
      try {
        var png = snapshot(img, list);
        if (png) { (byFile[file] = byFile[file] || {})[page] = png; }
      } catch (err) {
        // 单页导出失败就跳过该页，其余页照常保存
        if (window.console) { console.warn('导出第 ' + (page + 1) + ' 页批注失败', err); }
      }
    });
    Object.keys(byFile).forEach(function (file) {
      out.push({ index: Number(file), pages: byFile[file] });
    });
    return out;
  }

  function fileNames(data) {
    return (data.files || []).map(function (file) { return file.name; }).join('、');
  }

  function renderSaved(data) {
    var box = document.querySelector('.saved');
    if (!box) { return; }
    box.replaceChildren();
    var title = document.createElement('span');
    title.className = 'st';
    title.textContent = '已保存';
    box.appendChild(title);
    (data.files || []).forEach(function (file) {
      var link = document.createElement('a');
      link.className = 'sp';
      link.href = file.url;
      link.target = '_blank';
      link.rel = 'noopener';
      link.title = '下载批注后的 PDF';
      link.textContent = file.name;
      box.appendChild(link);
    });
    if (data.open_folder_token) {
      var folder = document.createElement('a');
      folder.className = 'sp';
      folder.href = '#';
      folder.textContent = '打开文件夹';
      folder.addEventListener('click', function (e) {
        e.preventDefault();
        fetch('/api/open-folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: data.open_folder_token })
        });
      });
      box.appendChild(folder);
    }
    box.classList.add('on');
  }

  window.LB_FAB = '保存为 PDF';
  window.LB_EXPORT_TIP = '把批注写回 PDF';
  window.LB_HINT = '点击放大；灯箱内滚轮缩放，← → 换页，↑ ↓ 换文件，Enter 批注，'
    + '双击文字改字，Ctrl+C / Ctrl+V 复制粘贴批注，Shift 画正圆/正方/直线，Esc / X 关闭';
  // 报告地址带随机令牌，草稿改用固定的报告名，重新生成同名页面后还能接着批注
  window.LB_DRAFT_KEY = 'commentpdf.annos.v1:' + (META.draft || META.title || '');

  window.LB_SAVE = function (items) {
    if (busy) { return Promise.resolve(false); }
    if (location.protocol === 'file:') {
      toast('请从功能页打开这个批注页面，保存才有效');
      return Promise.resolve(false);
    }
    var files = collect(items);
    if (!files.length) {
      toast('还没有可保存的批注');
      return Promise.resolve(false);
    }
    busy = true;
    toast('正在生成 PDF…', 60000);
    return fetch(api, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: META.token, files: files })
    }).then(function (resp) {
      return resp.text().then(function (text) {
        var data = null;
        try { data = JSON.parse(text); } catch (err) { data = null; }
        if (!data) { throw new Error('保存失败：服务返回了非 JSON 内容（HTTP ' + resp.status + '）'); }
        if (!resp.ok || !data.ok) { throw new Error(data.error || ('保存失败：HTTP ' + resp.status)); }
        return data;
      });
    }).then(function (data) {
      busy = false;
      renderSaved(data);
      toast('已保存 ' + fileNames(data));
      return true;
    }).catch(function (err) {
      busy = false;
      toast(err && err.message ? err.message : '保存失败');
      return false;
    });
  };
})();
</script>"""


def _page_markup(file_index: int, page_index: int, page: dict,
                 name: str, grouped: bool) -> str:
    """一页一张图：结构与 diffpdf 的 .shot 一致，灯箱脚本才能正常接管。"""
    number = page_index + 1
    width, height = page["width"], page["height"]
    label = f"{_esc(name)} · 第 {number} 页" if grouped else f"第 {number} 页"
    return (
        "<div class='pg'>"
        f"<div class='pgh'><span>p.{number}</span>"
        f"<span class='sz'>{width:.0f}×{height:.0f} pt</span></div>"
        "<div class='shots one'><figure class='shot'><div class='shotbox'>"
        f"<img class='zm' id='ia-f{file_index}-pg{page_index}' data-gal='f{file_index}' "
        f"data-f='{file_index}' data-p='{page_index}' "
        f"data-w='{width:.0f}' data-h='{height:.0f}' loading='lazy' alt='' "
        f"src='data:image/jpeg;base64,{page['image']}'>"
        "<canvas class='thanno' aria-hidden='true'></canvas><i class='badge'></i></div>"
        f"<figcaption>{label}</figcaption>"
        "</figure></div></div>"
    )


def build_report(entries: list[dict], dest: Path, token: str = "",
                 title: str = "PDF 批注") -> Path:
    """生成自包含的批注 HTML。版面与灯箱沿用 diffpdf，只是每页只有一张图。"""
    blocks = []
    meta_files = []
    total = 0
    for file_index, entry in enumerate(entries):
        pages = entry["pages"]
        total += len(pages)
        meta_files.append({
            "name": entry["name"],
            "pages": [{"width": p["width"], "height": p["height"]} for p in pages],
        })
        if len(entries) > 1:      # 单文件时顶部已有文件名，不再重复一行
            blocks.append(
                f"<div class='fhead'><span class='fl'><b>{_esc(entry['name'])}</b></span></div>"
            )
        for page_index, page in enumerate(pages):
            blocks.append(_page_markup(file_index, page_index, page,
                                       entry["name"], len(entries) > 1))

    if len(entries) == 1:
        head_left = _esc(str(Path(entries[0]["path"]).parent))
        head_right = f"<b>{_esc(entries[0]['name'])}</b>"
    else:
        head_left = f"{len(entries)} 个文件"
        head_right = f"共 {total} 页"

    meta = {
        "token": token,
        "title": title,
        "draft": dest.name,
        "api": "/m/commentpdf/api/save",
        "files": meta_files,
    }
    meta_text = json.dumps(meta, ensure_ascii=False).replace("</", "<\\/")

    document = f"""<!doctype html>
<html lang='zh-CN'><head><meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'>
<title>{_esc(title)}</title><style>{CSS}{CB_CSS}</style></head><body><div class='deck'>
<div class='files'><span class='dir'>{head_left}</span><span class='to'>·</span>
<span class='fl'>{head_right}</span></div>
<div class='sum'>共 <b>{total}</b> 页 · <b>{len(entries)}</b> 个文件</div>
<div class='sumsub'>点击图片进入灯箱批注；批注后点右下角「保存为 PDF」，生成 原名_annotated.pdf</div>
<div class='saved'></div>
{"".join(blocks)}
</div>
<script>window.CP_META = {meta_text};</script>
{CB_SCRIPT}
{LIGHTBOX}
</body></html>
"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(document, encoding="utf-8")
    return dest


def _page_count(path: Path) -> int:
    """先数页数，避免把超大文件整体渲染后才发现超限。"""
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise RuntimeError(f"无法打开 PDF：{path.name}（{exc}）") from exc
    try:
        return doc.page_count
    finally:
        doc.close()


def generate(paths: Sequence[Path], out: Optional[Path] = None,
             dpi: int = DEFAULT_DPI) -> tuple[Path, list[dict], str]:
    """渲染并生成批注页；返回（HTML 路径，文件信息，批注令牌）。"""
    pdfs = collect_pdfs(paths)
    if len(pdfs) > MAX_FILES:
        raise ValueError(f"一次最多处理 {MAX_FILES} 个 PDF，当前有 {len(pdfs)} 个。")

    entries = []
    total = 0
    for path in pdfs:
        count = _page_count(path)
        if count == 0:
            raise ValueError(f"PDF 没有页面：{path.name}")
        if total + count > MAX_PAGES:
            raise ValueError(
                f"一次最多渲染 {MAX_PAGES} 页，当前文件合计已超过；请减少文件或分次处理。"
            )
        entry = render_file(path, dpi)
        total += len(entry["pages"])
        entries.append(entry)

    token = uuid.uuid4().hex
    if out is not None:
        dest = Path(out).expanduser()
        if dest.is_dir() or dest.suffix == "":
            dest = dest / _default_name(pdfs)
    elif len(pdfs) == 1:
        dest = pdfs[0].with_name(f"批注_{pdfs[0].stem}.html")
    else:
        dest = pdfs[0].parent / _default_name(pdfs)
    dest = unique_path(dest)

    title = "PDF 批注 · " + ("、".join(p.name for p in pdfs[:2]) + (" 等" if len(pdfs) > 2 else ""))
    return build_report(entries, dest, token, title), entries, token


def _default_name(pdfs: Sequence[Path]) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if len(pdfs) == 1:
        return f"批注_{pdfs[0].stem}_{stamp}.html"
    return f"批注_{pdfs[0].parent.name}_{len(pdfs)}个_{stamp}.html"


# ---------------------------------------------------------------------------
# 把批注写回 PDF
# ---------------------------------------------------------------------------

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def annotate_pdf(src: Path, dest: Path, pages: dict) -> int:
    """把 {页码: PNG 字节} 整页盖到 src 上另存为 dest，返回批注过的页数。"""
    try:
        doc = pymupdf.open(src)
    except Exception as exc:
        raise RuntimeError(f"无法打开 PDF：{src.name}（{exc}）") from exc
    drawn = 0
    try:
        for raw_page, image in pages.items():
            try:
                index = int(raw_page)
            except (TypeError, ValueError):
                continue
            if not 0 <= index < doc.page_count:
                continue
            data = bytes(image) if isinstance(image, (bytes, bytearray)) else b""
            if not data.startswith(PNG_MAGIC):
                continue
            page = doc[index]
            page.insert_image(page.rect, stream=data, overlay=True)
            drawn += 1
        if drawn == 0:
            raise ValueError("没有可写入的批注。")
        doc.save(str(dest), garbage=1, deflate=True)
    finally:
        doc.close()
    return drawn


def _show_version(value: bool) -> None:
    if value:
        print(f"commentpdf {__version__}")
        raise typer.Exit()


app = typer.Typer(add_completion=False, help="把 PDF 生成可批注的 HTML 页面。")


@app.command(no_args_is_help=True)
def cli(
    paths: list[Path] = typer.Argument(..., help="PDF 文件或文件夹，可多个"),
    dpi: int = typer.Option(DEFAULT_DPI, "-d", "--dpi", min=60, max=200,
                            help="页面渲染精度，默认 110"),
    out: Optional[Path] = typer.Option(None, "-o", "--out", help="输出 HTML 或所在目录"),
    version: bool = typer.Option(False, "-v", "--version", is_eager=True,
                                 callback=_show_version, help="显示版本号并退出"),
) -> None:
    """生成批注页面；批注后从网页保存为 <原名>_annotated.pdf。"""
    try:
        report, entries, _ = generate(paths, out, dpi)
    except (ValueError, RuntimeError) as exc:
        print(f"错误：{exc}")
        raise typer.Exit(code=2)
    pages = sum(len(entry["pages"]) for entry in entries)
    print(f"已生成批注页面：{report}")
    print(f"文件 {len(entries)} 个，共 {pages} 页")
    print("提示：在工具集的“PDF 批注”功能页打开该页面，才能把批注保存成 PDF。")


if __name__ == "__main__":
    app()
