import os
import re
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Spacer, Flowable
from reportlab.lib import colors


def _clean_text(text):
    """Preserves em-dash and bullet separators while replacing non-Latin1 currency glyphs."""
    s = str(text)
    s = (
        s.replace('₹', 'INR ')
         .replace('€', 'EUR ')
         .replace('£', 'GBP ')
         .replace('¥', 'JPY ')
         .replace('—', '-')
         .replace('–', '-')
         .replace('•', '\x95')
    )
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


class _LetterheadCanvasBlock(Flowable):
    """Matches the exact TANAKALA AI SOLUTIONS Page 1 letterhead from your Nifty50 PDF."""
    def __init__(self, hdr, width=540, height=70):
        super().__init__()
        self.hdr = hdr
        self.width = width
        self.height = height

    def _draw_pin_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor('#0f2537'))
        c.circle(x + 3.2, y + 5.0, 2.6, stroke=0, fill=1)
        p = c.beginPath()
        p.moveTo(x + 0.8, y + 4.0)
        p.lineTo(x + 3.2, y + 0.2)
        p.lineTo(x + 5.6, y + 4.0)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.circle(x + 3.2, y + 5.0, 1.0, stroke=0, fill=1)
        c.restoreState()

    def _draw_mail_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor('#0f2537'))
        c.roundRect(x, y + 0.8, 7.8, 5.4, 0.8, stroke=0, fill=1)
        c.setStrokeColor(colors.white)
        c.setLineWidth(0.75)
        p = c.beginPath()
        p.moveTo(x + 0.5, y + 5.8)
        p.lineTo(x + 3.9, y + 3.2)
        p.lineTo(x + 7.3, y + 5.8)
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()

    def _draw_phone_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor('#0f2537'))
        c.circle(x + 3.9, y + 3.6, 3.7, stroke=0, fill=1)
        c.setStrokeColor(colors.white)
        c.setLineWidth(1.0)
        c.arc(x + 1.9, y + 1.6, x + 5.9, y + 5.6, 110, 140)
        c.restoreState()

    def draw(self):
        c = self.canv
        c.saveState()

        logo_path = _resolve_asset(os.path.join("assets", "logo.png"))
        qr_path = _resolve_asset(os.path.join("assets", "qr.png"))

        left_x = 0
        if logo_path:
            box_size = 54
            box_y = 12
            # Draw crisp dark-navy rounded border around T-logo matching nifty*.pdf
            c.setStrokeColor(colors.HexColor('#0f2537'))
            c.setLineWidth(0.85)
            c.roundRect(0.4, box_y, box_size, box_size, 3, stroke=1, fill=0)
            c.drawImage(
                logo_path,
                3.4,
                box_y + 3,
                width=box_size - 6,
                height=box_size - 6,
                preserveAspectRatio=True,
                mask='auto',
            )
            left_x = 64

        # Left Block: Company Name, Tagline, Founder | Title, Pin + Address
        c.setFont('Helvetica-Bold', 15.5)
        c.setFillColor(colors.HexColor('#0f2537'))
        c.drawString(left_x, 53, _clean_text(self.hdr['company_name']))

        c.setFont('Helvetica', 8.8)
        c.setFillColor(colors.HexColor('#334155'))
        c.drawString(left_x, 41, _clean_text(self.hdr['tagline']))

        founder_str = _clean_text(self.hdr['founder_name'])
        title_str = f" | {_clean_text(self.hdr['founder_title'])}"
        c.setFont('Helvetica-Bold', 8.2)
        c.setFillColor(colors.HexColor('#0f2537'))
        c.drawString(left_x, 29, founder_str)
        fw = c.stringWidth(founder_str, 'Helvetica-Bold', 8.2)
        c.setFont('Helvetica-Oblique', 8.2)
        c.setFillColor(colors.HexColor('#475569'))
        c.drawString(left_x + fw, 29, title_str)

        self._draw_pin_icon(c, left_x, 16.5)
        c.setFont('Helvetica', 8.2)
        c.setFillColor(colors.HexColor('#475569'))
        c.drawString(left_x + 10, 17.5, _clean_text(self.hdr['address']))

        # Right Block: QR Code + Contact Info
        right_edge = self.width
        if qr_path:
            qr_size = 46
            qr_x = self.width - qr_size
            c.drawImage(qr_path, qr_x, 19, width=qr_size, height=qr_size, preserveAspectRatio=True, mask='auto')
            c.setFont('Helvetica', 6.0)
            c.setFillColor(colors.HexColor('#334155'))
            c.drawCentredString(qr_x + (qr_size / 2.0), 11.5, _clean_text(self.hdr['qr_label']))
            right_edge = qr_x - 10

        email_str = _clean_text(self.hdr['username'])
        c.setFont('Helvetica', 8.0)
        c.setFillColor(colors.HexColor('#0f2537'))
        ew = c.stringWidth(email_str, 'Helvetica', 8.0)
        c.drawRightString(right_edge, 53, email_str)
        self._draw_mail_icon(c, right_edge - ew - 11, 52)

        phone_str = _clean_text(self.hdr['phone'])
        pw = c.stringWidth(phone_str, 'Helvetica', 8.0)
        c.drawRightString(right_edge, 41.5, phone_str)
        self._draw_phone_icon(c, right_edge - pw - 11, 40.5)

        gen_str = f"Generated: {_current_ist_timestamp()}"
        c.setFont('Helvetica', 7.8)
        c.setFillColor(colors.HexColor('#475569'))
        c.drawRightString(right_edge, 30, _clean_text(gen_str))

        # Solid Dark-Navy Bottom Divider Line matching nifty*.pdf
        c.setStrokeColor(colors.HexColor('#0f2537'))
        c.setLineWidth(1.4)
        c.line(0, 3, self.width, 3)

        c.restoreState()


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
            canvas.setLineWidth(0.75)
            canvas.line(36, h - 31, w - 36, h - 31)

        # Running Footer on All Pages
        footer_y = 40
        canvas.setStrokeColor(colors.HexColor('#cbd5e1'))
        canvas.setLineWidth(0.75)
        canvas.line(36, footer_y + 11, w - 36, footer_y + 11)

        canvas.setFont('Helvetica-Bold', 8.2)
        canvas.setFillColor(colors.HexColor('#0f2537'))
        canvas.drawString(36, footer_y, _clean_text(f"{ftr['company_name']} — {ftr['founder_name']}"))

        canvas.setFont('Helvetica', 7.6)
        canvas.setFillColor(colors.HexColor('#334155'))
        canvas.drawString(36, footer_y - 10.5, _clean_text(ftr['services']))

        contact_line = f"{hdr['username']} | {hdr['phone']} | {ftr['location']}"
        canvas.drawString(36, footer_y - 21, _clean_text(contact_line))

        canvas.setFont('Helvetica', 8.2)
        canvas.setFillColor(colors.HexColor('#334155'))
        canvas.drawRightString(w - 36, footer_y - 10.5, f"Page {doc.page}")

        canvas.restoreState()

    return _draw_header_footer


def build_branded_pdf(story_elements, generated_time="", pagesize=letter):
    """Wraps any ReportLab story with st.secrets['header'] and st.secrets['footer']."""
    hdr = st.secrets["header"]
    ftr = st.secrets["footer"]
    buf = BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        rightMargin=36,
        leftMargin=36,
        topMargin=32,
        bottomMargin=58,
    )

    full_story = [
        _LetterheadCanvasBlock(hdr, width=540, height=70),
        Spacer(1, 10),
    ] + list(story_elements)

    decorator = _make_page_decorator(hdr, ftr)
    doc.build(full_story, onFirstPage=decorator, onLaterPages=decorator)
    buf.seek(0)
    return buf.getvalue()
