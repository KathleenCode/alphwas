import pandas as pd
import numpy as np
import lightgbm as lgb
import shap
import matplotlib.pyplot as plt
import time
import hmac
import hashlib
import base64
import requests
import json

# ------------------- CONFIG -------------------
SYMBOL = 'BTC/USDT'          # Change to ETH/USDT, etc.
TIMEFRAME = '1h'
LEVERAGE_MAX = 20
BASE_POSITION_USDT = 100     # Approx target value
VOL_SPIKE_FACTOR = 2.0
MIN_TRADE_SIZE_USDT = 10

# ------------------- API KEYS (Fill after approval) -------------------
WEEX_API_KEY = ''
WEEX_SECRET = ''
WEEX_PASSPHRASE = ''

BASE_URL = "https://api-contract.weex.com"

# ------------------- Official Signature & Request Functions -------------------
def generate_signature(secret_key, timestamp, method, request_path, query_string='', body=''):
    message = timestamp + method.upper() + request_path + query_string + str(body)
    signature = hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).digest()
    return base64.b64encode(signature).decode()

def generate_signature_get(secret_key, timestamp, method, request_path, query_string=''):
    message = timestamp + method.upper() + request_path + query_string
    signature = hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).digest()
    return base64.b64encode(signature).decode()

def send_signed_request(method, request_path, query_string='', body=None):
    timestamp = str(int(time.time() * 1000))
    body_str = json.dumps(body) if body else ''
    signature = generate_signature(WEEX_SECRET, timestamp, method, request_path, query_string, body_str)

    headers = {
        "ACCESS-KEY": WEEX_API_KEY,
        "ACCESS-SIGN": signature,
        "ACCESS-TIMESTAMP": timestamp,
        "ACCESS-PASSPHRASE": WEEX_PASSPHRASE,
        "Content-Type": "application/json",
        "locale": "en-US"
    }

    url = BASE_URL + request_path
    if method == "GET":
        response = requests.get(url + query_string, headers=headers)
    elif method == "POST":
        response = requests.post(url, headers=headers, data=body_str)
    return response

# ------------------- Fetch Data (Public Candles) -------------------
def fetch_data():
    symbol_weex = 'cmt_' + SYMBOL.lower().replace('/usdt', 'usdt')  # e.g., cmt_btcusdt
    request_path = "/capi/v2/market/candles"
    
    # Correct parameters: use 'granularity' in seconds (3600 = 1h)
    params = {
        'symbol': symbol_weex,
        'granularity': '3600',   # 3600 seconds = 1 hour
        'limit': '1000'
    }

    # Build full URL with query string
    query_string = '?' + '&'.join(f"{k}={v}" for k, v in params.items())
    url = BASE_URL + request_path + query_string

    print(f"Requesting: {url}")  # Debug: see exact URL

    response = requests.get(url)  # Public endpoint, no auth

    if response.status_code != 200:
        print(f"Data fetch error: {response.status_code} {response.text}")
        return pd.DataFrame()  # Empty DF - bot will retry in next loop

    try:
        data = response.json()
        print("API response:", data)  # Debug: see raw JSON

        # WEEX candles usually return list of lists or dict with 'data'
        if isinstance(data, dict) and 'data' in data:
            data = data['data']
        elif not isinstance(data, list):
            print("Unexpected response format")
            return pd.DataFrame()

        if not data:
            print("No candle data returned")
            return pd.DataFrame()

        # Columns: typically [timestamp, open, high, low, close, volume]
        df = pd.DataFrame(data, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df[['open', 'high', 'low', 'close', 'volume']] = df[['open', 'high', 'low', 'close', 'volume']].astype(float)
        print(f"Fetched {len(df)} candles")
        return df

    except Exception as e:
        print(f"JSON parse error: {e}")
        return pd.DataFrame()
# ------------------- Features, Model, Explainability (unchanged) -------------------
def add_features(df):
    df['returns'] = df['close'].pct_change()
    df['rsi'] = 100 - (100 / (1 + (df['close'].diff(1).clip(lower=0).rolling(14).mean() /
                                 abs(df['close'].diff(1)).clip(upper=0).rolling(14).mean())))
    df['volatility'] = df['returns'].rolling(20).std()
    df['volume_change'] = df['volume'].pct_change()
    df = df.dropna()
    df['target'] = (df['close'].shift(-1) > df['close']).astype(int)
    return df

def train_model(df):
    features = ['returns', 'rsi', 'volatility', 'volume_change', 'open', 'high', 'low', 'close', 'volume']
    X = df[features]
    y = df['target']
    train_data = lgb.Dataset(X[:-100], y[:-100])
    params = {'objective': 'binary', 'metric': 'binary_logloss', 'learning_rate': 0.05, 'num_leaves': 31}
    model = lgb.train(params, train_data, num_boost_round=200)
    return model, features

def explain_and_plot(model, features, X):
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X)
    shap.summary_plot(shap_values, X, show=False)
    plt.savefig('shap_summary.png'); plt.close()
    shap.force_plot(explainer.expected_value, shap_values[-1:], X.iloc[-1:], matplotlib=True, show=False)
    plt.savefig('shap_force_latest.png'); plt.close()
    print("Graphs saved!")

