from datetime import datetime
import io
import os
import re
from zoneinfo import ZoneInfo
from PIL import Image, ImageChops
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, portrait
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, SimpleDocTemplate, Spacer
import streamlit as st


IST_TZ = ZoneInfo("Asia/Kolkata")


def _get_letterhead_config() -> dict:
    """Retrieve header/footer details directly from st.secrets."""
    header = st.secrets["header"]
    footer = st.secrets["footer"]

    username = header["username"]
    phone = header["phone"]
    footer_location = footer["location"]

    return {
        "header_company": header["company_name"],
        "header_tagline": header["tagline"],
        "founder_name": header["founder_name"],
        "founder_title": header["founder_title"],
        "header_address": header["address"],
        "username": username,
        "phone": phone,
        "qr_label": header["qr_label"],
        "footer_company": footer["company_name"],
        "footer_founder": footer["founder_name"],
        "footer_services": footer["services"],
        "footer_contact": f"{username} | {phone} | {footer_location}",
    }


def _register_unicode_fonts() -> tuple[str, str]:
    """Locate and register DejaVuSans on Linux (Streamlit Cloud) or Windows/Mac."""
    candidate_dirs = [
        "/usr/share/fonts/truetype/dejavu",           # Debian/Ubuntu (Streamlit Cloud)
        "/usr/share/fonts/dejavu",                    # Fedora/RHEL
        "C:/Windows/Fonts",                           # Windows fallback
        "/Library/Fonts",                             # macOS fallback
    ]

    for font_dir in candidate_dirs:
        regular_path = os.path.join(font_dir, "DejaVuSans.ttf")
        bold_path = os.path.join(font_dir, "DejaVuSans-Bold.ttf")
        if os.path.exists(regular_path) and os.path.exists(bold_path):
            pdfmetrics.registerFont(TTFont("DejaVuSans", regular_path))
            pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", bold_path))
            pdfmetrics.registerFontFamily(
                "DejaVuSans",
                normal="DejaVuSans",
                bold="DejaVuSans-Bold",
            )
            return "DejaVuSans", "DejaVuSans-Bold"

    return "Helvetica", "Helvetica-Bold"


REGULAR_FONT, BOLD_FONT = _register_unicode_fonts()

# Resolve project root directory (one level up from stock_analysis/)
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO_PATH = os.path.join(ROOT_DIR, "assets", "logo.png")
QR_PATH = os.path.join(ROOT_DIR, "assets", "qr.png")

REGULAR_FONT, BOLD_FONT = _register_unicode_fonts()

# Resolve project root directory (one level up from stock_analysis/)
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO_PATH = os.path.join(ROOT_DIR, "assets", "logo.png")
QR_PATH = os.path.join(ROOT_DIR, "assets", "qr.png")

# 👇👇👇 PASTE YOUR NEW CODE RIGHT HERE 👇👇👇
FONTS_DIR = os.path.join(ROOT_DIR, "assets", "fonts")

LANGUAGE_FONTS = {
    "en": ("DejaVuSans", "DejaVuSans-Bold", None, None),
    "hi": ("NotoDevanagari", "NotoDevanagari-Bold", "NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Bold.ttf"),
    "te": ("NotoTelugu", "NotoTelugu-Bold", "NotoSansTelugu-Regular.ttf", "NotoSansTelugu-Bold.ttf"),
}

def get_fonts_for_language(lang_code: str) -> tuple[str, str]:
    """Register and return (regular_font, bold_font) for the chosen language."""
    if lang_code not in LANGUAGE_FONTS or lang_code == "en":
        return REGULAR_FONT, BOLD_FONT

    reg_name, bold_name, reg_file, bold_file = LANGUAGE_FONTS[lang_code]
    if reg_name not in pdfmetrics.getRegisteredFontNames():
        reg_path = os.path.join(FONTS_DIR, reg_file)
        bold_path = os.path.join(FONTS_DIR, bold_file)
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            pdfmetrics.registerFont(TTFont(reg_name, reg_path))
            pdfmetrics.registerFont(TTFont(bold_name, bold_path))
            pdfmetrics.registerFontFamily(reg_name, normal=reg_name, bold=bold_name)
        else:
            return REGULAR_FONT, BOLD_FONT
    return reg_name, bold_name
# 👆👆👆 END OF NEW CODE 👆👆👆




