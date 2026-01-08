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
PORTFOLIO_SYMBOLS = ['BTC/USDT', 'ETH/USDT', 'SOL/USDT']  # Multi-pair for portfolio (twist on AI-Optimized Portfolio Management)
TIMEFRAME = '1h'
LEVERAGE_MAX = 20
BASE_POSITION_USDT = 100     # Approx target value per trade
VOL_SPIKE_FACTOR = 2.0
MIN_TRADE_SIZE_USDT = 10

# ------------------- API KEYS (Fill after approval) -------------------
WEEX_API_KEY = ''  # Your WEEX API key here
WEEX_SECRET = ''   # Your WEEX secret key here
WEEX_PASSPHRASE = ''  # Your WEEX passphrase here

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
def fetch_data(symbol_weex):
    request_path = "/capi/v2/market/candles"
    params = f"?symbol={symbol_weex}&granularity=3600&limit=1000"  # 3600 seconds = 1h

    response = requests.get(BASE_URL + request_path + params)  # Public, no auth

    if response.status_code != 200:
        print(f"Data fetch error: {response.status_code} {response.text}")
        return pd.DataFrame()

    data = response.json().get('data', [])  # Adjust if response has 'data' key
    if not data:
        print("No candle data returned")
        return pd.DataFrame()

    df = pd.DataFrame(data, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    df[['open', 'high', 'low', 'close', 'volume']] = df[['open', 'high', 'low', 'close', 'volume']].astype(float)
    return df

# ------------------- Sentiment Analysis (Twist on AI-Driven Sentiment Analysis) -------------------
def get_sentiment_score(symbol):
    # Use CryptoPanic API for news sentiment (public, no key)
    url = f"https://cryptopanic.com/api/v1/posts/?currencies={symbol.split('/')[0]}&kind=news&filter=important"
    response = requests.get(url)
    if response.status_code == 200:
        news = response.json().get('results', [])
        if news:
            sentiments = [item.get('votes', {}).get('positive', 0) - item.get('votes', {}).get('negative', 0) for item in news[:5]]
            return np.mean(sentiments) if sentiments else 0
    return 0  # Neutral if error

# ------------------- Add Features -------------------
def add_features(df, symbol):
    df['returns'] = df['close'].pct_change()
    df['rsi'] = 100 - (100 / (1 + (df['close'].diff(1).clip(lower=0).rolling(14).mean() /
                                 abs(df['close'].diff(1)).clip(upper=0).rolling(14).mean())))
    df['volatility'] = df['returns'].rolling(20).std()
    df['volume_change'] = df['volume'].pct_change()
    df['sentiment'] = get_sentiment_score(symbol)  # Add sentiment feature
    df = df.dropna()
    df['target'] = (df['close'].shift(-1) > df['close']).astype(int)
    return df

# ------------------- Train Model -------------------
def train_model(df):
    features = ['returns', 'rsi', 'volatility', 'volume_change', 'open', 'high', 'low', 'close', 'volume', 'sentiment']
    X = df[features]
    y = df['target']
    train_data = lgb.Dataset(X[:-100], y[:-100])
    params = {'objective': 'binary', 'metric': 'binary_logloss', 'learning_rate': 0.05, 'num_leaves': 31}
    model = lgb.train(params, train_data, num_boost_round=200)
    return model, features

# ------------------- Explain and Plot -------------------
def explain_and_plot(model, features, X):
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X)
    shap.summary_plot(shap_values, X, show=False)
    plt.savefig('shap_summary.png'); plt.close()
    shap.force_plot(explainer.expected_value, shap_values[-1:], X.iloc[-1:], matplotlib=True, show=False)
    plt.savefig('shap_force_latest.png'); plt.close()
    print("Graphs saved!")

# ------------------- Counterfactual Risk + Signal -------------------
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

# ------------------- Real Order Placement -------------------
def set_leverage(symbol_weex, leverage):
    body = {"symbol": symbol_weex, "leverage": str(leverage)}
    response = send_signed_request("POST", "/capi/v2/account/leverage", body=body)
    print("Leverage set:", response.status_code, response.text)

def place_order(side, position_usdt, leverage, symbol):
    symbol_weex = 'cmt_' + symbol.lower().replace('/usdt', 'usdt')
    ticker_resp = requests.get(BASE_URL + f"/capi/v2/market/ticker?symbol={symbol_weex}")
    if ticker_resp.status_code == 200:
        price = float(ticker_resp.json()['data']['last'])
        size = round(position_usdt / price, 6)
    else:
        size = 0.001

    body = {
        "symbol": symbol_weex,
        "client_oid": f"aiwars_{int(time.time())}",
        "size": str(size),
        "type": "1" if side == 'LONG' else "2",
        "order_type": "1",  # Market order
        "match_price": "1"
    }

    set_leverage(symbol_weex, leverage)
    response = send_signed_request("POST", "/capi/v2/order/placeOrder", body=body)
    print("Order response:", response.status_code, response.text)

# ------------------- Main (Multi-Pair Portfolio) -------------------
if __name__ == '__main__':
    print("Training models for portfolio...")
    models = {}
    for sym in PORTFOLIO_SYMBOLS:
        symbol_weex = 'cmt_' + sym.lower().replace('/usdt', 'usdt')
        df = fetch_data(symbol_weex)
        df = add_features(df, sym)
        model, features = train_model(df)
        models[sym] = (model, features, shap.TreeExplainer(model))
        explain_and_plot(model, features, df[features][-100:])  # Per-symbol graphs

    print("\nBot ready! Starting live portfolio loop...")
    while True:
        try:
            allocations = {}
            for sym in PORTFOLIO_SYMBOLS:
                symbol_weex = 'cmt_' + sym.lower().replace('/usdt', 'usdt')
                current_df = fetch_data(symbol_weex).iloc[-1:]
                current_features = add_features(current_df, sym)[features].iloc[-1:].copy()
                model, features, explainer = models[sym]
                signal, leverage, size_usdt = get_signal_and_risk(model, explainer, current_features)
                if signal:
                    allocations[sym] = (signal, leverage, size_usdt)

            if allocations:
                per_trade = BASE_POSITION_USDT / len(allocations)  # Rebalance across signals
                for sym, (signal, leverage, _) in allocations.items():
                    place_order(signal, per_trade, leverage, sym)
            else:
                print("No signals across portfolio — waiting...")

            time.sleep(3600)
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(60)