def get_signal_and_risk(model, explainer, current_data):
    pred = model.predict(current_data)[0]
    cf_data = current_data.copy()
    cf_data['volatility'] *= VOL_SPIKE_FACTOR
    cf_pred = model.predict(cf_data)[0]
    risk_reduction = max(0, (pred - cf_pred) / pred if pred > 0 else 0)
    position_usdt = BASE_POSITION_USDT * (1 - risk_reduction)
    if position_usdt < MIN_TRADE_SIZE_USDT:
        return None, 0, position_usdt
    confidence = max(pred, 1 - pred)
    leverage = min(LEVERAGE_MAX, 5 + 15 * confidence)
    if pred > 0.55:
        return 'LONG', leverage, position_usdt
    elif pred < 0.45:
        return 'SHORT', leverage, position_usdt
    return None, 0, position_usdt

# ------------------- Real Order Placement (using official doc) -------------------
def set_leverage(symbol_weex, leverage):
    body = {"symbol": symbol_weex, "leverage": str(leverage)}  # Adjust endpoint if needed
    response = send_signed_request("POST", "/capi/v2/account/leverage", body=body)  # Common endpoint
    print("Leverage set response:", response.status_code, response.text)

def place_order(side, position_usdt, leverage, symbol=SYMBOL):
    print(f"PLACING ORDER: {side} ≈ ${position_usdt:.2f} at {leverage}x leverage")

    symbol_weex = 'cmt_' + symbol.lower().replace('/usdt', 'usdt')
    # Approximate size in contracts (for BTC ≈ position_usdt / current_price)
    # Get current price first for accuracy
    ticker_resp = requests.get(BASE_URL + f"/capi/v2/market/ticker?symbol={symbol_weex}")
    if ticker_resp.status_code == 200:
        price = float(ticker_resp.json()['data']['lastPrice'])
        size = round(position_usdt / price, 6)  # Adjust decimals per contract info
    else:
        size = 0.001  # Fallback small size

    body = {
        "symbol": symbol_weex,
        "client_oid": f"aiwars_{int(time.time())}",
        "size": str(size),
        "type": "1" if side == 'LONG' else "2",   # 1=buy/open long, 2=sell/open short
        "order_type": "1",                        # 1 = market order
        "match_price": "1"
    }

    # UNCOMMENT THESE LINES DURING LIVE TRADING
    set_leverage(symbol_weex, leverage)
    response = send_signed_request("POST", "/capi/v2/order/placeOrder", body=body)
    print("Order response:", response.status_code, response.text)

# ------------------- Main -------------------
if __name__ == '__main__':
    print("Training model...")
    df = fetch_data()
    df = add_features(df)
    model, features = train_model(df)
    X = df[features]
    explainer = shap.TreeExplainer(model)
    explain_and_plot(model, features, X[-100:])

    print("\nBot ready! Starting live loop (safe mode)...")
    while True:
        try:
            current_df = fetch_data().iloc[-1:]
            current_features = add_features(current_df)[features].iloc[-1:].copy()
            signal, leverage, size_usdt = get_signal_and_risk(model, explainer, current_features)

            if signal:
                print(f"\nSignal: {signal} | Leverage: {leverage}x | Size: ${size_usdt:.2f}")
                place_order(signal, size_usdt, leverage)
            else:
                print("No signal — waiting...")

            time.sleep(3600)
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(60)