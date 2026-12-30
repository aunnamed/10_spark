"""尺寸链计算：读取 CSV 尺寸公差，计算极值法与概率法结果，按需生成 HTML 报告。"""

from __future__ import annotations

import csv
import html
import json
import math
import os
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer

HEADERS = ("名义值", "上偏差", "下偏差", "传递系数")
ENCODINGS = ("utf-8-sig", "gbk", "gb18030", "utf-8", "big5")

MODULE_DIR = Path(__file__).resolve().parent


def _read_asset(name: str) -> str:
    """读取模块目录下的报告模板资源；生成时整段内联，报告仍可单独拷走。"""
    return (MODULE_DIR / name).read_text(encoding="utf-8")


# 报告骨架与曲线绘制脚本
REPORT_TEMPLATE = _read_asset("report.html")
CHART_SCRIPT = _read_asset("chart.js")


def _number(value, label: str, where: str) -> float:
    text = str(value).strip()
    if not text:
        raise ValueError(f"{where}：{label}不能为空。")
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f"{where}：{label}不是有效数字：{text}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{where}：{label}必须是有限数字：{text}")
    return number


def _validate(nominal: float, upper: float, lower: float, coef: float, where: str) -> None:
    if upper < lower:
        raise ValueError(f"{where}：上偏差不能小于下偏差。")
    if coef == 0:
        raise ValueError(f"{where}：传递系数不能为 0。")


def _normalise_one(item: dict, where: str) -> dict:
    if not isinstance(item, dict):
        raise ValueError(f"{where}：尺寸数据格式不正确。")
    values = {"name": str(item.get("name") or "").strip()}
    for key, label in (
        ("nominal", "名义值"),
        ("upper", "上偏差"),
        ("lower", "下偏差"),
        ("coef", "传递系数"),
    ):
        if key not in item:
            raise ValueError(f"{where}：缺少{label}。")
        values[key] = _number(item[key], label, where)
    _validate(values["nominal"], values["upper"], values["lower"], values["coef"], where)
    return values


def normalise_rows(rows) -> list[dict]:
    """统一校验页面或 CSV 传入的尺寸数据。"""
    if not isinstance(rows, (list, tuple)):
        raise ValueError("尺寸数据格式不正确。")
    if not rows:
        raise ValueError("请至少添加一个尺寸。")
    return [
        _normalise_one(item, f"第 {index} 个尺寸")
        for index, item in enumerate(rows, start=1)
    ]


def load_csv(path: Path) -> list[dict]:
    """读取尺寸链 CSV；第一行必须是固定表头。"""
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f"文件不存在：{path}")
    if path.suffix.lower() != ".csv":
        raise ValueError("仅支持 .csv 文件。")

    rows = None
    for encoding in ENCODINGS:
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                rows = list(csv.reader(handle))
            break
        except UnicodeDecodeError:
            continue
    if rows is None:
        raise ValueError(f"无法识别 CSV 编码，请另存为 UTF-8 或 GBK：{path}")
    if not rows:
        raise ValueError(f"CSV 文件为空：{path}")

    header = [str(cell).strip() for cell in rows[0]]
    if len(header) < len(HEADERS) or tuple(header[: len(HEADERS)]) != HEADERS:
        raise ValueError("CSV 表头必须是：名义值，上偏差，下偏差，传递系数。")
    if any(cell for cell in header[len(HEADERS):]):
        raise ValueError("CSV 表头只能有 4 列：名义值，上偏差，下偏差，传递系数。")

    result = []
    for line, row in enumerate(rows[1:], start=2):
        values = [str(cell).strip() for cell in row]
        if not any(values):
            continue
        if len(values) < len(HEADERS):
            raise ValueError(f"第 {line} 行：列数不足，需要 4 列。")
        if any(cell for cell in values[len(HEADERS):]):
            raise ValueError(f"第 {line} 行：只能有 4 列尺寸数据。")
        item = {
            "nominal": _number(values[0], "名义值", f"第 {line} 行"),
            "upper": _number(values[1], "上偏差", f"第 {line} 行"),
            "lower": _number(values[2], "下偏差", f"第 {line} 行"),
            "coef": _number(values[3], "传递系数", f"第 {line} 行"),
        }
        _validate(item["nominal"], item["upper"], item["lower"], item["coef"], f"第 {line} 行")
        result.append(item)
    if not result:
        raise ValueError("CSV 中没有尺寸数据。")
    return result


def _contribution(dim: dict, index) -> dict:
    """计算单个尺寸对封闭环的极值贡献。"""
    nominal = dim["nominal"]
    upper = dim["upper"]
    lower = dim["lower"]
    coef = dim["coef"]
    mid = (upper + lower) / 2
    edge_a = coef * (nominal + lower)
    edge_b = coef * (nominal + upper)
    return {
        "index": index,
        "name": dim["name"],
        "nominal": nominal,
        "upper": upper,
        "lower": lower,
        "coef": coef,
        "type": "增环" if coef > 0 else "减环",
        "mean": coef * (nominal + mid),
        "min": min(edge_a, edge_b),
        "max": max(edge_a, edge_b),
    }


