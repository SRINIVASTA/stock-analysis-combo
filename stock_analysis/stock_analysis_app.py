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
    symbols = {'INR': '₹', 'USD': '$', 'EUR': '€', 'GBP': '£', 'JPY': '¥'}
    return symbols.get(currency_code, '$')

def get_live_fx_rate(target_currency):
    """Fetches 100% dynamic USD -> target_currency exchange rate with zero hardcoded fallbacks."""
    if not target_currency or target_currency.upper() == 'USD':
        return 1.0

    target = target_currency.upper()

    # 1. Primary: Yahoo Finance live FX history (5d handles weekends/holidays)
    try:
        fx_hist = yf.Ticker(f"USD{target}=X").history(period="5d")
        if fx_hist is not None and not fx_hist.empty:
            rate = float(fx_hist['Close'].dropna().iloc[-1])
            if rate > 0:
                return rate
    except Exception:
        pass

    # 2. Secondary: Open Exchange Rate public JSON endpoint (no API key required)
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

    # Major Holders Summary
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

    # Top Institutional Holders
    if inst is not None and not inst.empty:
        st.markdown(f"**{step}. Top Institutional Holders**")
        step += 1
        st.dataframe(inst, use_container_width=True, hide_index=True)

    # Top Mutual Fund Holders
    if mf is not None and not mf.empty:
        st.markdown(f"**{step}. Top Mutual Fund Holders**")
        step += 1
        st.dataframe(mf, use_container_width=True, hide_index=True)

    # Recent Insider Transactions (Converted dynamically from USD to Local Currency)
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
# ------------------- Charts -------------------

def plot_candlestick_chart(hist):
    fig = go.Figure(data=[go.Candlestick(
        x=hist.index,
        open=hist['Open'],
        high=hist['High'],
        low=hist['Low'],
        close=hist['Close']
    )])
    fig.update_layout(title="Candlestick Chart", xaxis_title="Date", yaxis_title="Price", xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("📘 Learn More about Candlestick Charts"):
        st.markdown("""
        Candlestick charts display stock price movements within a specific period:
        - **Body:** Shows open and close prices (green = close > open, red = close < open).
        - **Wicks (Shadows):** Indicate high and low prices.
        They help visualize market sentiment, trends, and reversals.
        """)

def plot_sma_chart(hist):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['Close'], label='Close', color='blue')
    ax.plot(hist.index, hist['SMA20'], label='SMA 20', color='green')
    ax.plot(hist.index, hist['SMA50'], label='SMA 50', color='red')
    ax.legend()
    ax.grid(True)
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    with st.expander("📘 Learn More about Simple Moving Averages (SMA)"):
        st.markdown("""
        SMAs smooth out price data by averaging closing prices over a set period:
        - **SMA20:** Short-term trend indicator.
        - **SMA50:** Medium-term trend indicator.
        Crossovers between SMAs can signal potential buy or sell points.
        """)

def plot_volume_chart(hist):
    fig, ax = plt.subplots()
    ax.bar(hist.index, hist['Volume'], color='gray')
    ax.set_title("Trading Volume")
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    with st.expander("📘 Learn More about Trading Volume"):
        st.markdown("""
        Volume shows the number of shares traded during a specific time.
        High volume often confirms price movements; low volume may indicate weak interest.
        """)

def plot_rsi_chart(hist):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['RSI'], color='purple')
    ax.axhline(70, color='red', linestyle='--', label='Overbought')
    ax.axhline(30, color='green', linestyle='--', label='Oversold')
    ax.set_title("RSI")
    ax.legend()
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    with st.expander("📘 Learn More about RSI (Relative Strength Index)"):
        st.markdown("""
        RSI measures speed and change of price movements on a scale of 0 to 100.
        - Above 70: Overbought (possible sell signal).
        - Below 30: Oversold (possible buy signal).
        RSI helps identify momentum shifts.
        """)

def plot_macd_chart(hist):
    fig, ax = plt.subplots()
    ax.plot(hist.index, hist['MACD'], label='MACD', color='black')
    ax.plot(hist.index, hist['Signal'], label='Signal Line', color='orange')
    ax.axhline(0, color='gray', linestyle='--')
    ax.legend()
    fig.autofmt_xdate()
    st.pyplot(fig)
    plt.close(fig)

    with st.expander("📘 Learn More about MACD and Signal Line"):
        st.markdown("""
        The MACD (Moving Average Convergence Divergence) shows the relationship between two EMAs:
        - **MACD line:** Difference between 12-day and 26-day EMAs.
        - **Signal line:** 9-day EMA of the MACD line.
        Crossovers indicate buy or sell signals:
        - MACD crossing above Signal = Bullish.
        - MACD crossing below Signal = Bearish.
        """)

def explain_macd_difference(macd_series, signal_series):
    diff = macd_series.iloc[-1] - signal_series.iloc[-1]
    st.subheader("📊 MACD - Signal Line Difference")
    st.write(f"Current difference between MACD and Signal Line: **{diff:.4f}**")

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

        st.subheader("🕯️ Candlestick Chart")
        plot_candlestick_chart(hist)

        st.subheader("📈 Price History with SMA")
        plot_sma_chart(hist)

        st.subheader("📊 Volume Chart")
        plot_volume_chart(hist)

        st.subheader("📉 RSI Indicator")
        plot_rsi_chart(hist)

        st.subheader("📈 MACD Indicator")
        plot_macd_chart(hist)

        explain_macd_difference(hist['MACD'], hist['Signal'])

        csv = hist.to_csv()
        st.download_button("📥 Download Historical Data", data=csv, file_name=f"{symbol}_{period}_data.csv", mime='text/csv')

        if st.button("🔄 Refresh Current Price"):
            st.cache_data.clear()
            st.rerun()

if __name__ == "__main__":
    main()
