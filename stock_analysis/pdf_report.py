import json
import os
import re
from functools import lru_cache
from io import BytesIO
import pandas as pd
import matplotlib.pyplot as plt
import streamlit as st
from groq import Groq
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, Image as RLImage, PageBreak
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors

try:
    from stock_analysis.pdf_letterhead import build_branded_pdf, get_fonts_for_language
except ImportError:
    from pdf_letterhead import build_branded_pdf, get_fonts_for_language

LANG_NAMES = {
    "hi": "Hindi",
    "te": "Telugu",
    "ta": "Tamil",
    "kn": "Kannada",
    "mr": "Marathi",
}


def _clean_text(text):
    """Replaces currency glyphs, dashes, and strips markdown/emojis."""
    s = str(text)
    s = s.replace('₹', 'INR ').replace('€', 'EUR ').replace('£', 'GBP ').replace('¥', 'JPY ')
    s = s.replace('–', '-').replace('—', '-')
    s = re.sub(r'\*\*|\*', '', s)
    s = "".join(ch for ch in s if ord(ch) <= 0xFFFF)
    return s.strip()

def _get_groq_api_key() -> str | None:
    """Finds GROQ_API_KEY whether placed at root or inside a section in st.secrets."""
    if "GROQ_API_KEY" in st.secrets:
        return st.secrets["GROQ_API_KEY"]
    for section in st.secrets.values():
        if isinstance(section, dict) and "GROQ_API_KEY" in section:
            return section["GROQ_API_KEY"]
    return os.getenv("GROQ_API_KEY")


