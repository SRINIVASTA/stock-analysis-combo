import os
import re
from io import BytesIO
import streamlit as st
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


def _clean_text(text):
    """Replaces non-Latin1 currency glyphs with readable ASCII equivalents and strips markdown."""
    s = str(text)
    s = s.replace('₹', 'INR ').replace('€', 'EUR ').replace('£', 'GBP ').replace('¥', 'JPY ')
    s = re.sub(r'\*\*|\*', '', s)
    return s.encode('latin-1', 'ignore').decode('latin-1').strip()


def _resolve_asset(rel_path):
    """Finds asset whether app is run from repo root or stock_analysis/ subfolder."""
    if os.path.exists(rel_path):
        return rel_path
    parent_rel = os.path.join("..", rel_path)
    if os.path.exists(parent_rel):
        return parent_rel
    return None


def _build_letterhead_table(hdr, generated_time, styles):
    """Builds the Page 1 letterhead with logo, details, and QR code from st.secrets['header']."""
    left_html = (
        f"<font size='13' color='#0f2537'><b>{_clean_text(hdr['company_name'])}</b></font><br/>"
        f"<font size='8.5' color='#334155'>{_clean_text(hdr['tagline'])}</font><br/>"
        f"<font size='8' color='#0f2537'><b>{_clean_text(hdr['founder_name'])}</b> | "
        f"<i>{_clean_text(hdr['founder_title'])}</i></font><br/>"
        f"<font size='8' color='#475569'>{_clean_text(hdr['address'])}</font>"
    )
    right_html = (
        f"<para align='right'>"
        f"<font size='8' color='#0f2537'><b>Email:</b> {_clean_text(hdr['username'])}</font><br/>"
        f"<font size='8' color='#0f2537'><b>Phone:</b> {_clean_text(hdr['phone'])}</font><br/>"
        f"<font size='7.5' color='#475569'>Generated: {_clean_text(generated_time)}</font>"
        f"</para>"
    )

    logo_path = _resolve_asset(os.path.join("assets", "logo.png"))
    qr_path = _resolve_asset(os.path.join("assets", "qr.png"))

    row = []
    widths = []

    if logo_path:
        row.append(RLImage(logo_path, width=46, height=46))
        widths.append(54)

    text_w = 540 - (54 if logo_path else 0) - (62 if qr_path else 0)
    left_w = int(text_w * 0.60)
    right_w = text_w - left_w

    row.extend([Paragraph(left_html, styles['Normal']), Paragraph(right_html, styles['Normal'])])
    widths.extend([left_w, right_w])

    if qr_path:
        qr_cell = [
            RLImage(qr_path, width=44, height=44),
            Paragraph(
                f"<para align='center'><font size='6' color='#334155'>{_clean_text(hdr['qr_label'])}</font></para>",
                styles['Normal']
            ),
        ]
        row.append(qr_cell)
        widths.append(62)

    lh_tbl = Table([row], colWidths=widths)
    lh_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LINEBELOW', (0, 0), (-1, -1), 1.5, colors.HexColor('#0f2537')),
    ]))
    return lh_tbl


def _make_page_decorator(hdr, ftr):
    """Draws running header on Pages 2+ and branded footer on every page."""
    def _draw_header_footer(canvas, doc):
        canvas.saveState()
        w, h = letter

        # Running Header on Pages 2+
        if doc.page > 1:
            canvas.setFont('Helvetica-Bold', 8.5)
            canvas.setFillColor(colors.HexColor('#0f2537'))
            canvas.drawString(36, h - 26, _clean_text(hdr['company_name']))
            canvas.setStrokeColor(colors.HexColor('#cbd5e1'))
            canvas.setLineWidth(0.6)
            canvas.line(36, h - 30, w - 36, h - 30)

        # Running Footer on All Pages
        footer_y = 42
        canvas.setStrokeColor(colors.HexColor('#cbd5e1'))
        canvas.setLineWidth(0.6)
        canvas.line(36, footer_y + 10, w - 36, footer_y + 10)

        canvas.setFont('Helvetica-Bold', 8)
        canvas.setFillColor(colors.HexColor('#0f2537'))
        canvas.drawString(36, footer_y, _clean_text(f"{ftr['company_name']} — {ftr['founder_name']}"))

        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(colors.HexColor('#334155'))
        canvas.drawString(36, footer_y - 10, _clean_text(ftr['services']))

        contact_line = f"{hdr['username']} | {hdr['phone']} | {ftr['location']}"
        canvas.drawString(36, footer_y - 20, _clean_text(contact_line))

        canvas.setFont('Helvetica', 8)
        canvas.drawRightString(w - 36, footer_y - 6, f"Page {doc.page}")

        canvas.restoreState()

    return _draw_header_footer


def build_branded_pdf(story_elements, generated_time="", pagesize=letter):
    """Wraps any ReportLab story with st.secrets['header'] and st.secrets['footer']."""
    hdr = st.secrets["header"]
    ftr = st.secrets["footer"]
    styles = getSampleStyleSheet()
    buf = BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        rightMargin=36,
        leftMargin=36,
        topMargin=42,
        bottomMargin=58,
    )

    full_story = [
        _build_letterhead_table(hdr, generated_time, styles),
        Spacer(1, 10),
    ] + list(story_elements)

    decorator = _make_page_decorator(hdr, ftr)
    doc.build(full_story, onFirstPage=decorator, onLaterPages=decorator)
    buf.seek(0)
    return buf.getvalue()
