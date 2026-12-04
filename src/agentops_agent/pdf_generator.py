"""Dynamic publication-grade PDF report generator for Real Estate & Market Research."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


class NumberedCanvas(canvas.Canvas):
    """Two-pass canvas to dynamically compute and draw 'Page X of Y' on all pages."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []

    def showPage(self) -> None:  # noqa: N802
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_header_footer(num_pages)
            super().showPage()
        super().save()

    def draw_header_footer(self, page_count: int) -> None:
        self.saveState()
        page_w, page_h = letter

        # Running header (pages 2+)
        if self._pageNumber > 1:
            self.setFont("Helvetica-Bold", 8)
            self.setFillColor(colors.HexColor("#4A5568"))
            self.drawString(54, page_h - 36, "CAIRO REAL ESTATE MARKET RESEARCH REPORT")
            self.setFont("Helvetica", 8)
            self.drawRightString(page_w - 54, page_h - 36, "KIWI RESEARCH INTELLIGENCE")

            self.setStrokeColor(colors.HexColor("#CBD5E0"))
            self.setLineWidth(0.5)
            self.line(54, page_h - 42, page_w - 54, page_h - 42)

        # Running footer (all pages)
        self.setStrokeColor(colors.HexColor("#E2E8F0"))
        self.setLineWidth(0.5)
        self.line(54, 45, page_w - 54, 45)

        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#718096"))
        self.drawString(54, 32, "Confidential — Prepared for Investment & Market Decision Making")
        page_str = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(page_w - 54, 32, page_str)

        self.restoreState()


