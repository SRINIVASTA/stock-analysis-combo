import streamlit as st
import yfinance as yf
import pandas as pd
import matplotlib.pyplot as plt
import plotly.graph_objects as go
import ta
import pytz
import re
import time as pytime
import requests
from datetime import datetime
from stock_analysis.pdf_report import generate_stock_pdf_bytes

try:
    st.set_page_config(page_title="📈 Stock Analysis App", layout="wide")
except st.errors.StreamlitAPIException:
    pass
def get_currency_symbol(currency_code, escape_markdown=True):
    if not currency_code:
        return r'\$' if escape_markdown else '$'
    if len(currency_code) == 3 and currency_code[-1].islower():
        return f"{currency_code} "
    code = currency_code.upper()
    common_symbols = {
        'USD': '$', 'INR': '₹', 'EUR': '€', 'GBP': '£', 'JPY': '¥', 'CNY': '¥',
        'KRW': '₩', 'RUB': '₽', 'TRY': '₺', 'THB': '฿', 'VND': '₫', 'PHP': '₱',
        'ILS': '₪', 'UAH': '₴', 'NGN': '₦', 'PLN': 'zł ', 'BRL': 'R$',
        'HKD': 'HK$', 'CAD': 'CA$', 'AUD': 'A$', 'NZD': 'NZ$', 'SGD': 'S$',
        'TWD': 'NT$', 'MXN': 'MX$', 'ZAR': 'R ', 'CHF': 'CHF ', 'SEK': 'kr ',
        'NOK': 'kr ', 'DKK': 'kr ', 'AED': 'AED ', 'SAR': 'SAR '
    }
    sym = common_symbols.get(code, f"{code} ")
    if escape_markdown and '$' in sym:
        sym = sym.replace('$', r'\$')
    return sym

def get_live_fx_rate(target_currency):
    if not target_currency or target_currency.upper() == 'USD':
        return 1.0, 'USD'
    is_subunit = (len(target_currency) == 3 and target_currency[-1].islower())
    base_currency = target_currency.upper()
    multiplier = 100.0 if is_subunit else 1.0
    try:
        fx_hist = yf.Ticker(f"USD{base_currency}=X").history(period="5d")
        if fx_hist is not None and not fx_hist.empty:
            rate = float(fx_hist['Close'].dropna().iloc[-1])
            if rate > 0:
                return rate * multiplier, target_currency
    except Exception:
        pass
    try:
        resp = requests.get("https://er-api.com", timeout=5)
        if resp.status_code == 200:
            rate = resp.json().get("rates", {}).get(base_currency)
            if rate and float(rate) > 0:
                return float(rate) * multiplier, target_currency
    except Exception:
        pass
    return None, target_currency
def format_close_time(last_date, meta=None):
    try:
        meta = meta or {}
        tz_name = meta.get('exchangeTimezoneName')
        local_tz = pytz.timezone(tz_name) if tz_name else pytz.UTC
        close_dt = None
        rmt = meta.get('regularMarketTime')
        if rmt is not None:
            if isinstance(rmt, (int, float)):
                close_dt = datetime.fromtimestamp(rmt, tz=local_tz)
            else:
                ts = pd.Timestamp(rmt)
                close_dt = ts.tz_convert(local_tz) if ts.tzinfo else local_tz.localize(ts.to_pydatetime())
        if close_dt is None:
            ts = pd.Timestamp(last_date)
            close_dt = ts.tz_convert(local_tz) if ts.tzinfo else local_tz.localize(ts.to_pydatetime())
        offset = close_dt.strftime('%z')
        offset_formatted = f"GMT{offset[:3]}:{offset[3:]}" if offset else "UTC"
        tz_abbr = close_dt.strftime('%Z')
        return f"At close: {close_dt.strftime('%B %d at %I:%M:%S %p')} {offset_formatted} ({tz_abbr})"
    except Exception as e:
        return f"At close: {last_date.strftime('%B %d, %Y')} ({e})"

def get_period_label(period):
    labels = {
        '1d': '1-Day', '5d': '5-Day', '1mo': '1-Month', '3mo': '3-Month',
        '6mo': '6-Month', '1y': '1-Year', '2y': '2-Year', '5y': '5-Year',
        '10y': '10-Year', 'ytd': 'Year-to-Date (YTD)', 'max': 'All-Time (Max)'
    }
    return labels.get(period, period)
def _get_row_val(df, candidates, col_idx=0, sum_cols=None):
    if df is None or df.empty:
        return None
    for name in candidates:
        if name in df.index:
            series = df.loc[name].dropna()
            if series.empty:
                continue
            if sum_cols and len(series) >= sum_cols:
                return float(series.iloc[:sum_cols].sum())
            if len(series) > col_idx:
                return float(series.iloc[col_idx])
    return None