def _get_cropped_logo(logo_path: str) -> ImageReader | None:
    """Auto-trim transparent and white borders so the T-logo fills 100% of its box."""
    if not os.path.exists(logo_path):
        return None
    img = Image.open(logo_path).convert("RGBA")
    white_bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    flat = Image.alpha_composite(white_bg, img).convert("RGB")
    diff = ImageChops.difference(flat, Image.new("RGB", img.size, (255, 255, 255)))
    bbox = diff.getbbox()
    if bbox:
        img = img.crop(bbox)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)

CROPPED_LOGO = _get_cropped_logo(LOGO_PATH)


def _clean_text(text) -> str:
    """Strip markdown markers while preserving Unicode symbols."""
    s = re.sub(r"\*\*|\*", "", str(text))
    if REGULAR_FONT == "Helvetica":
        s = s.replace("₹", "INR ").replace("—", "-").replace("–", "-")
        return s.encode("cp1252", "ignore").decode("cp1252").strip()
    return s.strip()


class _Page1LetterheadBlock(Flowable):
    """Draws the Page 1 TANAKALA AI SOLUTIONS letterhead matching nifty*.pdf pixel-for-pixel."""
    def __init__(self, cfg: dict, generated_at_ist: str, width: float = 540, height: float = 66):
        super().__init__()
        self.cfg = cfg
        self.generated_at_ist = generated_at_ist
        self.width = width
        self.height = height

    def _draw_pin_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor("#1A2B4C"))
        c.circle(x + 3.2, y + 4.8, 2.5, stroke=0, fill=1)
        p = c.beginPath()
        p.moveTo(x + 0.8, y + 3.8)
        p.lineTo(x + 3.2, y + 0.2)
        p.lineTo(x + 5.6, y + 3.8)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.circle(x + 3.2, y + 4.8, 1.0, stroke=0, fill=1)
        c.restoreState()

    def _draw_mail_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor("#1A2B4C"))
        c.roundRect(x, y + 0.8, 7.6, 5.2, 0.8, stroke=0, fill=1)
        c.setStrokeColor(colors.white)
        c.setLineWidth(0.75)
        p = c.beginPath()
        p.moveTo(x + 0.5, y + 5.6)
        p.lineTo(x + 3.8, y + 3.1)
        p.lineTo(x + 7.1, y + 5.6)
        c.drawPath(p, stroke=1, fill=0)
        c.restoreState()

    def _draw_phone_icon(self, c, x, y):
        c.saveState()
        c.setFillColor(colors.HexColor("#1A2B4C"))
        c.circle(x + 3.8, y + 3.5, 3.6, stroke=0, fill=1)
        c.setStrokeColor(colors.white)
        c.setLineWidth(1.0)
        c.arc(x + 1.8, y + 1.5, x + 5.8, y + 5.5, 110, 140)
        c.restoreState()

    def draw(self):
        c = self.canv
        c.saveState()

        left_x = 0
        top_y = 50
        text_start_x = left_x

        if CROPPED_LOGO is not None:
            logo_height = 46
            orig_w, orig_h = CROPPED_LOGO.getSize()
            logo_width = logo_height * (orig_w / orig_h)
            c.drawImage(
                CROPPED_LOGO,
                left_x,
                14.5,
                width=logo_width,
                height=logo_height,
                preserveAspectRatio=True,
                mask="auto",
            )
            text_start_x = left_x + logo_width + 10

        # Left Block: Company, Tagline, Founder | Title, Pin + Address
        c.setFont(BOLD_FONT, 14)
        c.setFillColor(colors.HexColor("#1A2B4C"))
        c.drawString(text_start_x, top_y, _clean_text(self.cfg["header_company"]))

        c.setFont(REGULAR_FONT, 8.5)
        c.setFillColor(colors.HexColor("#4A5568"))
        c.drawString(text_start_x, top_y - 12.5, _clean_text(self.cfg["header_tagline"]))

        founder_str = _clean_text(self.cfg["founder_name"])
        title_str = f" | {_clean_text(self.cfg['founder_title'])}"
        c.setFont(BOLD_FONT, 8)
        c.setFillColor(colors.HexColor("#1A2B4C"))
        c.drawString(text_start_x, top_y - 24, founder_str)
        fw = c.stringWidth(founder_str, BOLD_FONT, 8)
        c.setFont(REGULAR_FONT, 8)
        c.setFillColor(colors.HexColor("#4A5568"))
        c.drawString(text_start_x + fw, top_y - 24, title_str)

        self._draw_pin_icon(c, text_start_x, top_y - 36.5)
        c.setFont(REGULAR_FONT, 8)
        c.setFillColor(colors.HexColor("#4A5568"))
        c.drawString(text_start_x + 9.5, top_y - 35.5, _clean_text(self.cfg["header_address"]))

        # Right Block: QR Code + Email, Phone, IST Timestamp
        right_edge = self.width
        if os.path.exists(QR_PATH):
            qr_size = 44
            qr_x = self.width - qr_size
            c.drawImage(QR_PATH, qr_x, 17, width=qr_size, height=qr_size, preserveAspectRatio=True, mask="auto")
            c.setFont(REGULAR_FONT, 5.8)
            c.setFillColor(colors.HexColor("#4A5568"))
            c.drawCentredString(qr_x + (qr_size / 2.0), 10, _clean_text(self.cfg["qr_label"]))
            right_edge = qr_x - 10

        email_str = _clean_text(self.cfg["username"])
        c.setFont(REGULAR_FONT, 8.2)
        c.setFillColor(colors.HexColor("#333333"))
        ew = c.stringWidth(email_str, REGULAR_FONT, 8.2)
        c.drawRightString(right_edge, top_y, email_str)
        self._draw_mail_icon(c, right_edge - ew - 10.5, top_y - 1)

        phone_str = _clean_text(self.cfg["phone"])
        pw = c.stringWidth(phone_str, REGULAR_FONT, 8.2)
        c.drawRightString(right_edge, top_y - 12.5, phone_str)
        self._draw_phone_icon(c, right_edge - pw - 10.5, top_y - 13.5)

        c.setFont(REGULAR_FONT, 7.5)
        c.setFillColor(colors.HexColor("#4A5568"))
        c.drawRightString(right_edge, top_y - 25, f"Generated: {self.generated_at_ist}")

        # Header Divider Line
        c.setStrokeColor(colors.HexColor("#1A2B4C"))
        c.setLineWidth(1.2)
        c.line(0, 4, self.width, 4)

        c.restoreState()