class RealEstatePDFBuilder:
    """Builds structured, professional PDF reports for Cairo real estate market research."""

    PRIMARY_COLOR = colors.HexColor("#1A365D")  # Deep Navy
    SECONDARY_COLOR = colors.HexColor("#B7791F")  # Egyptian Gold / Ochre
    ACCENT_COLOR = colors.HexColor("#2B6CB0")  # Royal Slate Blue
    DARK_TEXT = colors.HexColor("#2D3748")  # Charcoal
    LIGHT_BG = colors.HexColor("#F7FAFC")  # Crisp Off-White
    BORDER_COLOR = colors.HexColor("#E2E8F0")

    def __init__(self, output_path: str | Path) -> None:
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.styles = getSampleStyleSheet()
        self._init_custom_styles()

    def _init_custom_styles(self) -> None:
        # Title & Subtitles
        self.styles.add(
            ParagraphStyle(
                name="ReportTitle",
                fontName="Helvetica-Bold",
                fontSize=24,
                leading=28,
                textColor=self.PRIMARY_COLOR,
                spaceAfter=6,
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="ReportSubtitle",
                fontName="Helvetica",
                fontSize=12,
                leading=16,
                textColor=self.SECONDARY_COLOR,
                spaceAfter=14,
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="MetaText",
                fontName="Helvetica",
                fontSize=9,
                leading=13,
                textColor=colors.HexColor("#718096"),
            )
        )
        # Headings
        self.styles.add(
            ParagraphStyle(
                name="SectionH1",
                fontName="Helvetica-Bold",
                fontSize=15,
                leading=19,
                textColor=self.PRIMARY_COLOR,
                spaceBefore=14,
                spaceAfter=6,
                keepWithNext=True,
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="SectionH2",
                fontName="Helvetica-Bold",
                fontSize=12,
                leading=16,
                textColor=self.ACCENT_COLOR,
                spaceBefore=10,
                spaceAfter=4,
                keepWithNext=True,
            )
        )
        # Body text
        self.styles["Normal"].textColor = self.DARK_TEXT
        self.styles["Normal"].fontSize = 9.5
        self.styles["Normal"].leading = 14
        self.styles["Normal"].spaceAfter = 6

        self.styles.add(
            ParagraphStyle(
                name="BulletItem",
                parent=self.styles["Normal"],
                leftIndent=15,
                firstLineIndent=-10,
                spaceAfter=3,
            )
        )
        # Callout text
        self.styles.add(
            ParagraphStyle(
                name="CalloutText",
                fontName="Helvetica",
                fontSize=9.5,
                leading=14,
                textColor=colors.HexColor("#1A202C"),
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="CalloutTitle",
                fontName="Helvetica-Bold",
                fontSize=10.5,
                leading=14,
                textColor=self.PRIMARY_COLOR,
                spaceAfter=4,
            )
        )
        # Table cells
        self.styles.add(
            ParagraphStyle(
                name="TableHeader",
                fontName="Helvetica-Bold",
                fontSize=8.5,
                leading=11,
                textColor=colors.white,
                alignment=1,  # Centered
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="TableCell",
                fontName="Helvetica",
                fontSize=8,
                leading=11,
                textColor=self.DARK_TEXT,
            )
        )
        self.styles.add(
            ParagraphStyle(
                name="TableCellBold",
                fontName="Helvetica-Bold",
                fontSize=8,
                leading=11,
                textColor=self.PRIMARY_COLOR,
            )
        )

    def _build_callout_box(
        self,
        title: str,
        text: str,
        box_type: str = "info",
        usable_width: float = 504,
    ) -> Table:
        type_colors = {
            "info": (colors.HexColor("#EBF8FF"), colors.HexColor("#3182CE")),
            "verdict": (colors.HexColor("#F0FFF4"), colors.HexColor("#38A169")),
            "warning": (colors.HexColor("#FFFAF0"), colors.HexColor("#DD6B20")),
            "gold": (colors.HexColor("#FFFFF0"), colors.HexColor("#D69E2E")),
        }
        bg_col, border_col = type_colors.get(box_type, type_colors["info"])

        content = [
            Paragraph(f"<b>{title.upper()}</b>", self.styles["CalloutTitle"]),
            Paragraph(text, self.styles["CalloutText"]),
        ]
        box_table = Table([[content]], colWidths=[usable_width])
        box_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), bg_col),
                    ("BOX", (0, 0), (-1, -1), 1.5, border_col),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        return box_table

    def _build_metrics_grid(self, metrics: list[dict[str, str]], usable_width: float = 504) -> Table:
        """Render a horizontal cards grid with key real estate figures."""
        if not metrics:
            return Table([[]])

        cols = len(metrics)
        col_w = usable_width / cols

        cells = []
        for m in metrics:
            label = m.get("label", "Metric")
            val = m.get("value", "-")
            note = m.get("note", "")

            cell_content = [
                Paragraph(
                    f"<font size=8 color='#718096'><b>{label.upper()}</b></font>",
                    self.styles["Normal"],
                ),
                Spacer(1, 2),
                Paragraph(
                    f"<font size=13 color='#1A365D'><b>{val}</b></font>",
                    self.styles["Normal"],
                ),
            ]
            if note:
                cell_content.extend(
                    [
                        Spacer(1, 2),
                        Paragraph(
                            f"<font size=7.5 color='#A0AEC0'>{note}</font>",
                            self.styles["Normal"],
                        ),
                    ]
                )
            cells.append(cell_content)

        grid = Table([cells], colWidths=[col_w] * cols)
        grid.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFC")),
                    ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E0")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ]
            )
        )
        return grid

    def _build_data_table(
        self,
        headers: list[str],
        rows: list[list[Any]],
        col_widths: list[float] | None = None,
        usable_width: float = 504,
    ) -> Table:
        """Format a clean tabular comparison with alternating rows."""
        num_cols = len(headers)
        if not col_widths:
            w = usable_width / num_cols
            col_widths = [w] * num_cols

        header_row = [Paragraph(str(h), self.styles["TableHeader"]) for h in headers]
        data_rows = []
        for r_idx, row in enumerate(rows):
            formatted_row = []
            for c_idx, cell in enumerate(row):
                style = self.styles["TableCellBold"] if c_idx == 0 else self.styles["TableCell"]
                formatted_row.append(Paragraph(str(cell), style))
            data_rows.append(formatted_row)

        table = Table([header_row, *data_rows], colWidths=col_widths, repeatRows=1)
        t_style = [
            ("BACKGROUND", (0, 0), (-1, 0), self.PRIMARY_COLOR),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
        ]
        # Alternating row colors
        for i in range(1, len(data_rows) + 1):
            bg = colors.HexColor("#F7FAFC") if i % 2 == 1 else colors.white
            t_style.append(("BACKGROUND", (0, i), (-1, i), bg))

        table.setStyle(TableStyle(t_style))
        return table

    def generate(self, data: dict[str, Any]) -> dict[str, Any]:
        """Generate a complete PDF document based on structured research data.

        data schema:
          - title: str
          - subtitle: str (optional)
          - location: str (e.g. 'New Cairo, Egypt')
          - prepared_for: str (optional)
          - date: str (optional, defaults to today)
          - executive_summary: str
          - metrics: list[dict(label, value, note)]
          - sections: list[dict(title, subsections, text, bullets, callout, table)]
          - recommendations: list[str] (optional)
          - sources: list[dict(title, url)] or list[str] (optional)
        """
        doc = SimpleDocTemplate(
            str(self.output_path),
            pagesize=letter,
            leftMargin=54,
            rightMargin=54,
            topMargin=54,
            bottomMargin=54,
        )

        usable_w = letter[0] - 108  # 504 pt
        story: list[Any] = []

        # 1. Header / Cover Banner
        title = data.get("title", "Cairo Real Estate Market Analysis")
        subtitle = data.get(
            "subtitle", "Strategic Property Valuation, Developer Benchmarking & Investment Outlook"
        )
        location = data.get("location", "Cairo & East/West Suburbs, Egypt")
        prep_date = data.get("date", datetime.date.today().strftime("%B %d, %Y"))
        prep_for = data.get("prepared_for", "Real Estate Investor / Stakeholder")

        story.append(Paragraph(title, self.styles["ReportTitle"]))
        story.append(Paragraph(subtitle, self.styles["ReportSubtitle"]))

        meta_line = (
            f"<b>Target Region:</b> {location} &nbsp;|&nbsp; "
            f"<b>Date:</b> {prep_date} &nbsp;|&nbsp; "
            f"<b>Prepared for:</b> {prep_for}"
        )
        story.append(Paragraph(meta_line, self.styles["MetaText"]))
        story.append(Spacer(1, 8))
        story.append(
            HRFlowable(
                width="100%",
                thickness=1.5,
                color=self.PRIMARY_COLOR,
                spaceBefore=2,
                spaceAfter=12,
            )
        )

        # 2. Executive Summary
        exec_sum = data.get("executive_summary")
        if exec_sum:
            story.append(
                self._build_callout_box(
                    "Executive Summary & Strategic Brief",
                    exec_sum,
                    box_type="gold",
                    usable_width=usable_w,
                )
            )
            story.append(Spacer(1, 12))

        # 3. Key Metrics Highlight Grid
        metrics = data.get("metrics")
        if metrics:
            story.append(self._build_metrics_grid(metrics, usable_width=usable_w))
            story.append(Spacer(1, 14))

        # 4. Body Sections
        sections = data.get("sections", [])
        for sec in sections:
            sec_title = sec.get("title", "Market Analysis")
            story.append(Paragraph(sec_title, self.styles["SectionH1"]))
            story.append(
                HRFlowable(
                    width="100%",
                    thickness=0.5,
                    color=self.SECONDARY_COLOR,
                    spaceBefore=1,
                    spaceAfter=8,
                )
            )

            # Text content
            sec_text = sec.get("text")
            if sec_text:
                if isinstance(sec_text, list):
                    for p in sec_text:
                        story.append(Paragraph(p, self.styles["Normal"]))
                else:
                    paragraphs = sec_text.split("\n\n")
                    for p in paragraphs:
                        clean_p = p.strip()
                        if clean_p:
                            story.append(Paragraph(clean_p, self.styles["Normal"]))

            # Table (if any)
            tbl_data = sec.get("table")
            if tbl_data and isinstance(tbl_data, dict):
                headers = tbl_data.get("headers", [])
                rows = tbl_data.get("rows", [])
                widths = tbl_data.get("col_widths")
                if headers and rows:
                    story.append(Spacer(1, 4))
                    story.append(
                        self._build_data_table(
                            headers, rows, col_widths=widths, usable_width=usable_w
                        )
                    )
                    story.append(Spacer(1, 8))

            # Bullets (if any)
            bullets = sec.get("bullets", [])
            if bullets:
                for b in bullets:
                    story.append(Paragraph(f"• &nbsp; {b}", self.styles["BulletItem"]))
                story.append(Spacer(1, 6))

            # Callout (if any)
            callout = sec.get("callout")
            if callout and isinstance(callout, dict):
                c_title = callout.get("title", "Key Takeaway")
                c_text = callout.get("text", "")
                c_type = callout.get("type", "info")
                story.append(Spacer(1, 4))
                story.append(
                    self._build_callout_box(
                        c_title, c_text, box_type=c_type, usable_width=usable_w
                    )
                )
                story.append(Spacer(1, 8))

            story.append(Spacer(1, 8))

        # 5. Recommendations / Investment Verdict
        recs = data.get("recommendations", [])
        if recs:
            story.append(Paragraph("Investment Verdict & Recommendations", self.styles["SectionH1"]))
            story.append(
                HRFlowable(
                    width="100%",
                    thickness=0.5,
                    color=self.SECONDARY_COLOR,
                    spaceBefore=1,
                    spaceAfter=8,
                )
            )
            rec_body = "<br/><br/>".join([f"<b>{i+1}.</b> {r}" for i, r in enumerate(recs)])
            story.append(
                self._build_callout_box(
                    "Actionable Recommendations",
                    rec_body,
                    box_type="verdict",
                    usable_width=usable_w,
                )
            )
            story.append(Spacer(1, 12))

        # 6. Sources & References
        sources = data.get("sources", [])
        if sources:
            story.append(Paragraph("Market Sources & Grounding", self.styles["SectionH2"]))
            for s in sources:
                if isinstance(s, dict):
                    title_s = s.get("title", "Source")
                    url_s = s.get("url", "")
                    story.append(
                        Paragraph(
                            f"• &nbsp; <b>{title_s}</b>: <font color='#2B6CB0'>{url_s}</font>",
                            self.styles["BulletItem"],
                        )
                    )
                else:
                    story.append(Paragraph(f"• &nbsp; {s}", self.styles["BulletItem"]))
            story.append(Spacer(1, 8))

        # Build document with NumberedCanvas
        doc.build(story, canvasmaker=NumberedCanvas)

        size_kb = round(self.output_path.stat().st_size / 1024, 2)
        return {
            "path": str(self.output_path),
            "size_kb": size_kb,
            "title": title,
            "status": "success",
        }