def _snap(value: float, scale: float) -> float:
    """把浮点残差归零：合并环有正有负时，精确结果可能残留 1e-16 量级的噪声。"""
    return 0.0 if abs(value) < 1e-12 * max(1.0, scale) else value


def calculate(rows) -> dict:
    """计算极值法平均/最大/最小与 RSS 均值、σ、±3σ 上下限。"""
    dimensions = normalise_rows(rows)
    items = []
    means = []
    minimums = []
    maximums = []
    squares = []
    for index, dim in enumerate(dimensions, start=1):
        item = _contribution(dim, index)
        items.append(item)
        means.append(item["mean"])
        minimums.append(item["min"])
        maximums.append(item["max"])
        squares.append((dim["coef"] * (dim["upper"] - dim["lower"]) / 6) ** 2)

    # fsum 先做精确求和，再按量级把 1e-16 级的残差清成 0，避免页面显示 -2.22e-16
    mean = math.fsum(means)
    minimum = math.fsum(minimums)
    maximum = math.fsum(maximums)
    sigma = math.sqrt(math.fsum(squares))
    scale = max(abs(mean), abs(minimum), abs(maximum))
    return {
        "count": len(dimensions),
        "items": items,
        "total": {
            "mean": _snap(mean, scale),
            "min": _snap(minimum, scale),
            "max": _snap(maximum, scale),
            "rss_sigma": sigma,
            "rss_min": _snap(mean - 3 * sigma, scale),
            "rss_max": _snap(mean + 3 * sigma, scale),
        },
    }


def chart_data(result: dict) -> dict:
    """曲线绘制所需的标量；采样与悬停计算由前端完成。"""
    total = result["total"]
    mean = total["mean"]
    sigma = total["rss_sigma"]
    span = 5 * sigma if sigma > 0 else 0.0
    return {
        "mean": mean,
        "sigma": sigma,
        "x_min": mean - span,
        "x_max": mean + span,
        "rss_low": total["rss_min"],
        "rss_high": total["rss_max"],
    }


def _fmt(value: float) -> str:
    if value == 0:
        return "0"
    text = f"{value:.6g}"
    if "e" in text or "E" in text:
        mantissa, exponent = text.lower().split("e")
        return f"{mantissa}e{int(exponent)}"
    return text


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


def build_html(result: dict) -> str:
    """生成单文件 HTML 报告：顶部固定曲线与极值摘要，下方为尺寸表。"""
    total = result["total"]
    items = result["items"]
    rows = []
    for item in items:
        type_class = "type-add" if item["coef"] > 0 else "type-sub"
        rows.append(
            "<tr>"
            f"<td>{item['index']}</td>"
            f"<td>{html.escape(item['name'])}</td>"
            f"<td>{_fmt(item['nominal'])}</td>"
            f"<td>{_fmt(item['upper'])}</td>"
            f"<td>{_fmt(item['lower'])}</td>"
            f"<td>{_fmt(item['coef'])}</td>"
            f'<td class="{type_class}">{html.escape(item["type"])}</td>'
            f"<td>{_fmt(item['mean'])}</td>"
            f"<td>{_fmt(item['max'])}</td>"
            f"<td>{_fmt(item['min'])}</td>"
            "</tr>"
        )
    chart = json.dumps(chart_data(result), ensure_ascii=False)
    # __ROWS__ 最后替换：尺寸名由用户填写，避免其中的文字被当成占位符
    return (REPORT_TEMPLATE
            .replace("__COUNT__", str(result["count"]))
            .replace("__MEAN__", _fmt(total["mean"]))
            .replace("__MAX__", _fmt(total["max"]))
            .replace("__MIN__", _fmt(total["min"]))
            .replace("__CHART_SCRIPT__", CHART_SCRIPT)
            .replace("__CHART_DATA__", chart)
            .replace("__ROWS__", "".join(rows)))


def write_template(target: Path) -> Path:
    """生成只有表头的空 CSV，供用户填写后作为输入。"""
    target = Path(target).expanduser()
    if target.suffix == "":
        target = target.with_suffix(".csv")
    elif target.suffix.lower() != ".csv":
        raise ValueError(f"模板文件必须是 .csv：{target}")
    if not target.parent.is_dir():
        raise ValueError(f"保存目录不存在：{target.parent}")
    target = unique_path(target)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerow(HEADERS)
    return target


_SHIFT_VK = 0x10


def _shift_pressed() -> bool:
    """读取 Enter 按下瞬间的 Shift 状态；拿不到键盘信息时按未按下处理。"""
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetAsyncKeyState(_SHIFT_VK) & 0x8000)
    except Exception:
        return False


