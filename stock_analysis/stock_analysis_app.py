import streamlit as st
import yfinance as yf
import pandas as pd
import matplotlib.pyplot as plt
import plotly.graph_objects as go
import ta
import pytz
import re
import requests
from datetime import datetime, time

try:
    st.set_page_config(page_title="📈 Stock Analysis App", layout="wide")
except st.errors.StreamlitAPIException:
    pass

# ------------------- Utilities -------------------

def get_currency_symbol(currency_code, symbol=""):
    if not currency_code:
        currency_code = 'INR' if symbol.upper().endswith(('.NS', '.BO')) else 'USD'
    symbols = {'INR': '₹', 'USD': r'\$', 'EUR': '€', 'GBP': '£', 'JPY': '¥'}
    return symbols.get(currency_code, r'\$')

def get_period_label(period):
    labels = {
        '1d': '1-Day',
        '5d': '5-Day',
        '1mo': '1-Month',
        '3mo': '3-Month',
        '6mo': '6-Month',
        '1y': '1-Year',
        '2y': '2-Year',
        '5y': '5-Year',
        '10y': '10-Year',
        'ytd': 'Year-to-Date (YTD)',
        'max': 'All-Time (Max)'
    }
    return labels.get(period, period)

def get_live_fx_rate(target_currency):
    """Fetches 100% dynamic USD -> target_currency exchange rate with zero hardcoded fallbacks."""
    if not target_currency or target_currency.upper() == 'USD':
        return 1.0

    target = target_currency.upper()

    try:
        fx_hist = yf.Ticker(f"USD{target}=X").history(period="5d")
        if fx_hist is not None and not fx_hist.empty:
            rate = float(fx_hist['Close'].dropna().iloc[-1])
            if rate > 0:
                return rate
    except Exception:
        pass

    try:
        resp = requests.get("https://er-api.com", timeout=5)
        if resp.status_code == 200:
            rate = resp.json().get("rates", {}).get(target)
            if rate and float(rate) > 0:
                return float(rate)
    except Exception:
        pass

    return None

def format_close_time(last_date, symbol):
    try:
        symbol_lower = symbol.lower()
        if symbol_lower.endswith(('.ns', '.bo')):
            local_tz = pytz.timezone('Asia/Kolkata')
            close_time = time(15, 30)
        elif symbol_lower.endswith('.hk'):
            local_tz = pytz.timezone('Asia/Hong_Kong')
            close_time = time(16, 0)
        else:
            local_tz = pytz.timezone('US/Eastern')
            close_time = time(16, 0)

        dt_naive = datetime.combine(last_date.date(), close_time)
        dt_localized = local_tz.localize(dt_naive)
        offset = dt_localized.strftime('%z')
        offset_formatted = f"GMT{offset[:3]}:{offset[3:]}"
        return f"At close: {dt_localized.strftime('%B %d at %I:%M:%S %p')} {offset_formatted}"
    except Exception as e:
        return f"At close: (time formatting unavailable: {e})"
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

