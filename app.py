import streamlit as st
import ccxt
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from typing import Dict, List, Tuple

st.set_page_config(
    page_title="Crypto Arbitrage Scanner",
    page_icon="📈",
    layout="wide"
)

st.title("📈 Crypto Arbitrage Scanner")
st.caption("Observation only • Cross-exchange + Single Coin Lookup • Manual trading")

# ====================== CONFIG ======================
MAJOR_EXCHANGES = [
    "binance", "bybit", "okx", "gate", "kucoin", "mexc",
    "bitget", "htx", "bingx", "coinex"
]
INDIAN_EXCHANGES = ["wazirx", "coindcx", "bitbns"]
ALL_EXCHANGES = MAJOR_EXCHANGES + INDIAN_EXCHANGES

DEFAULT_PAIRS = [
    "BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "BNB/USDT",
    "DOGE/USDT", "ADA/USDT", "AVAX/USDT", "DOT/USDT", "LINK/USDT",
    "NEAR/USDT", "APT/USDT", "ARB/USDT", "OP/USDT", "SUI/USDT"
]

# ====================== SIDEBAR ======================
with st.sidebar:
    st.header("Settings")

    selected_exchanges = st.multiselect(
        "Exchanges",
        options=ALL_EXCHANGES,
        default=["binance", "bybit", "okx", "gate", "kucoin", "mexc", "wazirx", "coindcx"]
    )

    min_profit = st.slider("Minimum Net Profit %", 0.1, 3.0, 0.40, 0.05)
    fee_rate = st.number_input("Assumed taker fee per side (%)", 0.01, 0.20, 0.10, 0.01) / 100
    max_workers = st.slider("Parallel requests", 4, 16, 8)

# ====================== HELPERS ======================
@st.cache_resource
def get_exchange(exchange_id: str):
    try:
        exchange_class = getattr(ccxt, exchange_id)
        exchange = exchange_class({
            "enableRateLimit": True,
            "options": {"defaultType": "spot"}
        })
        return exchange
    except Exception:
        return None

def fetch_order_book(exchange_id: str, symbol: str) -> Tuple[str, str, dict]:
    exchange = get_exchange(exchange_id)
    if exchange is None:
        return exchange_id, symbol, {}
    try:
        ob = exchange.fetch_order_book(symbol, limit=5)
        return exchange_id, symbol, ob
    except Exception:
        return exchange_id, symbol, {}

def get_best_prices(orderbooks: Dict) -> Dict:
    result = {}
    for (ex, symbol), ob in orderbooks.items():
        if not ob or not ob.get("bids") or not ob.get("asks"):
            continue
        bid = ob["bids"][0][0] if ob["bids"] else None
        ask = ob["asks"][0][0] if ob["asks"] else None
        if bid and ask:
            result.setdefault(ex, {})[symbol] = {"bid": bid, "ask": ask}
    return result

def find_cross_for_symbol(prices: Dict, symbol: str, min_profit: float, fee: float) -> List[dict]:
    opportunities = []
    available = {ex: data[symbol] for ex, data in prices.items() if symbol in data}
    
    if len(available) < 2:
        return []

    for buy_ex, buy_data in available.items():
        for sell_ex, sell_data in available.items():
            if buy_ex == sell_ex:
                continue
            buy_price = buy_data["ask"]
            sell_price = sell_data["bid"]
            if buy_price <= 0:
                continue
            gross = (sell_price - buy_price) / buy_price
            net = gross - (2 * fee)
            if net * 100 >= min_profit:
                opportunities.append({
                    "Buy on": buy_ex.upper(),
                    "Sell on": sell_ex.upper(),
                    "Buy Price": buy_price,
                    "Sell Price": sell_price,
                    "Net Profit %": round(net * 100, 3)
                })
    return sorted(opportunities, key=lambda x: x["Net Profit %"], reverse=True)