def _read_line_keys(prompt: str) -> tuple[str, bool]:
    """在 Windows 控制台逐字符读一行，返回 (内容, 是否 Shift+Enter)。"""
    import msvcrt

    typer.echo(prompt, nl=False)
    chars: list[str] = []
    while True:
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            shifted = _shift_pressed()
            typer.echo()
            return "".join(chars), shifted
        if ch == "\x08":
            if chars:
                chars.pop()
                typer.echo("\b \b", nl=False)
            continue
        if ch == "\x1a":
            typer.echo()
            return "".join(chars), True
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()  # 功能键的第二个字节，丢弃
            continue
        chars.append(ch)
        typer.echo(ch, nl=False)


def _read_line_stream(prompt: str) -> tuple[str, bool]:
    """非原生控制台（管道、mintty）退回逐行读取，空行或输入结束表示结束。"""
    try:
        line = input(prompt)
    except EOFError:
        typer.echo()
        return "", True
    return line, not line.strip()


def parse_input_row(text: str, where: str) -> dict:
    """把一行“名义值,上偏差,下偏差,传递系数”解析成尺寸数据。"""
    values = [cell.strip() for cell in text.replace("，", ",").split(",")]
    if len(values) != len(HEADERS):
        raise ValueError(f"{where}：需要 4 列，用逗号分隔（名义值,上偏差,下偏差,传递系数）。")
    item = {
        "nominal": _number(values[0], "名义值", where),
        "upper": _number(values[1], "上偏差", where),
        "lower": _number(values[2], "下偏差", where),
        "coef": _number(values[3], "传递系数", where),
    }
    _validate(item["nominal"], item["upper"], item["lower"], item["coef"], where)
    return item


def read_rows_from_terminal() -> list[dict]:
    """无 CSV 输入时逐行采集尺寸：回车完成一行，Shift+Enter 完成全部输入。"""
    native = (
        os.name == "nt"
        and sys.stdin is not None
        and sys.stdin.isatty()
        and "MSYSTEM" not in os.environ
    )
    reader = _read_line_keys if native else _read_line_stream
    typer.echo(",".join(HEADERS))
    typer.echo("每行一个尺寸，回车完成一行；Shift+Enter 结束输入。" if native else "每行一个尺寸，空行结束输入。")
    rows: list[dict] = []
    while True:
        try:
            text, done = reader(f"[{len(rows) + 1}] ")
        except OSError as exc:
            raise ValueError("当前终端不支持逐行输入，请在 Windows 终端中运行。") from exc
        if text.strip():
            try:
                rows.append(parse_input_row(text, f"第 {len(rows) + 1} 行"))
            except ValueError as exc:
                typer.echo(f"[error] {exc}", err=True)
        if done:
            break
    if not rows:
        raise ValueError("没有输入尺寸数据。")
    return rows


def echo_result(result: dict) -> None:
    """在命令行输出极值法与概率法结果。"""
    total = result["total"]
    typer.echo(f"尺寸数量：{result['count']}")
    typer.echo(
        "极值法："
        f"平均 {_fmt(total['mean'])}，最大 {_fmt(total['max'])}，最小 {_fmt(total['min'])}"
    )
    typer.echo(
        "概率法："
        f"均值 {_fmt(total['mean'])}，σ {_fmt(total['rss_sigma'])}，"
        f"±3σ [{_fmt(total['rss_min'])}, {_fmt(total['rss_max'])}]"
    )


app = typer.Typer(add_completion=False, help="尺寸链计算：极值法与概率法（RSS）。")


@app.command()
def run(
    csv_file: Annotated[
        Optional[Path],
        typer.Argument(help="尺寸链 CSV，表头：名义值,上偏差,下偏差,传递系数；省略则从命令行输入"),
    ] = None,
    report: Annotated[
        Optional[Path],
        typer.Option("-o", "--report", help="HTML 报告输出路径；不指定则只输出计算结果"),
    ] = None,
    make_csv: Annotated[
        Optional[Path],
        typer.Option("-f", "--make-csv", help="生成带表头的空 CSV 模板并退出"),
    ] = None,
) -> None:
    if make_csv is not None:
        try:
            template = write_template(make_csv)
        except Exception as exc:
            typer.echo(f"[error] {exc}", err=True)
            raise typer.Exit(code=2)
        typer.echo(f"已生成 CSV 模板：{template.resolve()}")
        return

    try:
        rows = load_csv(csv_file) if csv_file is not None else read_rows_from_terminal()
        result = calculate(rows)
        target = None
        if report is not None:
            target = unique_path(report.expanduser())
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(build_html(result), encoding="utf-8")
    except Exception as exc:
        typer.echo(f"[error] {exc}", err=True)
        raise typer.Exit(code=2)

    echo_result(result)
    if target is not None:
        typer.echo(f"报告：{target.resolve()}")


def main(argv=None) -> int:
    """程序化入口：按命令行方式解析 argv 并执行，返回退出码。"""
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        app(args, prog_name="tolcal.py")
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