def extract_fundamentals_fallback(stock, current_price, market_cap, shares_outstanding, last_trade_date, is_subunit=False):
    derived = {}
    unit_scale = 100.0 if is_subunit else 1.0
    try:
        divs = stock.dividends
        if divs is not None and not divs.empty and current_price and current_price > 0:
            cutoff = pd.Timestamp(last_trade_date) - pd.Timedelta(days=365)
            if divs.index.tz is not None and cutoff.tz is None:
                cutoff = cutoff.tz_localize(divs.index.tz)
            elif divs.index.tz is None and cutoff.tz is not None:
                cutoff = cutoff.tz_localize(None)
            ttm_divs = divs[divs.index >= cutoff].sum()
            if ttm_divs > 0:
                adj_divs = ttm_divs * unit_scale if (is_subunit and ttm_divs < current_price * 0.1) else ttm_divs
                derived['dividendYield'] = float((adj_divs / current_price) * 100)
    except Exception:
        pass
    try:
        q_inc, a_inc = stock.quarterly_income_stmt, stock.income_stmt
        q_bal, a_bal = stock.quarterly_balance_sheet, stock.balance_sheet
        net_income = _get_row_val(q_inc, ['Net Income', 'Net Income Common Stockholders'], sum_cols=4) or _get_row_val(a_inc, ['Net Income', 'Net Income Common Stockholders'], col_idx=0)
        op_income = _get_row_val(q_inc, ['Operating Income', 'EBIT'], sum_cols=4) or _get_row_val(a_inc, ['Operating Income', 'EBIT'], col_idx=0)
        revenue = _get_row_val(q_inc, ['Total Revenue', 'Operating Revenue'], sum_cols=4) or _get_row_val(a_inc, ['Total Revenue', 'Operating Revenue'], col_idx=0)
        bal = q_bal if (q_bal is not None and not q_bal.empty) else a_bal
        equity = _get_row_val(bal, ['Stockholders Equity', 'Total Equity Gross Minority Interest', 'Common Stock Equity'])
        total_debt = _get_row_val(bal, ['Total Debt', 'Long Term Debt And Capital Lease Obligation', 'Long Term Debt'])
        shares = shares_outstanding or _get_row_val(bal, ['Ordinary Shares Number', 'Share Issued'])
        if not shares and market_cap and current_price:
            shares = market_cap / (current_price / unit_scale)
        eps = _get_row_val(q_inc, ['Diluted EPS', 'Basic EPS'], sum_cols=4) or _get_row_val(a_inc, ['Diluted EPS', 'Basic EPS'], col_idx=0)
        if eps is None and net_income is not None and shares:
            eps = net_income / shares
        if eps is not None:
            derived['trailingEps'] = round(eps, 2)
            if eps > 0 and current_price:
                derived['trailingPE'] = round((current_price / unit_scale) / eps, 2)
        if equity is not None and shares:
            derived['bookValue'] = round(equity / shares, 2)
        if net_income is not None and equity and equity != 0:
            derived['returnOnEquity'] = net_income / equity
        if total_debt is not None and equity and equity != 0:
            derived['debtToEquity'] = round((total_debt / equity) * 100, 2)
        if op_income is not None and revenue and revenue != 0:
            derived['operatingMargins'] = op_income / revenue
    except Exception:
        pass
    return derived
@st.cache_data(ttl=1800, show_spinner=False)
def fetch_cached_stock_bundle(symbol, period):
    stock = yf.Ticker(symbol)
    hist = stock.history(period=period)
    if hist.empty:
        return None, {}, {}, {}, "No historical data found."
    hist.dropna(inplace=True)
    hist['SMA20'] = hist['Close'].rolling(window=20).mean()
    hist['SMA50'] = hist['Close'].rolling(window=50).mean()
    hist['RSI'] = ta.momentum.RSIIndicator(hist['Close'], window=14).rsi()
    macd = ta.trend.MACD(hist['Close'])
    hist['MACD'] = macd.macd()
    hist['Signal'] = macd.macd_signal()
    try:
        raw_meta = stock.history_metadata or {}
        rmt = raw_meta.get('regularMarketTime')
        clean_meta = {
            'currency': raw_meta.get('currency'),
            'exchangeTimezoneName': raw_meta.get('exchangeTimezoneName'),
            'regularMarketTime': rmt if isinstance(rmt, (int, float, type(None))) else str(rmt),
        }
    except Exception:
        clean_meta = {}
    try:
        raw_info = stock.info or {}
        info = {k: v for k, v in raw_info.items() if isinstance(v, (str, int, float, bool, type(None)))}
    except Exception:
        info = {}
    fast_data = {'meta': clean_meta}
    try:
        fi = stock.fast_info
        fast_data.update({
            'currency': getattr(fi, 'currency', None),
            'marketCap': getattr(fi, 'market_cap', None),
            'lastPrice': getattr(fi, 'last_price', None),
            'lastVolume': getattr(fi, 'last_volume', None),
            'shares': getattr(fi, 'shares', None),
        })
    except Exception:
        pass
    stock_currency = clean_meta.get('currency') or fast_data.get('currency') or info.get('currency') or 'USD'
    is_subunit = (len(stock_currency) == 3 and stock_currency[-1].islower())
    fx_rate, fx_curr = get_live_fx_rate(stock_currency)
    fast_data['currency'], fast_data['is_subunit'], fast_data['fx_rate'] = fx_curr, is_subunit, fx_rate
    current_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
    market_cap = info.get('marketCap') or fast_data.get('marketCap')
    if not info.get('trailingPE') or not info.get('trailingEps') or not info.get('dividendYield'):
        derived = extract_fundamentals_fallback(stock, current_price, market_cap, fast_data.get('shares'), hist.index[-1], is_subunit=is_subunit)
        for k, v in derived.items():
            if info.get(k) is None:
                info[k] = v
    holdings = {}
    for key, attr in [('major', 'major_holders'), ('institutional', 'institutional_holders'), ('mutualfund', 'mutualfund_holders'), ('insider', 'insider_transactions')]:
        df = None
        for attempt in range(2):
            try:
                res = getattr(stock, attr)
                if res is not None and not res.empty:
                    df = res.copy()
                    break
            except Exception:
                pass
            if attempt == 0:
                pytime.sleep(0.5)
        holdings[key] = df
    return hist, info, fast_data, holdings, None

