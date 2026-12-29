"""Make the example files for the document upload page (all content is invented).

    uv run --with python-docx --with python-pptx --with openpyxl --with matplotlib --with reportlab \
        python scripts/make_sample_documents.py

One file per format, and in each one a fact that is only in a picture, a chart or
a table. So a good answer proves that the picture was really read.
"""
import io
import pathlib

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.shared import Cm
from matplotlib.patches import Circle, Polygon, Rectangle
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Cm as SlideCm
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "sample-documents"


def picture(draw, size=(6, 3.6)) -> io.BytesIO:
    fig, ax = plt.subplots(figsize=size, dpi=170)
    draw(ax)
    out = io.BytesIO()
    fig.savefig(out, format="png", bbox_inches="tight")
    plt.close(fig)
    out.seek(0)
    return out


def lamp(ax):
    """The order of the screws and the bulb limit are only in this drawing."""
    ax.add_patch(Rectangle((2.2, 0), 3, .35, color="#2f4be0"))
    ax.add_patch(Rectangle((3.6, .35), .2, 3.2, color="#5b6478"))
    ax.add_patch(Polygon([(2.6, 3.4), (4.8, 3.4), (4.2, 4.6), (3.2, 4.6)], color="#f58235"))
    ax.add_patch(Circle((3.7, 3.3), .22, color="#ffe08a", ec="#5b6478"))
    for x, y, tx, text in ((5.2, .15, 6.2, "1  Base: 3 short screws (M4)"), (3.8, 1.9, 6.2, "2  Pole: turn clockwise until it clicks"),
                           (4.6, 4, 6.2, "3  Shade: push down on the ring"), (3.9, 3.2, 6.2, "4  Bulb: E27, max. 40 W")):
        ax.annotate(text, (x, y), (tx, y), va="center", fontsize=10, arrowprops={"arrowstyle": "-", "color": "#5b6478"})
    ax.set_xlim(1.5, 12)
    ax.set_ylim(-.2, 5)
    ax.axis("off")


def delivery(ax):
    """The numbers are only in this chart."""
    bars = ax.bar(["Standard", "Express", "Large furniture"], [4, 1, 9], color=["#2f4be0", "#f58235", "#5b6478"])
    ax.bar_label(bars, fmt="%d days")
    ax.set_title("Average delivery time, December 2026")
    ax.set_ylabel("Working days")
    ax.set_ylim(0, 11)


def foot(ax):
    ax.plot([1, 6], [1, 1], color="#5b6478", lw=3)
    ax.annotate("", (6, 2), (1, 2), arrowprops={"arrowstyle": "<->", "color": "#2f4be0", "lw": 2})
    ax.text(3.5, 2.2, "Measure from heel to longest toe, in the evening", ha="center")
    ax.text(3.5, .4, "Between two sizes? Take the larger one.", ha="center", color="#a34a10")
    ax.set_xlim(0, 7)
    ax.set_ylim(0, 3)
    ax.axis("off")


def poster(ax):
    ax.add_patch(Rectangle((0, 0), 10, 6, color="#2f4be0"))
    ax.text(5, 4.6, "SPRING SERVICE WEEK", color="white", fontsize=22, weight="bold", ha="center")
    ax.text(5, 3.3, "Free sharpening for every kitchen knife", color="white", fontsize=14, ha="center")
    ax.text(5, 2.3, "8 to 14 March 2027, all stores", color="#ffd9bf", fontsize=14, ha="center")
    ax.text(5, 1, "Bring your order number. Two knives per person.", color="white", fontsize=11, ha="center")
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6)
    ax.axis("off")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    style = getSampleStyleSheet()
    SimpleDocTemplate(str(OUT / "lamp-guide.pdf"), pagesize=A4, title="Aurora floor lamp guide").build([
        Paragraph("Aurora floor lamp guide", style["Title"]), Paragraph("Before you start", style["Heading1"]),
        Paragraph("Check that the box holds a base, a pole, a shade and a bag of screws. Building the lamp takes about "
                  "15 minutes. You need a cross-head screwdriver.", style["BodyText"]), Spacer(1, 12),
        Paragraph("Cleaning", style["Heading1"]),
        Paragraph("Pull the plug first. Wipe the shade with a dry cloth. Never use water on the shade.", style["BodyText"]),
        PageBreak(), Paragraph("Putting it together", style["Heading1"]),
        Paragraph("Follow the four numbers in the drawing.", style["BodyText"]), Spacer(1, 12),
        Image(picture(lamp), width=460, height=230)])

    doc = Document()
    doc.add_heading("Shoe size guide", 0)
    doc.add_heading("Sizes", 1)
    doc.add_paragraph("Our running shoes run small. Compare your foot length with this table.")
    table = doc.add_table(rows=1, cols=4, style="Light Grid Accent 1")
    for cell, text in zip(table.rows[0].cells, ("Foot length", "EU", "UK", "US"), strict=True):
        cell.text = text
    for row in (("24.5 cm", "39", "6", "7"), ("25.5 cm", "40.5", "7", "8"), ("26.5 cm", "42", "8", "9"), ("27.5 cm", "43.5", "9", "10")):
        for cell, text in zip(table.add_row().cells, row, strict=True):
            cell.text = text
    doc.add_heading("How to measure", 1)
    doc.add_picture(picture(foot, (6, 2.6)), width=Cm(14))
    doc.save(OUT / "shoe-size-guide.docx")

    slides = Presentation()
    first = slides.slides.add_slide(slides.slide_layouts[1])
    first.shapes.title.text = "Holiday delivery 2026"
    first.placeholders[1].text = "Last order day for delivery before 24 December: 18 December\nExpress: 21 December, 12:00"
    second = slides.slides.add_slide(slides.slide_layouts[5])
    second.shapes.title.text = "How long it takes"
    second.shapes.add_picture(picture(delivery), SlideCm(3), SlideCm(4.5), width=SlideCm(18))
    slides.save(OUT / "holiday-delivery.pptx")

    book = Workbook()
    sheet = book.active
    sheet.title = "Spare parts"
    for row in (("Part", "Fits", "Price", "In stock"), ("Lamp shade, orange", "Aurora floor lamp", "$18.50", "yes"),
                ("Kettle lid", "Tea Kettle 1.5 l", "$7.90", "yes"), ("Skateboard wheel set", "all skateboards", "$24.00", "no, back in February 2027")):
        sheet.append(row)
    book.save(OUT / "spare-parts.xlsx")
    (OUT / "service-week-poster.png").write_bytes(picture(poster, (8, 4.8)).getvalue())
    print("\n".join(f"{p.name}  {p.stat().st_size // 1024} KB" for p in sorted(OUT.iterdir())))


if __name__ == "__main__":
    main()
