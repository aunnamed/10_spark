import base64
from pathlib import Path
from typing import Annotated

import pymupdf
import typer

app = typer.Typer(add_completion=False, help="Convert each page of a PDF file to PNG.")


def pdf_to_png(pdf_path: Path, dpi: int = 72) -> list[Path]:
    """Render each page of the PDF as PNG next to the source file."""
    outputs = []
    with pymupdf.open(pdf_path) as doc:
        for page_num, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi)
            output_path = pdf_path.parent / f"{pdf_path.stem}_page{page_num}.png"
            pix.save(output_path)
            outputs.append(output_path)
            typer.echo(f"Saved: {output_path}")
    return outputs


def render_pdf(data: bytes, dpi: int) -> list[dict]:
    """Render PDF bytes into base64-encoded PNG page records (for programmatic use)."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except pymupdf.FileDataError as exc:
        raise ValueError("Not a valid PDF file.") from exc
    pages = []
    with doc:
        for page_num, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi)
            pages.append(
                {
                    "page": page_num,
                    "width": pix.width,
                    "height": pix.height,
                    "data": base64.b64encode(pix.tobytes("png")).decode("ascii"),
                }
            )
    return pages


@app.command()
def main(
    pdf_file: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            readable=True,
            help="Path to the PDF file.",
        ),
    ],
    dpi: Annotated[
        int,
        typer.Option("--dpi", min=1, help="Output resolution in DPI (default: 300)."),
    ] = 300,
) -> None:
    pdf_to_png(pdf_file, dpi=dpi)


if __name__ == "__main__":
    app()