def extract_fundamentals_fallback(stock, current_price, market_cap, shares_outstanding, last_trade_date):
    """Computes fundamental metrics & trailing dividend yield when stock.info is blocked."""
    derived = {}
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
                derived['dividendYield'] = float((ttm_divs / current_price) * 100)
    except Exception:
        pass

    try:
        q_inc = stock.quarterly_income_stmt
        a_inc = stock.income_stmt
        q_bal = stock.quarterly_balance_sheet
        a_bal = stock.balance_sheet

        net_income = _get_row_val(q_inc, ['Net Income', 'Net Income Common Stockholders'], sum_cols=4)
        if net_income is None:
            net_income = _get_row_val(a_inc, ['Net Income', 'Net Income Common Stockholders'], col_idx=0)

        op_income = _get_row_val(q_inc, ['Operating Income', 'EBIT'], sum_cols=4)
        if op_income is None:
            op_income = _get_row_val(a_inc, ['Operating Income', 'EBIT'], col_idx=0)

        revenue = _get_row_val(q_inc, ['Total Revenue', 'Operating Revenue'], sum_cols=4)
        if revenue is None:
            revenue = _get_row_val(a_inc, ['Total Revenue', 'Operating Revenue'], col_idx=0)

        bal = q_bal if (q_bal is not None and not q_bal.empty) else a_bal
        equity = _get_row_val(bal, ['Stockholders Equity', 'Total Equity Gross Minority Interest', 'Common Stock Equity'])
        total_debt = _get_row_val(bal, ['Total Debt', 'Long Term Debt And Capital Lease Obligation', 'Long Term Debt'])
        shares = shares_outstanding or _get_row_val(bal, ['Ordinary Shares Number', 'Share Issued'])
        if not shares and market_cap and current_price:
            shares = market_cap / current_price

        eps = _get_row_val(q_inc, ['Diluted EPS', 'Basic EPS'], sum_cols=4)
        if eps is None:
            eps = _get_row_val(a_inc, ['Diluted EPS', 'Basic EPS'], col_idx=0)
        if eps is None and net_income is not None and shares:
            eps = net_income / shares

        if eps is not None:
            derived['trailingEps'] = round(eps, 2)
            if eps > 0 and current_price:
                derived['trailingPE'] = round(current_price / eps, 2)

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
        info = stock.info or {}
    except Exception:
        info = {}

    fast_data = {}
    try:
        fi = stock.fast_info
        fast_data = {
            'currency': getattr(fi, 'currency', None),
            'marketCap': getattr(fi, 'market_cap', None),
            'lastPrice': getattr(fi, 'last_price', None),
            'lastVolume': getattr(fi, 'last_volume', None),
            'shares': getattr(fi, 'shares', None),
        }
    except Exception:
        pass

    stock_currency = info.get('currency') or fast_data.get('currency') or ('INR' if symbol.upper().endswith(('.NS', '.BO')) else 'USD')
    fast_data['currency'] = stock_currency
    fast_data['fx_rate'] = get_live_fx_rate(stock_currency)

    current_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
    market_cap = info.get('marketCap') or fast_data.get('marketCap')
    if not info.get('trailingPE') or not info.get('trailingEps') or not info.get('dividendYield'):
        derived = extract_fundamentals_fallback(
            stock, current_price, market_cap, fast_data.get('shares'), hist.index[-1]
        )
        for k, v in derived.items():
            if info.get(k) is None:
                info[k] = v

    holdings = {}
    for key, attr in [
        ('major', 'major_holders'),
        ('institutional', 'institutional_holders'),
        ('mutualfund', 'mutualfund_holders'),
        ('insider', 'insider_transactions'),
    ]:
        try:
            df = getattr(stock, attr)
            holdings[key] = df if (df is not None and not df.empty) else None
        except Exception:
            holdings[key] = None

    return hist, info, fast_data, holdings, None
def print_all_holdings(holdings, fast_data=None):
    st.subheader("🏛️ Stock Ownership & Holdings Breakdown")
    mh = holdings.get('major')
    inst = holdings.get('institutional')
    mf = holdings.get('mutualfund')
    insider = holdings.get('insider')

    has_any = any(df is not None and not df.empty for df in [mh, inst, mf, insider])
    if not has_any:
        st.info("No major, institutional, mutual fund, or insider holdings data available for this ticker.")
        return

    step = 1

    if mh is not None and not mh.empty:
        st.markdown(f"**{step}. Major Holders Summary**")
        step += 1
        try:
            data = mh.iloc[:, 0].to_dict()
            insiders = data.get('insidersPercentHeld')
            institutions = data.get('institutionsPercentHeld')
            float_held = data.get('institutionsFloatPercentHeld')
            institutions_count = data.get('institutionsCount')

            if any(v is not None for v in [insiders, institutions, float_held, institutions_count]):
                if insiders is not None:
                    st.write(f"- **{insiders * 100:.3f}%** of Shares Held by Insiders")
                if institutions is not None:
                    st.write(f"- **{institutions * 100:.3f}%** of Shares Held by Institutions")
                if float_held is not None:
                    st.write(f"- **{float_held * 100:.3f}%** of Float Held by Institutions")
                if institutions_count is not None:
                    st.write(f"- **{int(institutions_count)}** Institutions Holding Shares")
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

        fx_rate = (fast_data or {}).get('fx_rate')
        curr_code = (fast_data or {}).get('currency', 'USD')
        curr_sym = get_currency_symbol(curr_code)

        if curr_code != 'USD' and fx_rate is not None and fx_rate > 0:
            st.caption(f"💱 Converted dynamically from USD at live rate: **1 USD = {curr_sym}{fx_rate:.2f}**")
            if 'Value' in clean_insider.columns:
                clean_insider[f'Value ({curr_sym})'] = clean_insider['Value'].apply(
                    lambda v: f"{curr_sym}{v * fx_rate:,.2f}" if pd.notnull(v) and isinstance(v, (int, float)) else "N/A"
                )
                clean_insider = clean_insider.drop(columns=['Value'])

            if 'Text' in clean_insider.columns:
                def _convert_price_text(txt):
                    if not isinstance(txt, str):
                        return txt
                    return re.sub(
                        r'(at price\s+)(\d+(?:\.\d+)?)',
                        lambda m: f"{m.group(1)}{curr_sym}{float(m.group(2)) * fx_rate:,.2f}",
                        txt
                    )
                clean_insider['Text'] = clean_insider['Text'].apply(_convert_price_text)
        elif curr_code != 'USD':
            st.caption("ℹ️ Note: Yahoo Finance reports per-share prices and values in this table in USD.")

        st.dataframe(clean_insider, use_container_width=True, hide_index=True)

    with st.expander("📘 Learn More about Stock Holdings"):
        st.markdown("""
        **Stock Holdings** show who owns the company's shares and recent insider activity:
        - **Insiders:** Company executives, directors, and key employees holding shares.
        - **Institutions:** Large investment banks, hedge funds, and pension funds.
        - **Mutual Funds:** Pooled retail/institutional funds holding the stock.
        - **Float:** Shares available for public trading (excluding locked-in insider shares).
        """)