def generate_signal(rsi, macd, signal_line):
    try:
        latest_rsi, latest_macd, latest_signal = rsi.iloc[-1], macd.iloc[-1], signal_line.iloc[-1]
        messages = []
        if latest_rsi < 30:
            messages.append("🔼 RSI suggests the stock may be **oversold**.")
        elif latest_rsi > 70:
            messages.append("🔽 RSI suggests the stock may be **overbought**.")
        messages.append("📈 MACD indicates a **bullish** crossover." if latest_macd > latest_signal else "📉 MACD indicates a **bearish** crossover.")
        return " ".join(messages)
    except Exception:
        return "Unable to generate signal summary."

def get_long_term_macd_trend(macd_series):
    avg_macd, latest_macd = macd_series.tail(30).mean(), macd_series.iloc[-1]
    if avg_macd < 0 and latest_macd < 0:
        return "📉 Long-Term MACD Trend: **Bearish**", "red"
    elif avg_macd > 0 and latest_macd > 0:
        return "📈 Long-Term MACD Trend: **Bullish**", "green"
    return "⚖️ Long-Term MACD Trend: **Neutral / Uncertain**", "orange"
def print_all_holdings(holdings, fast_data=None):
    st.subheader("🏛️ Stock Ownership & Holdings Breakdown")
    mh, inst, mf, insider = holdings.get('major'), holdings.get('institutional'), holdings.get('mutualfund'), holdings.get('insider')
    if not any(df is not None and not df.empty for df in [mh, inst, mf, insider]):
        st.info("ℹ️ Ownership & insider holdings data is temporarily rate-limited by Yahoo Finance on this request. Click **🔄 Refresh Current Price** at the bottom to reload.")
        return
    step = 1
    if mh is not None and not mh.empty:
        st.markdown(f"**{step}. Major Holders Summary**")
        step += 1
        try:
            data = mh.iloc[:, 0].to_dict()
            insiders, institutions, float_held, institutions_count = data.get('insidersPercentHeld'), data.get('institutionsPercentHeld'), data.get('institutionsFloatPercentHeld'), data.get('institutionsCount')
            if any(v is not None for v in [insiders, institutions, float_held, institutions_count]):
                if insiders is not None: st.write(f"- **{insiders * 100:.3f}%** of Shares Held by Insiders")
                if institutions is not None: st.write(f"- **{institutions * 100:.3f}%** of Shares Held by Institutions")
                if float_held is not None: st.write(f"- **{float_held * 100:.3f}%** of Float Held by Institutions")
                if institutions_count is not None: st.write(f"- **{int(institutions_count)}** Institutions Holding Shares")
            else:
                st.dataframe(mh, use_container_width=True)
        except Exception:
            st.dataframe(mh, use_container_width=True)
    if inst is not None and not inst.empty:
        st.markdown(f"**{step}. Top Institutional Holders**")
        step += 1
        st.dataframe(inst, use_container_width=True, hide_index=True)
    if mf is not None and not mf.empty:
        st.markdown(f"**{step}. Top Mutual Fund Holders**")
        step += 1
        st.dataframe(mf, use_container_width=True, hide_index=True)
    if insider is not None and not insider.empty:
        st.markdown(f"**{step}. Recent Insider Transactions**")
        step += 1
        clean_insider = insider.head(15).copy().dropna(axis=1, how='all')
        if 'URL' in clean_insider.columns and clean_insider['URL'].astype(str).str.strip().eq('').all():
            clean_insider = clean_insider.drop(columns=['URL'])
        fx_rate, curr_code, is_subunit = (fast_data or {}).get('fx_rate'), (fast_data or {}).get('currency', 'USD'), (fast_data or {}).get('is_subunit', False)
        major_code = curr_code.upper() if is_subunit else curr_code
        major_fx = (fx_rate / 100.0) if (is_subunit and fx_rate) else fx_rate
        major_sym, trade_sym = get_currency_symbol(major_code, False), get_currency_symbol(curr_code, False)
        md_major_sym = get_currency_symbol(major_code, True)
        if curr_code.upper() != 'USD' and fx_rate is not None and fx_rate > 0:
            st.caption(f"💱 Converted dynamically from USD at live rate: **1 USD = {md_major_sym}{major_fx:.2f}**")
            if 'Value' in clean_insider.columns:
                clean_insider[f'Value ({major_sym.strip()})'] = clean_insider['Value'].apply(lambda v: f"{major_sym}{v * major_fx:,.2f}" if pd.notnull(v) and isinstance(v, (int, float)) else "N/A")
                clean_insider = clean_insider.drop(columns=['Value'])
            if 'Text' in clean_insider.columns:
                clean_insider['Text'] = clean_insider['Text'].apply(lambda txt: re.sub(r'(at price\s+)(\d+(?:\.\d+)?)', lambda m: f"{m.group(1)}{trade_sym}{float(m.group(2)) * fx_rate:,.2f}", txt) if isinstance(txt, str) else txt)
        elif curr_code.upper() != 'USD':
            st.caption("ℹ️ Note: Yahoo Finance reports per-share prices and values in this table in USD.")
        st.dataframe(clean_insider, use_container_width=True, hide_index=True)