@lru_cache(maxsize=64)
def _translate_bulk_cached(joined_text: str, lang_code: str) -> tuple[str, ...]:
    """Translates report strings in compact chunks using openai/gpt-oss-120b (low reasoning)."""
    items = joined_text.split("\n|||\n")
    target_lang = LANG_NAMES.get(lang_code, lang_code)
    api_key = _get_groq_api_key()
    if not api_key:
        st.warning("⚠️ GROQ_API_KEY not found in Streamlit Secrets. Generating English PDF.")
        return tuple(items)

    client = Groq(api_key=api_key)
    translated_all = list(items)
    chunk_size = 18  # Keeps output well under Groq free-tier 1000 OTPM limit

    for start in range(0, len(items), chunk_size):
        chunk = items[start : start + chunk_size]
        numbered_block = "\n".join(f"{i}|||{txt}" for i, txt in enumerate(chunk))
        prompt = (
            f"Translate each line after '|||' from English to natural financial {target_lang}. "
            "Keep the exact 'number|||' prefix on every line, and keep numbers, currency codes (INR, USD), "
            "dates, percentages, and stock symbols (SMA, RSI, MACD, EPS, ROE, P/E) intact. "
            "Output ONLY the translated lines:\n\n"
            f"{numbered_block}"
        )

        success = False
        last_err = None
        for model_id in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"):
            try:
                kwargs = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 900,
                }
                if model_id.startswith("openai/gpt-oss"):
                    kwargs["reasoning_effort"] = "low"

                resp = client.chat.completions.create(**kwargs)
                raw = (resp.choices[0].message.content or "").strip()
                if not raw:
                    raise ValueError("Empty content returned")

                parsed = {}
                for line in raw.splitlines():
                    if "|||" in line:
                        idx_str, val = line.split("|||", 1)
                        idx_clean = re.sub(r"\D", "", idx_str)
                        if idx_clean.isdigit():
                            parsed[int(idx_clean)] = val.strip()

                if len(parsed) >= max(1, len(chunk) // 2):
                    for i in range(len(chunk)):
                        if i in parsed and parsed[i]:
                            translated_all[start + i] = parsed[i]
                    success = True
                    break
            except Exception as e:
                last_err = f"{model_id}: {e}"
                continue

        if not success and last_err:
            st.error(f"❌ Groq chunk translation failed ({lang_code}): {last_err}")

    return tuple(translated_all)

def _fmt_shares(num, is_inr=False):
    """Formats share counts with Indian Crores (Cr) when applicable."""
    val = int(round(num))
    if is_inr:
        return f"{val / 1e7:,.2f} Cr ({val:,})"
    return f"{val:,}"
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
    lang_code="en",
):
    """Generates a complete, formatted PDF research report with TANAKALA AI SOLUTIONS letterhead."""
    info = info or {}
    fast_data = fast_data or {}
    holdings = holdings or {}

    plain_sym = currency_symbol.replace(r'\$', '$')
    plain_maj = major_symbol.replace(r'\$', '$')
    is_inr = '₹' in plain_maj or 'INR' in plain_maj.upper()

    # 1. Valuation & Fundamental Metrics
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

    # 2. Ownership & Holdings Summary (+ Insider Transactions if present)
    holdings_lines = []
    mh = holdings.get('major')
    insiders_pct = None
    inst_pct = None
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

    insider_df = holdings.get('insider') if holdings.get('insider') is not None else holdings.get('insiders')
    fx_rate = fast_data.get('usd_to_local') or info.get('usd_to_local')
    if fx_rate:
        holdings_lines.append(f"Insider Value Conversion Rate: 1 USD = {plain_maj}{float(fx_rate):.2f}")

    # 3. Outside Share Liquidity & Free-Float Supply
    is_subunit = fast_data.get('is_subunit', False)
    major_price = (current_price / 100.0) if (is_subunit and current_price) else current_price
    total_shares = info.get('sharesOutstanding') or fast_data.get('shares')
    if not total_shares and market_cap and major_price and major_price > 0:
        total_shares = market_cap / major_price

    liquidity_lines = []
    if total_shares and total_shares > 0:
        raw_float = info.get('floatShares')
        float_shares = raw_float or (total_shares * (1.0 - insiders_pct) if insiders_pct is not None else total_shares)
        locked_shares = max(0.0, total_shares - float_shares)
        locked_pct = (locked_shares / total_shares) * 100.0
        float_pct = (float_shares / total_shares) * 100.0

        inst_shares = (total_shares * inst_pct) if inst_pct is not None else 0.0
        retail_float = max(0.0, float_shares - inst_shares)

        avg_vol = float(hist['Volume'].mean())
        latest_vol = float(hist['Volume'].iloc[-1])
        cum_vol = float(hist['Volume'].sum())

        daily_rot_pct = (latest_vol / float_shares) * 100.0 if float_shares > 0 else 0.0
        avg_rot_pct = (avg_vol / float_shares) * 100.0 if float_shares > 0 else 0.0
        cum_rot_pct = (cum_vol / float_shares) * 100.0 if float_shares > 0 else 0.0

        if avg_rot_pct >= 0.50:
            exec_rating = "High Liquidity (Tight Spreads / Optimal Execution)"
        elif avg_rot_pct >= 0.15:
            exec_rating = "Moderate Liquidity (Good Execution - Adequate daily volume for retail orders, though large market orders may see slight slippage)"
        else:
            exec_rating = "Low Liquidity (Wide Spreads / Higher Slippage Risk)"

        liquidity_lines.append(f"Retail Execution Rating: {exec_rating}")
        liquidity_lines.append(f"Total Issued Shares: {_fmt_shares(total_shares, is_inr)}")
        if raw_float is not None or insiders_pct is not None:
            liquidity_lines.append(f"Locked-in Promoter / Insider Shares: {_fmt_shares(locked_shares, is_inr)} ({locked_pct:.2f}%)")
            liquidity_lines.append(f"Outside Free-Float Shares (Tradable Pool): {_fmt_shares(float_shares, is_inr)} ({float_pct:.2f}% of company)")
        if inst_pct is not None:
            liquidity_lines.append(f"Non-Institutional Public / Retail Float: {_fmt_shares(retail_float, is_inr)} (excluding institutional holdings)")
        liquidity_lines.append(
            f"Daily Liquid Share Rotation: {int(latest_vol):,} shares traded today "
            f"({daily_rot_pct:.3f}% of outside free-float; {period_label} daily avg: {avg_rot_pct:.3f}%)"
        )
        liquidity_lines.append(
            f"Cumulative {period_label} Shares Traded: {int(cum_vol):,} shares ({cum_rot_pct:.2f}% of total outside float rotated)"
        )
        liquidity_lines.append(f"Average Daily Volume ({period_label}): {int(avg_vol):,} shares")
        if avg_vol > 0:
            liquidity_lines.append(f"Full Float Turnover Time: ~{float_shares / avg_vol:,.0f} trading days")

    # 4. Price Action, Support/Resistance & Session Breadth
    last = hist.iloc[-1]
    prev = hist.iloc[-2] if len(hist) >= 2 else last
    pivot = float((prev['High'] + prev['Low'] + prev['Close']) / 3.0)
    r1 = float((2 * pivot) - prev['Low'])
    s1 = float((2 * pivot) - prev['High'])
    r2 = float(pivot + (prev['High'] - prev['Low']))
    s2 = float(pivot - (prev['High'] - prev['Low']))
    swing_high = float(hist['High'].max())
    swing_low = float(hist['Low'].min())

    start_p, end_p = float(hist['Open'].iloc[0]), float(hist['Close'].iloc[-1])
    pct_chg = ((end_p - start_p) / start_p) * 100.0
    bull_sessions = int((hist['Close'] >= hist['Open']).sum())
    bear_sessions = int((hist['Close'] < hist['Open']).sum())
    total_sessions = len(hist)

    price_action_lines = [
        f"{period_label} Return: {pct_chg:+.2f}% (Open {plain_sym}{start_p:.2f} to Close {plain_sym}{end_p:.2f}; Range {plain_sym}{swing_low:.2f} - {plain_sym}{swing_high:.2f}).",
        f"Resistance Overhead: Immediate R1 at {plain_sym}{r1:.2f} | R2 at {plain_sym}{r2:.2f} | Period High at {plain_sym}{swing_high:.2f}.",
        f"Support Below: Pivot Point at {plain_sym}{pivot:.2f} | Immediate S1 at {plain_sym}{s1:.2f} | S2 at {plain_sym}{s2:.2f} | Period Low at {plain_sym}{swing_low:.2f}.",
        f"Session Breadth: {bull_sessions} bullish (green) sessions vs. {bear_sessions} bearish (red) sessions out of {total_sessions} trading days.",
    ]
    # 5. Moving Average (SMA) Analysis
    sma_lines = []
    if 'SMA20' in hist.columns and 'SMA50' in hist.columns:
        sma20_val = float(hist['SMA20'].dropna().iloc[-1])
        sma50_val = float(hist['SMA50'].dropna().iloc[-1])
        pos20 = "above" if end_p >= sma20_val else "below"
        pos50 = "above" if end_p >= sma50_val else "below"
        align = "Bullish Alignment (SMA 20 > SMA 50)" if sma20_val > sma50_val else "Bearish Alignment (SMA 20 < SMA 50)"
        sma_lines = [
            f"Current Price vs. SMA 20: Price ({plain_sym}{end_p:.2f}) is trading {pos20} the 20-period SMA ({plain_sym}{sma20_val:.2f}).",
            f"Current Price vs. SMA 50: Price ({plain_sym}{end_p:.2f}) is trading {pos50} the 50-period SMA ({plain_sym}{sma50_val:.2f}).",
            f"Trend Structure: {align} at the end of the {period_label} window.",
        ]

    # 6. Volume Activity Summary
    avg_vol_val = float(hist['Volume'].mean())
    latest_vol_val = float(hist['Volume'].iloc[-1])
    vol_ratio = (latest_vol_val / avg_vol_val) if avg_vol_val > 0 else 0.0
    peak_idx = hist['Volume'].idxmax()
    peak_vol_val = int(hist.loc[peak_idx, 'Volume'])
    peak_price_val = float(hist.loc[peak_idx, 'Close'])
    peak_date_str = peak_idx.strftime('%b %d, %Y') if hasattr(peak_idx, 'strftime') else str(peak_idx)[:10]

    volume_lines = [
        f"Average Daily Volume: {int(avg_vol_val):,} shares over the {period_label} period.",
        f"Latest Session Volume: {int(latest_vol_val):,} shares at {plain_sym}{end_p:.2f} ({vol_ratio:.2f}x of period average).",
        f"Peak Volume Spike: {peak_vol_val:,} shares recorded on {peak_date_str} at {plain_sym}{peak_price_val:.2f}.",
    ]

    # 7. RSI (14) Momentum Summary
    rsi_lines = []
    rsi_series = hist['RSI'].dropna()
    if not rsi_series.empty:
        curr_rsi_val = float(rsi_series.iloc[-1])
        if curr_rsi_val >= 70:
            rsi_zone = "Overbought Zone (>= 70)"
        elif curr_rsi_val >= 50:
            rsi_zone = "Bullish Momentum Zone (50-70)"
        elif curr_rsi_val >= 30:
            rsi_zone = "Bearish / Neutral Momentum Zone (30-50)"
        else:
            rsi_zone = "Oversold Zone (<= 30)"

        rsi_min_idx = rsi_series.idxmin()
        rsi_max_idx = rsi_series.idxmax()
        rsi_min_val = float(rsi_series.loc[rsi_min_idx])
        rsi_max_val = float(rsi_series.loc[rsi_max_idx])
        rsi_min_price = float(hist.loc[rsi_min_idx, 'Close'])
        rsi_max_price = float(hist.loc[rsi_max_idx, 'Close'])
        rsi_min_date = rsi_min_idx.strftime('%b %d, %Y') if hasattr(rsi_min_idx, 'strftime') else str(rsi_min_idx)[:10]
        rsi_max_date = rsi_max_idx.strftime('%b %d, %Y') if hasattr(rsi_max_idx, 'strftime') else str(rsi_max_idx)[:10]
        rsi_avg_val = float(rsi_series.mean())

        rsi_lines = [
            f"Current RSI (14): {curr_rsi_val:.2f} at {plain_sym}{end_p:.2f} - currently in the {rsi_zone}.",
            f"{period_label} RSI Low: {rsi_min_val:.2f} when stock traded at {plain_sym}{rsi_min_price:.2f} ({rsi_min_date}).",
            f"{period_label} RSI High: {rsi_max_val:.2f} when stock traded at {plain_sym}{rsi_max_price:.2f} ({rsi_max_date}).",
            f"{period_label} Average RSI: {rsi_avg_val:.2f}.",
        ]

    # 8. MACD Trend & Momentum Summary
    macd_lines = []
    if 'MACD' in hist.columns and 'Signal' in hist.columns:
        macd_curr = float(hist['MACD'].iloc[-1])
        sig_curr = float(hist['Signal'].iloc[-1])
        spread_curr = macd_curr - sig_curr
        spread_prev = float(hist['MACD'].iloc[-2] - hist['Signal'].iloc[-2]) if len(hist) >= 2 else spread_curr
        spread_dir = "strengthening" if abs(spread_curr) > abs(spread_prev) else "narrowing"

        macd_pos_pct = float((hist['MACD'] > 0).mean() * 100.0)
        imm_signal = "Bullish momentum (MACD above Signal)" if spread_curr >= 0 else "Bearish momentum (MACD below Signal)"

        diff_series = hist['MACD'] - hist['Signal']
        sign_change = (diff_series * diff_series.shift(1)) < 0
        cross_dates = hist.index[sign_change]
        crossover_str = "No crossover recorded within this period."
        if len(cross_dates) > 0:
            last_cross_idx = cross_dates[-1]
            cross_type = "Bullish Crossover" if diff_series.loc[last_cross_idx] >= 0 else "Bearish Crossover"
            cross_price = float(hist.loc[last_cross_idx, 'Close'])
            cross_date_str = last_cross_idx.strftime('%b %d, %Y') if hasattr(last_cross_idx, 'strftime') else str(last_cross_idx)[:10]
            pct_since = ((end_p - cross_price) / cross_price) * 100.0
            crossover_str = (
                f"Latest Crossover: {cross_type} occurred on {cross_date_str} at {plain_sym}{cross_price:.2f} "
                f"(stock is {pct_since:+.2f}% since then at {plain_sym}{end_p:.2f})."
            )

        macd_lines = [
            f"Current Readings (at {plain_sym}{end_p:.2f}): MACD Line at {macd_curr:.4f} vs. Signal Line at {sig_curr:.4f} (Histogram spread: {spread_curr:+.4f}).",
            crossover_str,
            f"{period_label} Regime: The MACD line spent {macd_pos_pct:.1f}% of the {period_label} timeframe in positive territory (> 0).",
            f"Immediate Signal: {imm_signal} (spread is {spread_dir} compared to prior session's {spread_prev:+.4f}).",
        ]
    # Assemble Multilingual PDF Story Elements (Single Bulk Translation Call)
    reg_font, bold_font = get_fonts_for_language(lang_code)

    raw_strings = [
        "QUANTITATIVE STOCK FACT SHEET", "Timeframe", period_label,
        "Valuation & Fundamental Summary", "Metric", "Value",
        "Technical Signal Overview", "Short-Term Signal", signal_text, trend_text,
        "Stock Ownership & Holdings Summary", "Recent Insider Transactions (Top 5)",
        "Outside Share Liquidity & Free-Float Supply",
        f"{period_label} Price Action & Support/Resistance Analysis",
        f"{period_label} Moving Average (SMA) Analysis",
        f"{period_label} Volume Activity Summary",
        f"{period_label} RSI (14) Momentum Summary",
        f"{period_label} MACD Trend & Momentum Summary",
        f"Technical Charts with Support & Resistance ({period_label})",
        "Disclaimer: Investments in securities are subject to market risks. Generated for informational purposes only.",
    ]
    raw_strings.extend(metrics_dict.keys())
    raw_strings.extend(holdings_lines)
    raw_strings.extend(liquidity_lines)
    raw_strings.extend(price_action_lines)
    raw_strings.extend(sma_lines)
    raw_strings.extend(volume_lines)
    raw_strings.extend(rsi_lines)
    raw_strings.extend(macd_lines)
    if isinstance(insider_df, pd.DataFrame) and not insider_df.empty:
        raw_strings.extend([c for c in insider_df.columns if str(c).lower() != 'url'][:4])

    unique_clean = list(dict.fromkeys(_clean_text(s) for s in raw_strings if _clean_text(s)))
    if lang_code != "en" and unique_clean:
        translated_tuple = _translate_bulk_cached("\n|||\n".join(unique_clean), lang_code)
        tr_map = dict(zip(unique_clean, translated_tuple))
    else:
        tr_map = {}

    def t(s):
        c = _clean_text(s)
        return tr_map.get(c, c)

    styles = getSampleStyleSheet()
    styles['Normal'].fontName = reg_font
    styles['Title'].fontName = bold_font
    styles['Heading2'].fontName = bold_font
    styles['Heading3'].fontName = bold_font
    styles['Italic'].fontName = reg_font

    story = []

    story.append(Paragraph(
        f"<font size='9' color='#1f4e78'><b>{t('QUANTITATIVE STOCK FACT SHEET')}</b></font>",
        styles['Normal']
    ))
    story.append(Spacer(1, 2))
    story.append(Paragraph(f"<b>{_clean_text(long_name)} ({symbol})</b>", styles['Title']))
    story.append(Paragraph(f"{t('Timeframe')}: <b>{t(period_label)}</b> | {_clean_text(formatted_time)}", styles['Normal']))
    story.append(Spacer(1, 10))

    # Section 1: Valuation Table
    story.append(Paragraph(f"<b>1. {t('Valuation & Fundamental Summary')}</b>", styles['Heading2']))
    rows = [[t("Metric"), t("Value"), t("Metric"), t("Value")]]
    items = list(metrics_dict.items())
    for i in range(0, len(items), 2):
        k1, v1 = items[i]
        k2, v2 = items[i + 1] if i + 1 < len(items) else ("", "")
        rows.append([t(k1), _clean_text(v1), t(k2), _clean_text(v2)])

    tbl = Table(rows, colWidths=[125, 135, 125, 135])
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f4e78')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), bold_font),
        ('FONTNAME', (0, 1), (-1, -1), reg_font),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('BACKGROUND', (0, 1), (-1, -1), colors.whitesmoke),
        ('PADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 10))

    # Section 2: Technical Signals
    story.append(Paragraph(f"<b>2. {t('Technical Signal Overview')}</b>", styles['Heading2']))
    story.append(Paragraph(f"• {t('Short-Term Signal')}: {t(signal_text)}", styles['Normal']))
    story.append(Paragraph(f"• {t(trend_text)}", styles['Normal']))
    story.append(Spacer(1, 8))

    def _add_bullet_section(sec_number, title, lines):
        if not lines:
            return sec_number
        story.append(Paragraph(f"<b>{sec_number}. {t(title)}</b>", styles['Heading2']))
        for line in lines:
            story.append(Paragraph(f"• {t(line)}", styles['Normal']))
        story.append(Spacer(1, 8))
        return sec_number + 1

    sec_num = 3
    sec_num = _add_bullet_section(sec_num, "Stock Ownership & Holdings Summary", holdings_lines)

    if isinstance(insider_df, pd.DataFrame) and not insider_df.empty:
        story.append(Paragraph(f"<b>{t('Recent Insider Transactions (Top 5)')}</b>", styles['Heading3']))
        sub_df = insider_df.head(5).copy()
        cols = [c for c in sub_df.columns if str(c).lower() != 'url'][:4]
        ins_rows = [[t(c) for c in cols]]
        for _, r in sub_df.iterrows():
            ins_rows.append([_clean_text(r[c])[:45] for c in cols])
        col_widths = [85, 85, 250] if len(cols) == 3 else [130] * len(cols)
        ins_tbl = Table(ins_rows, colWidths=col_widths)
        ins_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#2f5597')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), bold_font),
            ('FONTNAME', (0, 1), (-1, -1), reg_font),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.grey),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('PADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(ins_tbl)
        story.append(Spacer(1, 8))

    sec_num = _add_bullet_section(sec_num, "Outside Share Liquidity & Free-Float Supply", liquidity_lines)
    sec_num = _add_bullet_section(sec_num, f"{period_label} Price Action & Support/Resistance Analysis", price_action_lines)
    sec_num = _add_bullet_section(sec_num, f"{period_label} Moving Average (SMA) Analysis", sma_lines)
    sec_num = _add_bullet_section(sec_num, f"{period_label} Volume Activity Summary", volume_lines)
    sec_num = _add_bullet_section(sec_num, f"{period_label} RSI (14) Momentum Summary", rsi_lines)
    sec_num = _add_bullet_section(sec_num, f"{period_label} MACD Trend & Momentum Summary", macd_lines)

    # Technical Charts Page
    story.append(PageBreak())
    story.append(Paragraph(f"<b>{sec_num}. {t(f'Technical Charts with Support & Resistance ({period_label})')}</b>", styles['Heading2']))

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
        f"<i>{t('Disclaimer: Investments in securities are subject to market risks. Generated for informational purposes only.')}</i>",
        styles['Italic']
    ))

    return build_branded_pdf(story, generated_time=formatted_time)