# ====================== SINGLE COIN LOOKUP ======================
st.subheader("🔍 Single Coin Lookup")

col1, col2 = st.columns([3, 1])
with col1:
    coin_input = st.text_input(
        "Enter any coin (example: PEPE, WIF, BONK, RENDER, JUP, SHIB...)",
        placeholder="Type coin symbol and press Enter"
    ).strip().upper()

with col2:
    quote = st.selectbox("Quote", ["USDT", "USDC", "BTC"], index=0)

lookup_button = st.button("Check Spread", type="primary")

if coin_input and (lookup_button or coin_input):
    possible_symbols = [f"{coin_input}/{quote}"]
    
    # Also try without forcing quote if user already typed full pair
    if "/" in coin_input:
        possible_symbols = [coin_input]

    with st.spinner(f"Fetching {coin_input} across exchanges..."):
        tasks = []
        for ex in selected_exchanges:
            for sym in possible_symbols:
                tasks.append((ex, sym))

        orderbooks = {}
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(fetch_order_book, ex, sym): (ex, sym) for ex, sym in tasks}
            for future in as_completed(futures):
                ex, symbol, ob = future.result()
                if ob:
                    orderbooks[(ex, symbol)] = ob

        prices = get_best_prices(orderbooks)

    if not prices:
        st.warning(f"No order book found for **{coin_input}** on the selected exchanges.")
    else:
        # Show best prices table
        st.write(f"### Best prices for **{coin_input}**")
        rows = []
        for ex, symbols in prices.items():
            for sym, data in symbols.items():
                rows.append({
                    "Exchange": ex.upper(),
                    "Pair": sym,
                    "Best Bid": data["bid"],
                    "Best Ask": data["ask"],
                    "Spread %": round((data["ask"] - data["bid"]) / data["bid"] * 100, 3)
                })
        df_prices = pd.DataFrame(rows)
        st.dataframe(df_prices, use_container_width=True, hide_index=True)

        # Cross-exchange opportunities for this coin
        symbol = possible_symbols[0]
        opps = find_cross_for_symbol(prices, symbol, min_profit, fee_rate)

        st.write("### Cross-Exchange Opportunities")
        if opps:
            df_opps = pd.DataFrame(opps)
            st.dataframe(
                df_opps,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Net Profit %": st.column_config.NumberColumn(format="%.3f%%"),
                    "Buy Price": st.column_config.NumberColumn(format="%.8f"),
                    "Sell Price": st.column_config.NumberColumn(format="%.8f"),
                }
            )
        else:
            st.info("No profitable cross-exchange opportunity found above your minimum threshold.")

st.markdown("---")

# ====================== MULTI PAIR SECTION (Optional) ======================
st.subheader("📊 Multi-Pair Scanner (Optional)")

selected_pairs = st.multiselect(
    "Select pairs for bulk scanning",
    options=DEFAULT_PAIRS,
    default=[]
)

if selected_pairs and st.button("Scan Selected Pairs"):
    with st.spinner("Scanning selected pairs..."):
        tasks = [(ex, pair) for ex in selected_exchanges for pair in selected_pairs]
        orderbooks = {}
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(fetch_order_book, ex, pair): (ex, pair) for ex, pair in tasks}
            for future in as_completed(futures):
                ex, symbol, ob = future.result()
                if ob:
                    orderbooks[(ex, symbol)] = ob

        prices = get_best_prices(orderbooks)
        all_opps = []
        for pair in selected_pairs:
            opps = find_cross_for_symbol(prices, pair, min_profit, fee_rate)
            for o in opps:
                o["Pair"] = pair
                all_opps.append(o)

        if all_opps:
            df = pd.DataFrame(all_opps)
            df = df.sort_values("Net Profit %", ascending=False)
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.info("No opportunities found in the selected pairs.")

st.markdown("---")
st.caption("Observation only. Always verify fees, withdrawal status and transfer times before trading manually.")