def print_share_liquidity(hist, info, fast_data, holdings, period_label):
    st.subheader(f"🌊 Outside Share Liquidity & Free-Float Supply ({period_label})")
    curr_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
    is_subunit = (fast_data or {}).get('is_subunit', False)
    major_price = (curr_price / 100.0) if (is_subunit and curr_price) else curr_price
    market_cap = info.get('marketCap') or fast_data.get('marketCap')
    total_shares = info.get('sharesOutstanding') or fast_data.get('shares')
    if not total_shares and market_cap and major_price and major_price > 0:
        total_shares = market_cap / major_price
    if not total_shares or total_shares <= 0:
        st.info("Share count data unavailable for this ticker to compute free-float liquidity.")
        return
    insiders_pct, inst_pct, mh = None, None, holdings.get('major')
    if mh is not None and not mh.empty:
        try:
            data = mh.iloc[:, 0].to_dict()
            insiders_pct, inst_pct = data.get('insidersPercentHeld'), data.get('institutionsPercentHeld')
        except Exception:
            pass
    raw_float = info.get('floatShares')
    has_float_data = (raw_float is not None) or (insiders_pct is not None)
    float_shares = raw_float or (total_shares * (1.0 - insiders_pct) if insiders_pct is not None else total_shares)
    insider_shares = max(total_shares - float_shares, 0)
    inst_shares = (total_shares * inst_pct) if inst_pct is not None else None
    retail_open_shares = max(float_shares - inst_shares, 0) if inst_shares is not None else None
    latest_vol, avg_vol, total_period_vol = float(hist['Volume'].iloc[-1]), float(hist['Volume'].mean()), float(hist['Volume'].sum())
    zero_vol_days = int((hist['Volume'] == 0).sum())
    if avg_vol >= 500_000 and float_shares >= 5_000_000 and zero_vol_days == 0:
        st.success("**Retail Execution Rating:** 🟢 **High Liquidity (Instant Execution)** — Deep public order book; retail orders buy/sell immediately during market hours with tight spreads.")
    elif avg_vol >= 50_000 and zero_vol_days <= 1:
        st.warning("**Retail Execution Rating:** 🟡 **Moderate Liquidity (Good Execution)** — Adequate daily volume for retail orders, though large market orders may see slight slippage.")
    else:
        st.error("**Retail Execution Rating:** 🔴 **Low / Thin Liquidity Warning** — Low daily volume or locked circuit sessions; use **Limit Orders** and expect slower fills.")
    is_inr = ((fast_data or {}).get('currency') or '').upper() == 'INR'
    def _fmt_shares(num):
        if is_inr:
            if num >= 1e7: return f"{num / 1e7:,.2f} Cr ({num:,.0f})"
            if num >= 1e5: return f"{num / 1e5:,.2f} L ({num:,.0f})"
        else:
            if num >= 1e9: return f"{num / 1e9:,.2f} B ({num:,.0f})"
            if num >= 1e6: return f"{num / 1e6:,.2f} M ({num:,.0f})"
        return f"{num:,.0f}"
    if has_float_data:
        lines = [
            f"- **Total Issued Shares:** **{_fmt_shares(total_shares)}**",
            f"- **Locked-in Promoter / Insider Shares:** **{_fmt_shares(insider_shares)}** ({(insider_shares / total_shares) * 100:.2f}%)",
            f"- **Outside Free-Float Shares (Tradable Pool):** **{_fmt_shares(float_shares)}** ({(float_shares / total_shares) * 100:.2f}% of company)",
        ]
    else:
        lines = [
            f"- **Total Issued Shares:** **{_fmt_shares(total_shares)}**",
            f"- **Locked-in Promoter / Insider Shares:** *Temporarily unavailable from Yahoo Finance*",
            f"- **Outside Free-Float Shares (Tradable Pool):** *Showing total issued pool (**{_fmt_shares(total_shares)}**) while insider split is rate-limited*",
        ]
    if retail_open_shares is not None:
        lines.append(f"- **Non-Institutional Public / Retail Float:** **{_fmt_shares(retail_open_shares)}** (excluding institutional holdings)")
    lines.append(f"- **Daily Liquid Share Rotation:** **{int(latest_vol):,}** shares traded today (**{(latest_vol / float_shares) * 100:.3f}%** of outside free-float shares; {period_label} daily avg: **{(avg_vol / float_shares) * 100:.3f}%**).")
    lines.append(f"- **Cumulative {period_label} Shares Traded:** **{int(total_period_vol):,}** shares (**{(total_period_vol / float_shares) * 100:.2f}%** of total outside float rotated over {period_label}).")
    if avg_vol > 0:
        lines.append(f"- **Full Float Turnover Time:** At current average volume, it takes **~{float_shares / avg_vol:,.0f} trading days** for the entire outside free-float to rotate once.")
    st.markdown("\n".join(lines))