def print_share_liquidity(hist, info, fast_data, holdings, period_label):
    st.subheader(f"🌊 Outside Share Liquidity & Free-Float Supply ({period_label})")

    curr_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
    market_cap = info.get('marketCap') or fast_data.get('marketCap')
    total_shares = info.get('sharesOutstanding') or fast_data.get('shares')
    if not total_shares and market_cap and curr_price and curr_price > 0:
        total_shares = market_cap / curr_price

    if not total_shares or total_shares <= 0:
        st.info("Share count data unavailable for this ticker to compute free-float liquidity.")
        return

    insiders_pct = None
    inst_pct = None
    mh = holdings.get('major')
    if mh is not None and not mh.empty:
        try:
            data = mh.iloc[:, 0].to_dict()
            insiders_pct = data.get('insidersPercentHeld')
            inst_pct = data.get('institutionsPercentHeld')
        except Exception:
            pass

    float_shares = info.get('floatShares')
    if not float_shares and insiders_pct is not None:
        float_shares = total_shares * (1.0 - insiders_pct)
    elif not float_shares:
        float_shares = total_shares

    insider_shares = total_shares - float_shares
    inst_shares = (total_shares * inst_pct) if inst_pct is not None else None
    retail_open_shares = max(float_shares - inst_shares, 0) if inst_shares is not None else None

    latest_vol = float(hist['Volume'].iloc[-1])
    avg_vol = float(hist['Volume'].mean())
    total_period_vol = float(hist['Volume'].sum())
    zero_vol_days = int((hist['Volume'] == 0).sum())

    float_turnover_today = (latest_vol / float_shares) * 100
    float_turnover_avg = (avg_vol / float_shares) * 100
    days_to_turn_float = (float_shares / avg_vol) if avg_vol > 0 else None

    # Retail Order Liquidity Rating
    if avg_vol >= 500_000 and float_shares >= 5_000_000 and zero_vol_days == 0:
        rating_badge = "🟢 **High Liquidity (Instant Execution)** — Deep public order book; retail orders buy/sell immediately during market hours with tight spreads."
    elif avg_vol >= 50_000 and zero_vol_days <= 1:
        rating_badge = "🟡 **Moderate Liquidity (Good Execution)** — Adequate daily volume for retail orders, though large market orders may see slight slippage."
    else:
        rating_badge = "🔴 **Low / Thin Liquidity Warning** — Low daily volume or locked circuit sessions; use **Limit Orders** and expect slower fills."

    st.success(f"**Retail Execution Rating:** {rating_badge}") if avg_vol >= 500_000 else (
        st.warning(f"**Retail Execution Rating:** {rating_badge}") if avg_vol >= 50_000 else st.error(f"**Retail Execution Rating:** {rating_badge}")
    )

    is_inr = (fast_data or {}).get('currency') == 'INR'

    def _fmt_shares(num):
        if is_inr:
            if num >= 1e7:
                return f"{num / 1e7:,.2f} Cr ({num:,.0f})"
            elif num >= 1e5:
                return f"{num / 1e5:,.2f} L ({num:,.0f})"
        else:
            if num >= 1e9:
                return f"{num / 1e9:,.2f} B ({num:,.0f})"
            elif num >= 1e6:
                return f"{num / 1e6:,.2f} M ({num:,.0f})"
        return f"{num:,.0f}"

    lines = [
        f"- **Total Issued Shares:** **{_fmt_shares(total_shares)}**",
        f"- **Locked-in Promoter / Insider Shares:** **{_fmt_shares(insider_shares)}** ({(insider_shares / total_shares) * 100:.2f}%)",
        f"- **Outside Free-Float Shares (Tradable Pool):** **{_fmt_shares(float_shares)}** ({(float_shares / total_shares) * 100:.2f}% of company)",
    ]
    if retail_open_shares is not None:
        lines.append(f"- **Non-Institutional Public / Retail Float:** **{_fmt_shares(retail_open_shares)}** (excluding institutional holdings)")

    lines.extend([
        f"- **Daily Liquid Share Rotation:** **{int(latest_vol):,}** shares traded today (**{float_turnover_today:.3f}%** of outside free-float shares; {period_label} daily avg: **{float_turnover_avg:.3f}%**).",
        f"- **Cumulative {period_label} Shares Traded:** **{int(total_period_vol):,}** shares (**{(total_period_vol / float_shares) * 100:.2f}%** of total outside float rotated over {period_label}).",
    ])
    if days_to_turn_float:
        lines.append(f"- **Full Float Turnover Time:** At current average volume, it takes **~{days_to_turn_float:,.0f} trading days** for the entire outside free-float to rotate once.")

    st.markdown("\n".join(lines))

    with st.expander("📘 Learn More about Outside Share Liquidity"):
        st.markdown("""
        - **Free-Float Shares:** Total shares minus locked-in promoter/insider holdings. This is the actual supply of shares circulating outside in the public market.
        - **Daily Liquid Share Rotation (%):** Shows what fraction of the tradable float changes hands each day. Higher rotation = deeper share liquidity and tighter bid-ask spreads.
        - **Retail Execution Rating:** Flags whether a stock has deep large-cap liquidity (`>= 5L` daily volume) or thin micro-cap liquidity (`< 50K` daily volume) where circuit limits or wide spreads can delay exits.
        """)