def _make_letterhead_callback(cfg: dict):
    """Return a page callback drawing running header on Pages 2+ and branded footer on all pages."""
    def _draw_header_footer(canvas, doc):
        canvas.saveState()
        page_width, page_height = portrait(letter)
        left_x = doc.leftMargin
        right_x = page_width - doc.rightMargin

        # Running Header on Pages 2+
        if doc.page > 1:
            canvas.setFont(BOLD_FONT, 8.5)
            canvas.setFillColor(colors.HexColor("#1A2B4C"))
            canvas.drawString(left_x, page_height - 26, _clean_text(cfg["header_company"]))
            canvas.setStrokeColor(colors.HexColor("#CBD5E0"))
            canvas.setLineWidth(0.8)
            canvas.line(left_x, page_height - 31, right_x, page_height - 31)

        # Running Footer on All Pages
        bottom_y = 38
        canvas.setStrokeColor(colors.HexColor("#CBD5E0"))
        canvas.setLineWidth(0.8)
        canvas.line(left_x, bottom_y + 18, right_x, bottom_y + 18)

        canvas.setFont(BOLD_FONT, 8)
        canvas.setFillColor(colors.HexColor("#1A2B4C"))
        canvas.drawString(
            left_x,
            bottom_y + 7,
            f"{_clean_text(cfg['footer_company'])} \u2014 {_clean_text(cfg['footer_founder'])}",
        )

        canvas.setFont(REGULAR_FONT, 7.5)
        canvas.setFillColor(colors.HexColor("#4A5568"))
        canvas.drawString(left_x, bottom_y - 4, _clean_text(cfg["footer_services"]))
        canvas.drawString(left_x, bottom_y - 14, _clean_text(cfg["footer_contact"]))

        # Page Number on Bottom Right
        canvas.setFont(REGULAR_FONT, 8)
        canvas.drawRightString(right_x, bottom_y - 4, f"Page {doc.page}")

        canvas.restoreState()

    return _draw_header_footer


def build_branded_pdf(story_elements, generated_time: str = "", pagesize=letter) -> bytes:
    """Wrap any ReportLab story with the TANAKALA AI SOLUTIONS letterhead and footer."""
    cfg = _get_letterhead_config()
    now_ist = datetime.now(IST_TZ)
    generated_at_ist = now_ist.strftime("%d %b %Y, %I:%M %p IST")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=portrait(pagesize),
        rightMargin=36,
        leftMargin=36,
        topMargin=32,
        bottomMargin=62,
    )

    full_story = [
        _Page1LetterheadBlock(cfg, generated_at_ist=generated_at_ist, width=540, height=66),
        Spacer(1, 10),
    ] + list(story_elements)

    decorator = _make_letterhead_callback(cfg)
    doc.build(full_story, onFirstPage=decorator, onLaterPages=decorator)
    buf.seek(0)
    return buf.getvalue()