def compute_support_resistance(hist):
    last = hist.iloc[-1]
    prev = hist.iloc[-2] if len(hist) >= 2 else last
    pivot = (prev['High'] + prev['Low'] + prev['Close']) / 3.0
    r1 = (2 * pivot) - prev['Low']
    s1 = (2 * pivot) - prev['High']
    r2 = pivot + (prev['High'] - prev['Low'])
    s2 = pivot - (prev['High'] - prev['Low'])
    return {
        'Swing Resistance (Period High)': float(hist['High'].max()),
        'Resistance 2 (R2)': float(r2),
        'Resistance 1 (R1)': float(r1),
        'Pivot Point (P)': float(pivot),
        'Support 1 (S1)': float(s1),
        'Support 2 (S2)': float(s2),
        'Swing Support (Period Low)': float(hist['Low'].min()),
    }

def plot_support_resistance_section(hist, period_label, currency_symbol):
    levels = compute_support_resistance(hist)
    curr_price = float(hist['Close'].iloc[-1])
    plain_sym = currency_symbol.replace(r'\$', '$')
    st.subheader(f"🎯 Key Support & Resistance Levels ({period_label})")
    rows = []
    for label, val in levels.items():
        diff_pct = ((val - curr_price) / curr_price) * 100
        zone = "Resistance (Above Price)" if val > curr_price else ("Support (Below Price)" if val < curr_price else "At Current Price")
        rows.append({"Level": label, "Price": f"{plain_sym}{val:,.2f}", "Distance from Current": f"{diff_pct:+.2f}%", "Zone": zone})
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

def plot_candlestick_chart(hist, period_label, currency_symbol):
    levels = compute_support_resistance(hist)
    fig = go.Figure(data=[go.Candlestick(x=hist.index, open=hist['Open'], high=hist['High'], low=hist['Low'], close=hist['Close'], name='Price')])
    sr_lines = [
        (levels['Swing Resistance (Period High)'], 'red', 'dash', f"Resistance ({levels['Swing Resistance (Period High)']:.2f})"),
        (levels['Resistance 1 (R1)'], 'orange', 'dot', f"R1 ({levels['Resistance 1 (R1)']:.2f})"),
        (levels['Support 1 (S1)'], 'limegreen', 'dot', f"S1 ({levels['Support 1 (S1)']:.2f})"),
        (levels['Swing Support (Period Low)'], 'green', 'dash', f"Support ({levels['Swing Support (Period Low)']:.2f})"),
    ]
    for y_val, col, dash_style, lbl in sr_lines:
        fig.add_hline(y=y_val, line_dash=dash_style, line_color=col, annotation_text=lbl, annotation_position="top left")
    fig.update_layout(title=f"Candlestick Chart with Support & Resistance ({period_label})", xaxis_title="Date", yaxis_title="Price", xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, use_container_width=True)
    start_price, end_price = hist['Open'].iloc[0], hist['Close'].iloc[-1]
    pct_change = ((end_price - start_price) / start_price) * 100
    green_days, red_days = int((hist['Close'] >= hist['Open']).sum()), int((hist['Close'] < hist['Open']).sum())
    st.markdown(
        f"**📝 {period_label} Price Action & Support/Resistance Summary:**\n"
        f"- Over the **{period_label}** window, the stock **{'gained' if pct_change >= 0 else 'declined'} by {abs(pct_change):.2f}%** (from **{currency_symbol}{start_price:.2f}** to **{currency_symbol}{end_price:.2f}**).\n"
        f"- **Key Resistance Overhead:** Immediate **R1** at **{currency_symbol}{levels['Resistance 1 (R1)']:.2f}** and Period High at **{currency_symbol}{levels['Swing Resistance (Period High)']:.2f}**.\n"
        f"- **Key Support Below:** Immediate **S1** at **{currency_symbol}{levels['Support 1 (S1)']:.2f}** and Period Low at **{currency_symbol}{levels['Swing Support (Period Low)']:.2f}**.\n"
        f"- **Session Breadth:** **{green_days}** bullish (green) sessions vs. **{red_days}** bearish (red) sessions out of {len(hist)} trading days."
    )

