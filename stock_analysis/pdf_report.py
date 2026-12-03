import re
from io import BytesIO
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage, PageBreak
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


def _clean_text(text):
    """Replaces non-Latin1 currency glyphs with readable ASCII equivalents and strips markdown."""
    s = str(text)
    s = s.replace('₹', 'INR ').replace('€', 'EUR ').replace('£', 'GBP ').replace('¥', 'JPY ')
    s = re.sub(r'\*\*|\*', '', s)
    return s.encode('latin-1', 'ignore').decode('latin-1').strip()


def generate_stock_pdf_bytes(
    symbol,
    long_name,
    period,
    period_label,
    formatted_time,
    currency_symbol,
    major_symbol,
    current_price,
    market_cap,
    pe_val,
    dividend_yield_pct,
    volume,
    book_value,
    eps,
    calculated_roe,
    dte_val,
    op_margin,
    signal_text,
    trend_text,
    hist,
    info=None,
    fast_data=None,
    holdings=None,
):
    """Generates a complete, formatted PDF research report including Support & Resistance levels."""
    info = info or {}
    fast_data = fast_data or {}
    holdings = holdings or {}

    plain_sym = currency_symbol.replace(r'\$', '$')
    plain_maj = major_symbol.replace(r'\$', '$')

    metrics_dict = {
        "Current Price": f"{plain_sym}{current_price:.2f}",
        "Market Cap": f"{plain_maj}{market_cap / 1e12:.2f} T" if market_cap else "N/A",
        "P/E Ratio": f"{pe_val:.2f}" if isinstance(pe_val, (int, float)) else "N/A",
        "Dividend Yield": dividend_yield_pct,
        "Volume": f"{volume:,}" if volume else "N/A",
        "Book Value": f"{plain_maj}{book_value:.2f}" if isinstance(book_value, (int, float)) else "N/A",
        "EPS (TTM)": f"{plain_maj}{eps:.2f}" if isinstance(eps, (int, float)) else "N/A",
        "ROE": f"{calculated_roe:.2f}%" if calculated_roe != 0 else "N/A",
        "Debt to Equity": f"{dte_val:.2f}%" if isinstance(dte_val, (int, float)) else "N/A",
        "Operating Margin": f"{op_margin * 100:.2f}%" if op_margin is not None else "N/A",
    }

    # Build Ownership & Holdings lines if available
    holdings_lines = []
    mh = holdings.get('major')
    insiders_pct = None
    if mh is not None and not mh.empty:
        try:
            data = mh.iloc[:, 0].to_dict()
            insiders_pct = data.get('insidersPercentHeld')
            inst_pct = data.get('institutionsPercentHeld')
            float_held = data.get('institutionsFloatPercentHeld')
            inst_count = data.get('institutionsCount')
            if insiders_pct is not None:
                holdings_lines.append(f"Shares Held by Insiders: {insiders_pct * 100:.3f}%")
            if inst_pct is not None:
                holdings_lines.append(f"Shares Held by Institutions: {inst_pct * 100:.3f}%")
            if float_held is not None:
                holdings_lines.append(f"Float Held by Institutions: {float_held * 100:.3f}%")
            if inst_count is not None:
                holdings_lines.append(f"Total Institutions Holding Shares: {int(inst_count):,}")
        except Exception:
            pass

    # Build Liquidity & Free-Float lines
    is_subunit = fast_data.get('is_subunit', False)
    major_price = (current_price / 100.0) if (is_subunit and current_price) else current_price
    total_shares = info.get('sharesOutstanding') or fast_data.get('shares')
    if not total_shares and market_cap and major_price and major_price > 0:
        total_shares = market_cap / major_price

    liquidity_lines = []
    if total_shares and total_shares > 0:
        raw_float = info.get('floatShares')
        float_shares = raw_float or (total_shares * (1.0 - insiders_pct) if insiders_pct is not None else total_shares)
        avg_vol = float(hist['Volume'].mean())
        latest_vol = float(hist['Volume'].iloc[-1])
        liquidity_lines.append(f"Total Issued Shares: {int(total_shares):,}")
        if raw_float is not None or insiders_pct is not None:
            liquidity_lines.append(f"Outside Free-Float Shares: {int(float_shares):,} ({(float_shares / total_shares) * 100:.2f}%)")
        liquidity_lines.append(f"Latest Session Volume: {int(latest_vol):,} shares ({(latest_vol / float_shares) * 100:.3f}% of float)")
        liquidity_lines.append(f"Average Daily Volume ({period_label}): {int(avg_vol):,} shares")
        if avg_vol > 0:
            liquidity_lines.append(f"Full Float Turnover Time: ~{float_shares / avg_vol:,.0f} trading days")

    # Compute Support & Resistance Levels
    last = hist.iloc[-1]
    prev = hist.iloc[-2] if len(hist) >= 2 else last
    pivot = float((prev['High'] + prev['Low'] + prev['Close']) / 3.0)
    r1 = float((2 * pivot) - prev['Low'])
    s1 = float((2 * pivot) - prev['High'])
    r2 = float(pivot + (prev['High'] - prev['Low']))
    s2 = float(pivot - (prev['High'] - prev['Low']))
    swing_high = float(hist['High'].max())
    swing_low = float(hist['Low'].min())

    # Build Period Technical Summaries
    start_p, end_p = hist['Open'].iloc[0], hist['Close'].iloc[-1]
    pct_chg = ((end_p - start_p) / start_p) * 100
    curr_rsi_val = hist['RSI'].dropna().iloc[-1] if not hist['RSI'].dropna().empty else 0
    macd_diff_val = hist['MACD'].iloc[-1] - hist['Signal'].iloc[-1]

    tech_summaries = [
        f"{period_label} Return: {pct_chg:+.2f}% (Open {plain_sym}{start_p:.2f} to Close {plain_sym}{end_p:.2f}; Range {plain_sym}{swing_low:.2f} - {plain_sym}{swing_high:.2f}).",
        f"Resistance Levels: Immediate R1 at {plain_sym}{r1:.2f} | R2 at {plain_sym}{r2:.2f} | Period High at {plain_sym}{swing_high:.2f}.",
        f"Support Levels: Pivot Point at {plain_sym}{pivot:.2f} | Immediate S1 at {plain_sym}{s1:.2f} | S2 at {plain_sym}{s2:.2f} | Period Low at {plain_sym}{swing_low:.2f}.",
        f"Latest RSI (14): {curr_rsi_val:.2f} at {plain_sym}{end_p:.2f} | Latest MACD - Signal Spread: {macd_diff_val:+.4f}.",
    ]

    # Assemble PDF Document
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph(f"<b>SRINIVASTA Stock Research Report: {_clean_text(long_name)} ({symbol})</b>", styles['Title']))
    story.append(Paragraph(f"Timeframe: <b>{period_label}</b> | {_clean_text(formatted_time)}", styles['Normal']))
    story.append(Spacer(1, 10))

    # Section 1: Valuation Table
    story.append(Paragraph("<b>1. Valuation &amp; Fundamental Summary</b>", styles['Heading2']))
    rows = [["Metric", "Value", "Metric", "Value"]]
    items = list(metrics_dict.items())
    for i in range(0, len(items), 2):
        k1, v1 = items[i]
        k2, v2 = items[i + 1] if i + 1 < len(items) else ("", "")
        rows.append([_clean_text(k1), _clean_text(v1), _clean_text(k2), _clean_text(v2)])

    tbl = Table(rows, colWidths=[125, 135, 125, 135])
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f4e78')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('BACKGROUND', (0, 1), (-1, -1), colors.whitesmoke),
        ('PADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 10))

    # Section 2: Technical Signals
    story.append(Paragraph("<b>2. Technical Signal Overview</b>", styles['Heading2']))
    story.append(Paragraph(f"• Short-Term Signal: {_clean_text(signal_text)}", styles['Normal']))
    story.append(Paragraph(f"• {_clean_text(trend_text)}", styles['Normal']))
    story.append(Spacer(1, 8))

    sec_num = 3
    if holdings_lines:
        story.append(Paragraph(f"<b>{sec_num}. Stock Ownership &amp; Holdings Summary</b>", styles['Heading2']))
        sec_num += 1
        for line in holdings_lines:
            story.append(Paragraph(f"• {_clean_text(line)}", styles['Normal']))
        story.append(Spacer(1, 8))

    if liquidity_lines:
        story.append(Paragraph(f"<b>{sec_num}. Outside Share Liquidity &amp; Free-Float Supply</b>", styles['Heading2']))
        sec_num += 1
        for line in liquidity_lines:
            story.append(Paragraph(f"• {_clean_text(line)}", styles['Normal']))
        story.append(Spacer(1, 8))

    story.append(Paragraph(f"<b>{sec_num}. {period_label} Technical, Support &amp; Resistance Analysis</b>", styles['Heading2']))
    sec_num += 1
    for summary in tech_summaries:
        story.append(Paragraph(f"• {_clean_text(summary)}", styles['Normal']))

    # Page 2: 4-Panel Technical Charts with Support & Resistance Overlays
    story.append(PageBreak())
    story.append(Paragraph(f"<b>{sec_num}. Technical Charts with Support &amp; Resistance ({period_label})</b>", styles['Heading2']))

    fig, axes = plt.subplots(4, 1, figsize=(7.5, 8.6), sharex=True)
    axes[0].plot(hist.index, hist['Close'], label='Close', color='blue')
    axes[0].plot(hist.index, hist['SMA20'], label='SMA 20', color='green')
    axes[0].plot(hist.index, hist['SMA50'], label='SMA 50', color='red')
    axes[0].axhline(swing_high, color='darkred', linestyle='--', linewidth=1, label=f"Resistance ({swing_high:.2f})")
    axes[0].axhline(r1, color='orange', linestyle=':', linewidth=0.9, label=f"R1 ({r1:.2f})")
    axes[0].axhline(s1, color='limegreen', linestyle=':', linewidth=0.9, label=f"S1 ({s1:.2f})")
    axes[0].axhline(swing_low, color='darkgreen', linestyle='--', linewidth=1, label=f"Support ({swing_low:.2f})")
    axes[0].set_title(f"{symbol} Price, Moving Averages & Support/Resistance ({period_label})")
    axes[0].legend(loc='upper left', fontsize=7, ncol=2)
    axes[0].grid(True)

    axes[1].bar(hist.index, hist['Volume'], color='gray', label='Volume')
    axes[1].set_title("Trading Volume")
    axes[1].grid(True)

    axes[2].plot(hist.index, hist['RSI'], color='purple', label='RSI (14)')
    axes[2].axhline(70, color='red', linestyle='--')
    axes[2].axhline(30, color='green', linestyle='--')
    axes[2].set_title("RSI (14)")
    axes[2].grid(True)

    axes[3].plot(hist.index, hist['MACD'], color='black', label='MACD')
    axes[3].plot(hist.index, hist['Signal'], color='orange', label='Signal')
    axes[3].axhline(0, color='gray', linestyle='--')
    axes[3].set_title("MACD")
    axes[3].legend(loc='upper left', fontsize=8)
    axes[3].grid(True)

    fig.autofmt_xdate()
    plt.tight_layout()
    img_buf = BytesIO()
    fig.savefig(img_buf, format='png', dpi=140)
    plt.close(fig)
    img_buf.seek(0)
    story.append(RLImage(img_buf, width=510, height=580))
    story.append(Spacer(1, 10))

    story.append(Paragraph(
        "<i>Disclaimer: Investments in securities are subject to market risks. Generated for informational purposes only.</i>",
        styles['Italic']
    ))
    doc.build(story)
    buf.seek(0)
    return buf.getvalue()