def generate_signal(rsi, macd, signal_line):
    try:
        latest_rsi = rsi.iloc[-1]
        latest_macd = macd.iloc[-1]
        latest_signal = signal_line.iloc[-1]

        messages = []
        if latest_rsi < 30:
            messages.append("🔼 RSI suggests the stock may be **oversold**.")
        elif latest_rsi > 70:
            messages.append("🔽 RSI suggests the stock may be **overbought**.")

        if latest_macd > latest_signal:
            messages.append("📈 MACD indicates a **bullish** crossover.")
        else:
            messages.append("📉 MACD indicates a **bearish** crossover.")

        return " ".join(messages)
    except Exception:
        return "Unable to generate signal summary."

def get_long_term_macd_trend(macd_series):
    recent_macd = macd_series.tail(30)
    avg_macd = recent_macd.mean()
    latest_macd = macd_series.iloc[-1]

    if avg_macd < 0 and latest_macd < 0:
        return "📉 Long-Term MACD Trend: **Bearish**", "red"
    elif avg_macd > 0 and latest_macd > 0:
        return "📈 Long-Term MACD Trend: **Bullish**", "green"
    else:
        return "⚖️ Long-Term MACD Trend: **Neutral / Uncertain**", "orange"
# ------------------- Charts with Period-Specific Price & Technical Analysis -------------------

