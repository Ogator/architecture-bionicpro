from datetime import date
from io import BytesIO
from threading import Lock

from app.reports import ReportRow
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
FONT = "DejaVuSans"
FONT_BOLD = "DejaVuSans-Bold"
pdf_build_lock = Lock()


def register_report_fonts() -> None:
    registerFont(TTFont(FONT, f"{FONT_DIR}/DejaVuSans.ttf"))
    registerFont(TTFont(FONT_BOLD, f"{FONT_DIR}/DejaVuSans-Bold.ttf"))


def render_pdf(first_day: date, last_day: date, rows: list[ReportRow]) -> bytes:
    title = "Отчёт о работе протеза"
    title_style = ParagraphStyle(
        "ReportTitle", fontName=FONT_BOLD, fontSize=20, leading=24
    )
    text_style = ParagraphStyle(
        "ReportText",
        fontName=FONT,
        fontSize=11,
        leading=15,
        spaceBefore=8,
        spaceAfter=12,
    )
    period = first_day.isoformat()
    if first_day != last_day:
        period += f" — {last_day.isoformat()}"
    story = [
        Paragraph(title, title_style),
        Paragraph(f"Период (UTC): {period}", text_style),
    ]

    if rows:
        data = [
            [
                "День UTC",
                "Тип протеза",
                "Группа мышц",
                "Сигналов",
                "Сумма длит.",
                "Ср. частота",
                "Ср. амплитуда",
            ]
        ]
        data.extend(
            [
                row.day.isoformat(),
                row.prosthesis_type,
                row.muscle_group,
                str(row.signal_count),
                str(row.total_signal_duration),
                f"{row.avg_signal_frequency:.2f}",
                f"{row.avg_signal_amplitude:.2f}",
            ]
            for row in rows
        )
        table = LongTable(data, [86, 101, 163, 72, 90, 90, 110], repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), FONT),
                    ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#143C59")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F0F6FA")],
                    ),
                    ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(table)
    else:
        story.append(
            Paragraph("За этот период сигналы не зарегистрированы.", text_style)
        )

    output = BytesIO()
    # ReportLab использует общие объекты TTFont для всех отчётов процесса.
    with pdf_build_lock:
        SimpleDocTemplate(
            output, pagesize=landscape(A4), title=title, leftMargin=36, rightMargin=36
        ).build(story)
    return output.getvalue()
