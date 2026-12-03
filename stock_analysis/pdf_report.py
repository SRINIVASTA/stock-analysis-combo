import re
from io import BytesIO
import matplotlib.pyplot as plt
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


def _clean_text(text):
    """Strips markdown bold/italic markers and unsupported emojis for clean PDF rendering."""
    text = re.sub(r'\*\*|\*', '', str(text))
    return text.encode('latin-1', 'ignore').decode('latin-1').strip()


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
    """Generates a complete, formatted PDF research report and returns raw PDF bytes."""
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

    # Build Liquidity & Free-Float lines
    is_subunit = fast_data.get('is_subunit', False)
    major_price = (current_price / 100.0) if (is_subunit and current_price) else current_price
    total_shares = info.get('sharesOutstanding') or fast_data.get('shares')
    if not total_shares and market_cap and major_price and major_price > 0:
        total_shares = market_cap / major_price

    insiders_pct = None
    mh = holdings.get('major')
    if mh is not None and not mh.empty:
        try:
            insiders_pct = mh.iloc[:, 0].to_dict().get('insidersPercentHeld')
        except Exception:
            pass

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

    # Build Period Technical Summaries
    start_p, end_p = hist['Open'].iloc[0], hist['Close'].iloc[-1]
    pct_chg = ((end_p - start_p) / start_p) * 100
    curr_rsi_val = hist['RSI'].dropna().iloc[-1] if not hist['RSI'].dropna().empty else 0
    macd_diff_val = hist['MACD'].iloc[-1] - hist['Signal'].iloc[-1]

    tech_summaries = [
        f"{period_label} Return: {pct_chg:+.2f}% (Open {plain_sym}{start_p:.2f} to Close {plain_sym}{end_p:.2f}; Range {plain_sym}{hist['Low'].min():.2f} - {plain_sym}{hist['High'].max():.2f}).",
        f"Latest RSI (14): {curr_rsi_val:.2f} at {plain_sym}{end_p:.2f}.",
        f"Latest MACD - Signal Spread: {macd_diff_val:+.4f} at {plain_sym}{end_p:.2f}.",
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
    story.append(Spacer(1, 12))

    # Section 2: Technical Signals
    story.append(Paragraph("<b>2. Technical Signal Overview</b>", styles['Heading2']))
    story.append(Paragraph(f"• Short-Term Signal: {_clean_text(signal_text)}", styles['Normal']))
    story.append(Paragraph(f"• {_clean_text(trend_text)}", styles['Normal']))
    story.append(Spacer(1, 10))

    # Section 3: Share Liquidity
    if liquidity_lines:
        story.append(Paragraph("<b>3. Outside Share Liquidity &amp; Free-Float Supply</b>", styles['Heading2']))
        for line in liquidity_lines:
            story.append(Paragraph(f"• {_clean_text(line)}", styles['Normal']))
        story.append(Spacer(1, 10))

    # Section 4: Technical Commentary
    story.append(Paragraph(f"<b>4. {period_label} Technical &amp; Price Action Analysis</b>", styles['Heading2']))
    for summary in tech_summaries:
        story.append(Paragraph(f"• {_clean_text(summary)}", styles['Normal']))
    story.append(Spacer(1, 12))

    # Section 5: Embedded Charts
    story.append(Paragraph(f"<b>5. Technical Charts ({period_label})</b>", styles['Heading2']))
    fig, axes = plt.subplots(3, 1, figsize=(7.5, 7.2), sharex=True)
    axes[0].plot(hist.index, hist['Close'], label='Close', color='blue')
    axes[0].plot(hist.index, hist['SMA20'], label='SMA 20', color='green')
    axes[0].plot(hist.index, hist['SMA50'], label='SMA 50', color='red')
    axes[0].set_title(f"{symbol} Price & Moving Averages ({period_label})")
    axes[0].legend(loc='upper left', fontsize=8)
    axes[0].grid(True)

    axes[1].plot(hist.index, hist['RSI'], color='purple', label='RSI (14)')
    axes[1].axhline(70, color='red', linestyle='--')
    axes[1].axhline(30, color='green', linestyle='--')
    axes[1].set_title("RSI (14)")
    axes[1].grid(True)

    axes[2].plot(hist.index, hist['MACD'], color='black', label='MACD')
    axes[2].plot(hist.index, hist['Signal'], color='orange', label='Signal')
    axes[2].axhline(0, color='gray', linestyle='--')
    axes[2].set_title("MACD")
    axes[2].legend(loc='upper left', fontsize=8)
    axes[2].grid(True)

    fig.autofmt_xdate()
    plt.tight_layout()
    img_buf = BytesIO()
    fig.savefig(img_buf, format='png', dpi=140)
    plt.close(fig)
    img_buf.seek(0)
    story.append(RLImage(img_buf, width=510, height=490))
    story.append(Spacer(1, 10))

    story.append(Paragraph(
        "<i>Disclaimer: Investments in securities are subject to market risks. Generated for informational purposes only.</i>",
        styles['Italic']
    ))
    doc.build(story)
    buf.seek(0)
    return buf.getvalue()