def plot_candlestick_chart(hist, period_label, currency_symbol):
    fig = go.Figure(data=[go.Candlestick(
        x=hist.index,
        open=hist['Open'],
        high=hist['High'],
        low=hist['Low'],
        close=hist['Close']
    )])
    fig.update_layout(title=f"Candlestick Chart ({period_label})", xaxis_title="Date", yaxis_title="Price", xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, use_container_width=True)

    start_price = hist['Open'].iloc[0]
    end_price = hist['Close'].iloc[-1]
    period_high = hist['High'].max()
    period_low = hist['Low'].min()
    pct_change = ((end_price - start_price) / start_price) * 100
    green_days = int((hist['Close'] >= hist['Open']).sum())
    red_days = int((hist['Close'] < hist['Open']).sum())
    direction = "gained" if pct_change >= 0 else "declined"

    st.markdown(f"""
    **📝 {period_label} Price Action Summary:**
    - Over the **{period_label}** window, the stock **{direction} by {abs(pct_change):.2f}%** (from **{currency_symbol}{start_price:.2f}** to **{currency_symbol}{end_price:.2f}**).
    - **Trading Range:** High of **{currency_symbol}{period_high:.2f}** and Low of **{currency_symbol}{period_low:.2f}**.
    - **Session Breadth:** **{green_days}** bullish (green) sessions vs. **{red_days}** bearish (red) sessions out of {len(hist)} trading days.
    """)

    with st.expander("📘 Learn More about Candlestick Charts"):
        st.markdown("""
        Candlestick charts display stock price movements within a specific period:
        - **Body:** Shows open and close prices (green = close > open, red = close < open).
        - **Wicks (Shadows):** Indicate high and low prices.
        They help visualize market sentiment, trends, and reversals.
        """)

def plot_sma_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['Close'], label='Close', color='blue')
    ax.plot(hist.index, hist['SMA20'], label='SMA 20', color='green')
    ax.plot(hist.index, hist['SMA50'], label='SMA 50', color='red')
    ax.set_title(f"Price History with SMA ({period_label})")
    ax.legend()
    ax.grid(True)
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    curr_close = hist['Close'].iloc[-1]
    sma20 = hist['SMA20'].dropna()
    sma50 = hist['SMA50'].dropna()

    summary_lines = [f"**📝 {period_label} Moving Average (SMA) Analysis:**"]
    if not sma20.empty:
        latest_sma20 = sma20.iloc[-1]
        pos20 = "above" if curr_close > latest_sma20 else "below"
        summary_lines.append(f"- Current price (**{currency_symbol}{curr_close:.2f}**) is trading **{pos20}** the 20-period SMA (**{currency_symbol}{latest_sma20:.2f}**), indicating short-term {'support/strength' if pos20 == 'above' else 'resistance/weakness'}.")
    else:
        summary_lines.append("- Not enough data points in this period to compute the 20-period SMA.")

    if not sma50.empty:
        latest_sma50 = sma50.iloc[-1]
        pos50 = "above" if curr_close > latest_sma50 else "below"
        summary_lines.append(f"- Current price is **{pos50}** the 50-period SMA (**{currency_symbol}{latest_sma50:.2f}**).")
        if not sma20.empty:
            alignment = "Bullish Alignment (SMA 20 > SMA 50)" if sma20.iloc[-1] > latest_sma50 else "Bearish Alignment (SMA 20 < SMA 50)"
            summary_lines.append(f"- **Trend Structure:** {alignment} at the end of the **{period_label}** window.")
    else:
        summary_lines.append("- Select a longer time period (e.g., **3mo** or **6mo**) to view the 50-period SMA trend.")

    st.markdown("\n".join(summary_lines))

    with st.expander("📘 Learn More about Simple Moving Averages (SMA)"):
        st.markdown("""
        SMAs smooth out price data by averaging closing prices over a set period:
        - **SMA20:** Short-term trend indicator.
        - **SMA50:** Medium-term trend indicator.
        Crossovers between SMAs can signal potential buy or sell points.
        """)

