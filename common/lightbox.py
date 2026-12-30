"""报告页共享前端：样式与灯箱（含批注引擎）。

样式、灯箱标记与脚本分别是本目录下的 lightbox.css / lightbox.html / lightbox.js，
报告生成时整段内联进 HTML —— 报告仍是可以单独拷走的单文件，不依赖本目录。

页面若需要不同的文案或保存方式，在引入 LIGHTBOX 之前设置 window.LB_* ：
LB_FAB / LB_EXPORT_TIP / LB_HINT / LB_DRAFT_KEY / LB_SAVE（说明见 lightbox.js 开头）。
"""

from __future__ import annotations

from pathlib import Path

_DIR = Path(__file__).resolve().parent


def _read(name: str) -> str:
    """按 UTF-8 原样读取同目录的前端资源。"""
    return (_DIR / name).read_text(encoding="utf-8")


# 报告页统一样式：diffpdf 与 commentpdf 共用
CSS = _read("lightbox.css")

# 灯箱标记与其脚本拼成一段可直接插进报告末尾的 HTML
LIGHTBOX = _read("lightbox.html") + "<script>\n" + _read("lightbox.js") + "</script>\n"