def plot_sma_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['Close'], label='Close', color='blue')
    ax.plot(hist.index, hist['SMA20'], label='SMA 20', color='green')
    ax.plot(hist.index, hist['SMA50'], label='SMA 50', color='red')
    ax.axhline(hist['High'].max(), color='darkred', linestyle='--', linewidth=1, label=f"Resistance ({hist['High'].max():.2f})")
    ax.axhline(hist['Low'].min(), color='darkgreen', linestyle='--', linewidth=1, label=f"Support ({hist['Low'].min():.2f})")
    ax.set_title(f"Price History with SMA & Support/Resistance ({period_label})")
    ax.legend(fontsize=8); ax.grid(True); fig.autofmt_xdate(); st.pyplot(fig); plt.close(fig)
    curr_close, sma20, sma50 = hist['Close'].iloc[-1], hist['SMA20'].dropna(), hist['SMA50'].dropna()
    lines = [f"**📝 {period_label} Moving Average (SMA) Analysis:**"]
    if not sma20.empty:
        pos20 = "above" if curr_close > sma20.iloc[-1] else "below"
        lines.append(f"- Current price (**{currency_symbol}{curr_close:.2f}**) is trading **{pos20}** the 20-period SMA (**{currency_symbol}{sma20.iloc[-1]:.2f}**).")
    if not sma50.empty:
        pos50 = "above" if curr_close > sma50.iloc[-1] else "below"
        lines.append(f"- Current price is **{pos50}** the 50-period SMA (**{currency_symbol}{sma50.iloc[-1]:.2f}**).")
        if not sma20.empty:
            lines.append(f"- **Trend Structure:** {'Bullish Alignment (SMA 20 > SMA 50)' if sma20.iloc[-1] > sma50.iloc[-1] else 'Bearish Alignment (SMA 20 < SMA 50)'} at the end of the **{period_label}** window.")
    st.markdown("\n".join(lines))

def plot_volume_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.bar(hist.index, hist['Volume'], color='gray')
    ax.set_title(f"Trading Volume ({period_label})")
    fig.autofmt_xdate(); st.pyplot(fig); plt.close(fig)
    avg_vol, max_idx = hist['Volume'].mean(), hist['Volume'].idxmax()
    latest_vol, latest_price = hist['Volume'].iloc[-1], hist['Close'].iloc[-1]
    vol_ratio = (latest_vol / avg_vol) if avg_vol > 0 else 1.0
    st.markdown(f"**📝 {period_label} Volume Activity Summary:**\n- **Average Daily Volume:** **{int(avg_vol):,}** shares over the **{period_label}** period.\n- **Latest Session Volume:** **{int(latest_vol):,}** shares at **{currency_symbol}{latest_price:.2f}** ({vol_ratio:.2f}x of period average).\n- **Peak Volume Spike:** **{int(hist.loc[max_idx, 'Volume']):,}** shares recorded on **{max_idx.strftime('%b %d, %Y')}** at **{currency_symbol}{hist.loc[max_idx, 'Close']:.2f}**.")

def plot_rsi_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['RSI'], color='purple')
    ax.axhline(70, color='red', linestyle='--', label='Overbought'); ax.axhline(30, color='green', linestyle='--', label='Oversold')
    ax.set_title(f"RSI ({period_label})"); ax.legend(); fig.autofmt_xdate(); st.pyplot(fig); plt.close(fig)
    rsi_valid = hist['RSI'].dropna()
    if not rsi_valid.empty:
        curr_rsi, curr_price = rsi_valid.iloc[-1], hist['Close'].iloc[-1]
        min_idx, max_idx = rsi_valid.idxmin(), rsi_valid.idxmax()
        zone = "Overbought (> 70)" if curr_rsi > 70 else ("Oversold (< 30)" if curr_rsi < 30 else ("Bullish Momentum Zone (50–70)" if curr_rsi >= 50 else "Bearish / Weak Momentum Zone (30–50)"))
        st.markdown(f"**📝 {period_label} RSI Momentum Summary:**\n- **Current RSI (14):** **{curr_rsi:.2f}** at stock price **{currency_symbol}{curr_price:.2f}** — currently in the **{zone}**.\n- **{period_label} RSI Low:** **{rsi_valid.loc[min_idx]:.2f}** when stock traded at **{currency_symbol}{hist.loc[min_idx, 'Close']:.2f}** ({min_idx.strftime('%b %d, %Y')}).\n- **{period_label} RSI High:** **{rsi_valid.loc[max_idx]:.2f}** when stock traded at **{currency_symbol}{hist.loc[max_idx, 'Close']:.2f}** ({max_idx.strftime('%b %d, %Y')}).\n- **{period_label} Average RSI:** **{rsi_valid.mean():.2f}**.")