def plot_volume_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.bar(hist.index, hist['Volume'], color='gray')
    ax.set_title(f"Trading Volume ({period_label})")
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    avg_vol = hist['Volume'].mean()
    max_vol_idx = hist['Volume'].idxmax()
    max_vol = hist.loc[max_vol_idx, 'Volume']
    max_vol_price = hist.loc[max_vol_idx, 'Close']
    max_vol_date = max_vol_idx.strftime('%b %d, %Y')
    latest_vol = hist['Volume'].iloc[-1]
    latest_price = hist['Close'].iloc[-1]
    vol_ratio = (latest_vol / avg_vol) if avg_vol > 0 else 1.0
    activity_desc = "above average (elevated participation)" if vol_ratio > 1.1 else ("below average (quieter trading)" if vol_ratio < 0.9 else "in line with average")

    st.markdown(f"""
    **📝 {period_label} Volume Activity Summary:**
    - **Average Daily Volume:** **{int(avg_vol):,}** shares over the **{period_label}** period.
    - **Latest Session Volume:** **{int(latest_vol):,}** shares at **{currency_symbol}{latest_price:.2f}** ({vol_ratio:.2f}x of period average — **{activity_desc}**).
    - **Peak Volume Spike:** **{int(max_vol):,}** shares recorded on **{max_vol_date}** at **{currency_symbol}{max_vol_price:.2f}**.
    """)

    with st.expander("📘 Learn More about Trading Volume"):
        st.markdown("""
        Volume shows the number of shares traded during a specific time.
        High volume often confirms price movements; low volume may indicate weak interest.
        """)
def plot_rsi_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['RSI'], color='purple')
    ax.axhline(70, color='red', linestyle='--', label='Overbought')
    ax.axhline(30, color='green', linestyle='--', label='Oversold')
    ax.set_title(f"RSI ({period_label})")
    ax.legend()
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    rsi_valid = hist['RSI'].dropna()
    if not rsi_valid.empty:
        curr_rsi = rsi_valid.iloc[-1]
        curr_price = hist['Close'].iloc[-1]

        min_idx = rsi_valid.idxmin()
        min_rsi = rsi_valid.loc[min_idx]
        min_rsi_price = hist.loc[min_idx, 'Close']
        min_rsi_date = min_idx.strftime('%b %d, %Y')

        max_idx = rsi_valid.idxmax()
        max_rsi = rsi_valid.loc[max_idx]
        max_rsi_price = hist.loc[max_idx, 'Close']
        max_rsi_date = max_idx.strftime('%b %d, %Y')

        avg_rsi = rsi_valid.mean()

        if curr_rsi > 70:
            zone = "Overbought (> 70) — potential pullback risk"
        elif curr_rsi < 30:
            zone = "Oversold (< 30) — potential rebound zone"
        elif curr_rsi >= 50:
            zone = "Bullish Momentum Zone (50–70)"
        else:
            zone = "Bearish / Weak Momentum Zone (30–50)"

        st.markdown(f"""
        **📝 {period_label} RSI Momentum Summary:**
        - **Current RSI (14):** **{curr_rsi:.2f}** at stock price **{currency_symbol}{curr_price:.2f}** — currently in the **{zone}**.
        - **{period_label} RSI Low:** **{min_rsi:.2f}** when stock traded at **{currency_symbol}{min_rsi_price:.2f}** ({min_rsi_date}).
        - **{period_label} RSI High:** **{max_rsi:.2f}** when stock traded at **{currency_symbol}{max_rsi_price:.2f}** ({max_rsi_date}).
        - **{period_label} Average RSI:** **{avg_rsi:.2f}**.
        """)

    with st.expander("📘 Learn More about RSI (Relative Strength Index)"):
        st.markdown("""
        RSI measures speed and change of price movements on a scale of 0 to 100.
        - Above 70: Overbought (possible sell signal).
        - Below 30: Oversold (possible buy signal).
        RSI helps identify momentum shifts.
        """)

