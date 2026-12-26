import streamlit as st
import ccxt
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

st.set_page_config(page_title="Coin Arbitrage Checker", page_icon="📊", layout="wide")
st.title("📊 Coin Arbitrage Checker")
st.caption("Type any coin → Get Best Bid/Ask + Cross-Exchange + Triangular opportunities")

# ====================== SETTINGS ======================
EXCHANGES = [
    "binance", "bybit", "okx", "gate", "kucoin", "mexc",
    "bitget", "htx", "bingx", "coinex", "wazirx", "coindcx"
]

with st.sidebar:
    st.header("Settings")
    selected_exchanges = st.multiselect(
        "Exchanges",
        options=EXCHANGES,
        default=["binance", "bybit", "okx", "gate", "kucoin", "mexc", "wazirx"]
    )
    min_profit = st.slider("Min Net Profit %", 0.1, 2.0, 0.35, 0.05)
    fee = st.number_input("Taker fee per side (%)", 0.01, 0.20, 0.10) / 100
    max_workers = st.slider("Parallel requests", 5, 15, 10)

# ====================== HELPERS ======================
@st.cache_resource
def get_exchange(name):
    try:
        return getattr(ccxt, name)({"enableRateLimit": True})
    except:
        return None

def fetch_ob(exchange_id, symbol):
    ex = get_exchange(exchange_id)
    if not ex:
        return exchange_id, symbol, None
    try:
        ob = ex.fetch_order_book(symbol, limit=5)
        return exchange_id, symbol, ob
    except:
        return exchange_id, symbol, None

def best_prices(orderbooks):
    result = {}
    for (ex, symbol), ob in orderbooks.items():
        if ob and ob.get("bids") and ob.get("asks"):
            result.setdefault(ex, {})[symbol] = {
                "bid": ob["bids"][0][0],
                "ask": ob["asks"][0][0]
            }
    return result

# ====================== MAIN INPUT ======================
st.subheader("Enter Coin")

col1, col2, col3 = st.columns([3, 1, 1])
with col1:
    coin = st.text_input("Coin symbol (example: XRP, SOL, PEPE, WIF, DOGE...)", 
                         placeholder="XRP").strip().upper()
with col2:
    quote = st.selectbox("Quote", ["USDT", "USDC", "BTC"], index=0)
with col3:
    st.write("")
    st.write("")
    check_btn = st.button("Check Now", type="primary")

if not coin:
    st.info("👆 Enter a coin above (e.g. XRP) and click **Check Now**")
    st.stop()

symbol = f"{coin}/{quote}"
st.write(f"### Results for **{symbol}**")

# ====================== FETCH DATA ======================
with st.spinner(f"Fetching {symbol} from {len(selected_exchanges)} exchanges..."):
    tasks = [(ex, symbol) for ex in selected_exchanges]
    
    # Also fetch related pairs for triangular (BTC and ETH versions)
    related = []
    if quote == "USDT":
        related = [f"{coin}/BTC", f"{coin}/ETH", "BTC/USDT", "ETH/USDT"]
    
    for ex in selected_exchanges:
        for r in related:
            tasks.append((ex, r))

    orderbooks = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(fetch_ob, ex, sym) for ex, sym in tasks]
        for future in as_completed(futures):
            ex, sym, ob = future.result()
            if ob:
                orderbooks[(ex, sym)] = ob

prices = best_prices(orderbooks)

if not prices:
    st.error(f"Could not find {symbol} on the selected exchanges.")
    st.stop()

# ====================== 1. BEST BID / ASK TABLE ======================
st.markdown("### 1. Best Bid / Ask across exchanges")

rows = []
for ex, syms in prices.items():
    if symbol in syms:
        data = syms[symbol]
        spread = (data["ask"] - data["bid"]) / data["bid"] * 100
        rows.append({
            "Exchange": ex.upper(),
            "Best Bid": data["bid"],
            "Best Ask": data["ask"],
            "Spread %": round(spread, 4)
        })

df_prices = pd.DataFrame(rows).sort_values("Best Ask")
st.dataframe(df_prices, use_container_width=True, hide_index=True)

# ====================== 2. CROSS-EXCHANGE ARBITRAGE ======================
st.markdown("### 2. Cross-Exchange Arbitrage Opportunities")

cross_opps = []
available = {ex: data[symbol] for ex, data in prices.items() if symbol in data}

for buy_ex, buy_data in available.items():
    for sell_ex, sell_data in available.items():
        if buy_ex == sell_ex:
            continue
        buy_price = buy_data["ask"]
        sell_price = sell_data["bid"]
        gross = (sell_price - buy_price) / buy_price
        net = gross - (2 * fee)
        if net * 100 >= min_profit:
            cross_opps.append({
                "Buy On": buy_ex.upper(),
                "Sell On": sell_ex.upper(),
                "Buy Price": buy_price,
                "Sell Price": sell_price,
                "Net Profit %": round(net * 100, 3)
            })

if cross_opps:
    df_cross = pd.DataFrame(cross_opps).sort_values("Net Profit %", ascending=False)
    st.dataframe(df_cross, use_container_width=True, hide_index=True)
else:
    st.info("No profitable cross-exchange opportunity found above your minimum threshold.")

# ====================== 3. TRIANGULAR OPPORTUNITIES ======================
st.markdown("### 3. Triangular Opportunities (involving this coin)")

tri_opps = []

for ex in selected_exchanges:
    if ex not in prices:
        continue
    data = prices[ex]

    # Path 1: USDT → COIN → BTC → USDT
    try:
        if (f"{coin}/USDT" in data and f"{coin}/BTC" in data and "BTC/USDT" in data):
            # Buy COIN with USDT
            coin_amount = 1 / data[f"{coin}/USDT"]["ask"]
            # Sell COIN for BTC
            btc_amount = coin_amount * data[f"{coin}/BTC"]["bid"]
            # Sell BTC for USDT
            final_usdt = btc_amount * data["BTC/USDT"]["bid"]
            profit = (final_usdt - 1) * 100 - (3 * fee * 100)
            if profit >= min_profit:
                tri_opps.append({
                    "Exchange": ex.upper(),
                    "Path": f"USDT → {coin} → BTC → USDT",
                    "Net Profit %": round(profit, 3)
                })
    except:
        pass

    # Path 2: USDT → BTC → COIN → USDT
    try:
        if (f"{coin}/USDT" in data and f"{coin}/BTC" in data and "BTC/USDT" in data):
            btc_amount = 1 / data["BTC/USDT"]["ask"]
            coin_amount = btc_amount / data[f"{coin}/BTC"]["ask"]
            final_usdt = coin_amount * data[f"{coin}/USDT"]["bid"]
            profit = (final_usdt - 1) * 100 - (3 * fee * 100)
            if profit >= min_profit:
                tri_opps.append({
                    "Exchange": ex.upper(),
                    "Path": f"USDT → BTC → {coin} → USDT",
                    "Net Profit %": round(profit, 3)
                })
    except:
        pass

if tri_opps:
    df_tri = pd.DataFrame(tri_opps).sort_values("Net Profit %", ascending=False)
    st.dataframe(df_tri, use_container_width=True, hide_index=True)
else:
    st.info("No significant triangular opportunity found for this coin right now.")

st.markdown("---")
st.caption("Observation only. Always double-check live prices, fees, and withdrawal availability before trading manually.")