def plot_macd_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['MACD'], label='MACD', color='black'); ax.plot(hist.index, hist['Signal'], label='Signal Line', color='orange')
    ax.axhline(0, color='gray', linestyle='--'); ax.set_title(f"MACD Indicator ({period_label})"); ax.legend(); fig.autofmt_xdate(); st.pyplot(fig); plt.close(fig)
    macd_valid = hist[['MACD', 'Signal', 'Close']].dropna()
    if not macd_valid.empty:
        curr_macd, curr_sig, curr_price = macd_valid['MACD'].iloc[-1], macd_valid['Signal'].iloc[-1], macd_valid['Close'].iloc[-1]
        diff = curr_macd - curr_sig
        bullish_pct = ((macd_valid['MACD'] > 0).sum() / len(macd_valid)) * 100
        spread = macd_valid['MACD'] - macd_valid['Signal']
        crossovers = spread[(spread > 0) != (spread.shift(1) > 0)].iloc[1:]
        if not crossovers.empty:
            c_idx = crossovers.index[-1]
            c_type = "Bullish Crossover" if crossovers.iloc[-1] > 0 else "Bearish Crossover"
            c_price = macd_valid.loc[c_idx, 'Close']
            c_note = f"- **Latest Crossover:** **{c_type}** occurred on **{c_idx.strftime('%b %d, %Y')}** at **{currency_symbol}{c_price:.2f}** (stock is **{((curr_price - c_price) / c_price) * 100:+.2f}%** since then at **{currency_symbol}{curr_price:.2f}**)."
        else:
            c_note = f"- **Latest Crossover:** No crossover occurred within the **{period_label}** window (current stock price: **{currency_symbol}{curr_price:.2f}**)."
        st.markdown(f"**📝 {period_label} MACD Trend & Momentum Summary:**\n- **Current Readings (at {currency_symbol}{curr_price:.2f}):** MACD Line at **{curr_macd:.4f}** vs. Signal Line at **{curr_sig:.4f}** (Histogram spread: **{diff:+.4f}**).\n{c_note}\n- **{period_label} Regime:** The MACD line spent **{bullish_pct:.1f}%** of the **{period_label}** timeframe in positive territory (> 0).\n- **Immediate Signal:** {'Bullish momentum (MACD above Signal)' if diff > 0 else 'Bearish momentum (MACD below Signal)'}.")

def explain_macd_difference(macd_series, signal_series, period_label, currency_symbol, curr_price):
    diff = macd_series.iloc[-1] - signal_series.iloc[-1]
    prev_diff = macd_series.iloc[-2] - signal_series.iloc[-2] if len(macd_series) >= 2 else diff
    shift_word = "strengthening" if abs(diff) > abs(prev_diff) else "narrowing"
    st.subheader(f"📊 MACD - Signal Line Difference ({period_label})")
    st.write(
        f"Current difference between MACD and Signal Line at **{currency_symbol}{curr_price:.2f}**: "
        f"**{diff:.4f}** (spread is **{shift_word}** compared to the prior session's **{prev_diff:.4f}**)."
    )