def plot_macd_chart(hist, period_label, currency_symbol):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['MACD'], label='MACD', color='black')
    ax.plot(hist.index, hist['Signal'], label='Signal Line', color='orange')
    ax.axhline(0, color='gray', linestyle='--')
    ax.set_title(f"MACD Indicator ({period_label})")
    ax.legend()
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    macd_valid = hist[['MACD', 'Signal', 'Close']].dropna()
    if not macd_valid.empty:
        curr_macd = macd_valid['MACD'].iloc[-1]
        curr_sig = macd_valid['Signal'].iloc[-1]
        curr_price = macd_valid['Close'].iloc[-1]
        diff = curr_macd - curr_sig

        above_zero = (macd_valid['MACD'] > 0).sum()
        bullish_pct = (above_zero / len(macd_valid)) * 100

        spread = macd_valid['MACD'] - macd_valid['Signal']
        crossovers = spread[(spread > 0) != (spread.shift(1) > 0)].iloc[1:]
        if not crossovers.empty:
            last_cross_idx = crossovers.index[-1]
            cross_type = "Bullish Crossover" if crossovers.iloc[-1] > 0 else "Bearish Crossover"
            cross_price = macd_valid.loc[last_cross_idx, 'Close']
            cross_date = last_cross_idx.strftime('%b %d, %Y')
            price_since_cross = ((curr_price - cross_price) / cross_price) * 100
            crossover_note = f"- **Latest Crossover:** **{cross_type}** occurred on **{cross_date}** at **{currency_symbol}{cross_price:.2f}** (stock is **{price_since_cross:+.2f}%** since then at **{currency_symbol}{curr_price:.2f}**)."
        else:
            crossover_note = f"- **Latest Crossover:** No crossover occurred within the **{period_label}** window (current stock price: **{currency_symbol}{curr_price:.2f}**)."

        st.markdown(f"""
        **📝 {period_label} MACD Trend & Momentum Summary:**
        - **Current Readings (at {currency_symbol}{curr_price:.2f}):** MACD Line at **{curr_macd:.4f}** vs. Signal Line at **{curr_sig:.4f}** (Histogram spread: **{diff:+.4f}**).
        {crossover_note}
        - **{period_label} Regime:** The MACD line spent **{bullish_pct:.1f}%** of the **{period_label}** timeframe in positive territory (> 0).
        - **Immediate Signal:** {'Bullish momentum (MACD above Signal)' if diff > 0 else 'Bearish momentum (MACD below Signal)'}.
        """)

    with st.expander("📘 Learn More about MACD and Signal Line"):
        st.markdown("""
        The MACD (Moving Average Convergence Divergence) shows the relationship between two EMAs:
        - **MACD line:** Difference between 12-day and 26-day EMAs.
        - **Signal line:** 9-day EMA of the MACD line.
        Crossovers indicate buy or sell signals:
        - MACD crossing above Signal = Bullish.
        - MACD crossing below Signal = Bearish.
        """)

def explain_macd_difference(macd_series, signal_series, period_label, currency_symbol, curr_price):
    diff = macd_series.iloc[-1] - signal_series.iloc[-1]
    prev_diff = macd_series.iloc[-2] - signal_series.iloc[-2] if len(macd_series) >= 2 else diff
    momentum_shift = "strengthening" if abs(diff) > abs(prev_diff) else "narrowing"

    st.subheader(f"📊 MACD - Signal Line Difference ({period_label})")
    st.write(f"Current difference between MACD and Signal Line at **{currency_symbol}{curr_price:.2f}**: **{diff:.4f}** (spread is **{momentum_shift}** compared to the prior session's **{prev_diff:.4f}**).")

    with st.expander("📘 Learn More about MACD Difference"):
        st.markdown("""
        The difference between MACD and Signal line helps confirm momentum strength:
        - Positive difference: Bullish momentum.
        - Negative difference: Bearish momentum.
        Larger magnitude = stronger momentum.
        """)
# ------------------- Main App -------------------

