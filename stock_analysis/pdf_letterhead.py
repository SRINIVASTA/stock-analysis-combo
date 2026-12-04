import os
import re
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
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


def _current_ist_timestamp():
    """Formats current IST timestamp identically to '04 Dec 2026, 04:44 PM IST'."""
    return datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")


def _build_letterhead_table(hdr, styles):
    """Builds the exact edge-aligned TANAKALA AI SOLUTIONS Page 1 letterhead."""
    gen_str = _current_ist_timestamp()

    left_html = (
        f"<font size='13.5' color='#0f2537'><b>{_clean_text(hdr['company_name'])}</b></font><br/>"
        f"<font size='8.5' color='#334155'>{_clean_text(hdr['tagline'])}</font><br/>"
        f"<font size='8' color='#0f2537'><b>{_clean_text(hdr['founder_name'])}</b> | "
        f"<font color='#475569'><i>{_clean_text(hdr['founder_title'])}</i></font></font><br/>"
        f"<font size='8' color='#475569'>{_clean_text(hdr['address'])}</font>"
    )
    right_html = (
        f"<para align='right'>"
        f"<font size='8' color='#0f2537'>{_clean_text(hdr['username'])}</font><br/>"
        f"<font size='8' color='#0f2537'>{_clean_text(hdr['phone'])}</font><br/>"
        f"<font size='7.5' color='#475569'>Generated: {_clean_text(gen_str)}</font>"
        f"</para>"
    )

    logo_path = _resolve_asset(os.path.join("assets", "logo.png"))
    qr_path = _resolve_asset(os.path.join("assets", "qr.png"))

    # Total usable page width = 612 - 36 - 36 = 540pt
    row = []
    widths = []

    if logo_path:
        row.append(RLImage(logo_path, width=50, height=50))
        widths.append(56)

    qr_w = 56 if qr_path else 0
    logo_w = 56 if logo_path else 0
    rem_w = 540 - logo_w - qr_w
    left_w = int(rem_w * 0.60)
    right_w = rem_w - left_w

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
        widths.append(qr_w)

    lh_tbl = Table([row], colWidths=widths)
    style_cmds = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (0, -1), 0),     # Flush left edge
        ('RIGHTPADDING', (-1, 0), (-1, -1), 0),   # Flush right edge
        ('LINEBELOW', (0, 0), (-1, -1), 0.8, colors.HexColor('#cbd5e1')),
    ]
    if qr_path:
        style_cmds.append(('ALIGN', (-1, 0), (-1, -1), 'RIGHT'))

    lh_tbl.setStyle(TableStyle(style_cmds))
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
            canvas.line(36, h - 31, w - 36, h - 31)

        # Running Footer on All Pages
        footer_y = 40
        canvas.setStrokeColor(colors.HexColor('#cbd5e1'))
        canvas.setLineWidth(0.6)
        canvas.line(36, footer_y + 11, w - 36, footer_y + 11)

        canvas.setFont('Helvetica-Bold', 8)
        canvas.setFillColor(colors.HexColor('#0f2537'))
        canvas.drawString(36, footer_y, _clean_text(f"{ftr['company_name']} — {ftr['founder_name']}"))

        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(colors.HexColor('#334155'))
        canvas.drawString(36, footer_y - 10, _clean_text(ftr['services']))

        contact_line = f"{hdr['username']} | {hdr['phone']} | {ftr['location']}"
        canvas.drawString(36, footer_y - 20, _clean_text(contact_line))

        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor('#334155'))
        canvas.drawRightString(w - 36, footer_y - 10, f"Page {doc.page}")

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
        _build_letterhead_table(hdr, styles),
        Spacer(1, 10),
    ] + list(story_elements)

    decorator = _make_page_decorator(hdr, ftr)
    doc.build(full_story, onFirstPage=decorator, onLaterPages=decorator)
    buf.seek(0)
    return buf.getvalue()