### Block 8 of 8: Main App Execution & Entry Point
def main():
    st.sidebar.title("📋 Stock Controls")
    symbol = st.sidebar.text_input("Stock Symbol (e.g., AAPL, RELIANCE.NS):", value="RELIANCE.NS").strip().upper()
    if ":" in symbol:
        gf_map = {":VIE": ".VI", ":BRN": ".BR", ":NSE": ".NS", ":BOM": ".BO", ":LON": ".L", ":FRA": ".F", ":TYO": ".T", ":HKG": ".HK"}
        for k, v in gf_map.items():
            if symbol.endswith(k):
                symbol = symbol.replace(k, v)
                break
    period = st.sidebar.selectbox("Time Period", ['1d', '5d', '1mo', '3mo', '6mo', '1y', '2y', '5y', '10y', 'ytd', 'max'], index=3)
    if "stock_analysis_loaded" not in st.session_state:
        st.session_state.stock_analysis_loaded = False
    if st.sidebar.button("📥 Fetch Stock Data"):
        st.session_state.stock_analysis_loaded = True
    st.title("📊 Welcome to Stock Analysis Tool")
    if st.session_state.stock_analysis_loaded and symbol:
        hist, info, fast_data, holdings, error = fetch_cached_stock_bundle(symbol, period)
        if error:
            st.error(error)
            return
        period_label = get_period_label(period)
        long_name = info.get('longName') or info.get('shortName') or symbol
        currency = fast_data.get('currency') or info.get('currency') or 'USD'
        is_subunit = fast_data.get('is_subunit', False)
        currency_symbol = get_currency_symbol(currency)
        major_symbol = get_currency_symbol(currency.upper()) if is_subunit else currency_symbol
        current_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
        market_cap = info.get('marketCap') or fast_data.get('marketCap')
        volume = info.get('volume') or fast_data.get('lastVolume') or int(hist['Volume'].iloc[-1])
        pe_val, dte_val = info.get('trailingPE'), info.get('debtToEquity')
        book_value, eps, roe_yahoo = info.get("bookValue"), info.get('trailingEps'), info.get('returnOnEquity')
        calculated_roe = ((eps / book_value) * 100 if (eps and book_value) else 0) if (roe_yahoo is None or roe_yahoo == 0) else (roe_yahoo * 100)
        dividend_yield = info.get('dividendYield')
        dividend_yield_pct = f"{(dividend_yield if dividend_yield > 0.25 else dividend_yield * 100):.2f}%" if isinstance(dividend_yield, (int, float)) and dividend_yield > 0 else "N/A"
        op_margin = info.get('operatingMargins')
        formatted_time = format_close_time(hist.index[-1], fast_data.get('meta'))
        st.subheader(f"🏢 {long_name} ({symbol})")
        st.markdown(
            f"- **Current Price:** {currency_symbol}{current_price:.2f}\n"
            f"- **{formatted_time}**\n"
            f"- **Market Cap:** {f'{major_symbol}{market_cap / 1e12:.2f} T' if market_cap else 'N/A'}\n"
            f"- **P/E Ratio:** {f'{pe_val:.2f}' if isinstance(pe_val, (int, float)) else 'N/A'}\n"
            f"- **Dividend Yield:** {dividend_yield_pct}\n"
            f"- **Volume:** {f'{volume:,}' if volume else 'N/A'}\n"
            f"- **Book Value:** {f'{major_symbol}{book_value:.2f}' if isinstance(book_value, (int, float)) else 'N/A'}\n"
            f"- **EPS (TTM):** {f'{major_symbol}{eps:.2f}' if isinstance(eps, (int, float)) else 'N/A'}\n"
            f"- **ROE:** {f'{calculated_roe:.2f}%' if calculated_roe != 0 else 'N/A'}\n"
            f"- **Debt to Equity:** {f'{dte_val:.2f}%' if isinstance(dte_val, (int, float)) else 'N/A'}\n"
            f"- **Operating Margin:** {f'{op_margin * 100:.2f}%' if op_margin is not None else 'N/A'}"
        )
        st.info(generate_signal(hist['RSI'], hist['MACD'], hist['Signal']))
        trend_text, trend_color = get_long_term_macd_trend(hist['MACD'])
        st.markdown(f"<h4 style='color:{trend_color}'>{trend_text}</h4>", unsafe_allow_html=True)
        print_all_holdings(holdings, fast_data)
        print_share_liquidity(hist, info, fast_data, holdings, period_label)
        st.subheader(f"🕯️ Candlestick Chart ({period_label})")
        plot_candlestick_chart(hist, period_label, currency_symbol)
        plot_support_resistance_section(hist, period_label, currency_symbol)
        st.subheader(f"📈 Price History with SMA ({period_label})")
        plot_sma_chart(hist, period_label, currency_symbol)
        st.subheader(f"📊 Volume Chart ({period_label})")
        plot_volume_chart(hist, period_label, currency_symbol)
        st.subheader(f"📉 RSI Indicator ({period_label})")
        plot_rsi_chart(hist, period_label, currency_symbol)
        st.subheader(f"📈 MACD Indicator ({period_label})")
        plot_macd_chart(hist, period_label, currency_symbol)
        explain_macd_difference(hist['MACD'], hist['Signal'], period_label, currency_symbol, current_price)
        col1, col2 = st.columns(2)
        with col1:
            st.download_button("📥 Download Historical Data", data=hist.to_csv(), file_name=f"{symbol}_{period}_data.csv", mime='text/csv')
        with col2:
            LANGUAGES = {
                "English": "en",
                "हिन्दी (Hindi)": "hi",
                "తెలుగు (Telugu)": "te",
                "தமிழ் (Tamil)": "ta",
                "ಕನ್ನಡ (Kannada)": "kn",
                "मराठी (Marathi)": "mr",
            }
            selected_lang = st.selectbox("🌐 PDF Language", list(LANGUAGES.keys()), key="pdf_lang_select")
            lang_code = LANGUAGES[selected_lang]

            # 👇👇👇 ADD THESE 6 LINES TO SEE THE EXACT ERROR ON SCREEN 👇👇👇
            if lang_code != "en":
                try:
                    from deep_translator import GoogleTranslator
                    test_tr = GoogleTranslator(source="en", target=lang_code).translate("Stock Report")
                    st.caption(f"✅ Translator active: {test_tr}")
                except Exception as tr_err:
                    st.error(f"❌ Translation failed: {tr_err}")

            pdf_bytes = generate_stock_pdf_bytes(
                symbol, long_name, period, period_label, formatted_time,
                currency_symbol, major_symbol, current_price, market_cap,
                pe_val, dividend_yield_pct, volume, book_value, eps,
                calculated_roe, dte_val, op_margin,
                generate_signal(hist['RSI'], hist['MACD'], hist['Signal']),
                trend_text, hist, info=info, fast_data=fast_data, holdings=holdings,
                lang_code=lang_code,
            )
            st.download_button(
                label=f"📄 Download PDF ({selected_lang})",
                data=pdf_bytes,
                file_name=f"{symbol}_{period}_{lang_code}_report.pdf",
                mime="application/pdf",
            )
        if st.button("🔄 Refresh Current Price"):
            st.cache_data.clear()
            st.rerun()

if __name__ == "__main__":
    main()