def main():
    st.sidebar.title("📋 Stock Controls")
    symbol = st.sidebar.text_input("Stock Symbol (e.g., AAPL, RELIANCE.NS):", value="RELIANCE.NS").strip().upper()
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
        currency = info.get('currency') or fast_data.get('currency')
        currency_symbol = get_currency_symbol(currency, symbol)

        current_price = info.get('currentPrice') or fast_data.get('lastPrice') or hist['Close'].iloc[-1]
        market_cap = info.get('marketCap') or fast_data.get('marketCap')
        market_cap_str = f"{currency_symbol}{market_cap / 1e12:.2f} T" if market_cap else "N/A"

        volume = info.get('volume') or fast_data.get('lastVolume') or int(hist['Volume'].iloc[-1])
        volume_str = f"{volume:,}" if volume else "N/A"

        pe_val = info.get('trailingPE')
        pe_str = f"{pe_val:.2f}" if isinstance(pe_val, (int, float)) else "N/A"

        dte_val = info.get('debtToEquity')
        dte_str = f"{dte_val:.2f}%" if isinstance(dte_val, (int, float)) else "N/A"

        book_value = info.get("bookValue")
        eps = info.get('trailingEps')
        roe_yahoo = info.get('returnOnEquity')

        if roe_yahoo is None or roe_yahoo == 0:
            calculated_roe = (eps / book_value) * 100 if (eps and book_value) else 0
        else:
            calculated_roe = roe_yahoo * 100

        roe_display = f"{calculated_roe:.2f}%" if calculated_roe != 0 else "N/A"

        dividend_yield = info.get('dividendYield')
        if isinstance(dividend_yield, (int, float)) and dividend_yield > 0:
            dy_val = dividend_yield if dividend_yield > 0.25 else dividend_yield * 100
            dividend_yield_pct = f"{dy_val:.2f}%"
        else:
            dividend_yield_pct = "N/A"

        op_margin = info.get('operatingMargins')
        op_margin_str = f"{op_margin * 100:.2f}%" if op_margin is not None else "N/A"

        formatted_time = format_close_time(hist.index[-1], symbol)

        st.subheader(f"🏢 {long_name} ({symbol})")
        st.markdown(f"""
        - **Current Price:** {currency_symbol}{current_price:.2f}
        - **{formatted_time}**
        - **Market Cap:** {market_cap_str}
        - **P/E Ratio:** {pe_str}
        - **Dividend Yield:** {dividend_yield_pct}
        - **Volume:** {volume_str}
        - **Book Value:** {f"{currency_symbol}{book_value:.2f}" if isinstance(book_value, (int, float)) else 'N/A'}
        - **EPS (TTM):** {f"{eps:.2f}" if isinstance(eps, (int, float)) else 'N/A'}
        - **ROE:** {roe_display}
        - **Debt to Equity:** {dte_str}
        - **Operating Margin:** {op_margin_str}
        """)

        with st.expander("📘 Learn More about Summary Metrics"):
            st.markdown("""
            - **Market Cap:** Total value of a company’s outstanding shares.
            - **P/E Ratio:** Price-to-Earnings ratio; valuation metric.
            - **Dividend Yield:** Annual dividends paid divided by stock price.
            - **Volume:** Number of shares traded in a period.
            - **Book Value:** Net asset value per share.
            - **EPS (TTM):** Earnings per share for last 12 months.
            - **ROE:** Return on equity; profitability relative to shareholders’ equity.
            - **Debt to Equity:** Financial leverage indicator.
            - **Operating Margin:** Profitability from operations.
            """)

        signal_text = generate_signal(hist['RSI'], hist['MACD'], hist['Signal'])
        st.info(signal_text)
        with st.expander("📘 Learn More about Short-Term Signals"):
            st.markdown("""
            - **RSI:** Indicates if stock is overbought or oversold.
            - **MACD Crossover:** Bullish or bearish momentum shifts.
            """)

        trend_text, trend_color = get_long_term_macd_trend(hist['MACD'])
        st.markdown(f"<h4 style='color:{trend_color}'>{trend_text}</h4>", unsafe_allow_html=True)
        with st.expander("📘 Learn More about Long-Term MACD Trend"):
            st.markdown("""
            This looks at average MACD over past 30 periods to indicate overall market sentiment:
            - Positive = Bullish trend.
            - Negative = Bearish trend.
            - Neutral = Mixed signals.
            """)

        print_all_holdings(holdings, fast_data)
        print_share_liquidity(hist, info, fast_data, holdings, period_label)

        st.subheader(f"🕯️ Candlestick Chart ({period_label})")
        plot_candlestick_chart(hist, period_label, currency_symbol)

        st.subheader(f"📈 Price History with SMA ({period_label})")
        plot_sma_chart(hist, period_label, currency_symbol)

        st.subheader(f"📊 Volume Chart ({period_label})")
        plot_volume_chart(hist, period_label, currency_symbol)

        st.subheader(f"📉 RSI Indicator ({period_label})")
        plot_rsi_chart(hist, period_label, currency_symbol)

        st.subheader(f"📈 MACD Indicator ({period_label})")
        plot_macd_chart(hist, period_label, currency_symbol)

        explain_macd_difference(hist['MACD'], hist['Signal'], period_label, currency_symbol, current_price)

        csv = hist.to_csv()
        st.download_button("📥 Download Historical Data", data=csv, file_name=f"{symbol}_{period}_data.csv", mime='text/csv')

        if st.button("🔄 Refresh Current Price"):
            st.cache_data.clear()
            st.rerun()

if __name__ == "__main__":
    main()
