import pandas as pd
import numpy as np
import lightgbm as lgb
import shap
import matplotlib.pyplot as plt
import time
import ccxt  # For data fetching (replace with WEEX API later)
# import weex_api_client  # You'll add official WEEX SDK after approval

# ------------------- CONFIG (Easy to change for beginners) -------------------
SYMBOL = 'BTC/USDT'      # Change to any allowed pair: ETH, SOL, ADA, etc.
TIMEFRAME = '1h'          # 1-hour candles
LEVERAGE_MAX = 20        # Hackathon rule
BASE_POSITION_USDT = 100 # Starting size in USDT (adjusted by risk)
VOL_SPIKE_FACTOR = 2.0   # For counterfactual: "What if volatility doubles?"

# ------------------- Step 1: Fetch Historical Data -------------------
def fetch_data():
    exchange = ccxt.binance()  # Use Binance as proxy for now (similar data)
    ohlcv = exchange.fetch_ohlcv(SYMBOL.replace('/', ''), TIMEFRAME, limit=1000)
    df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df

# ------------------- Step 2: Create Simple Features -------------------
def add_features(df):
    df['returns'] = df['close'].pct_change()
    df['rsi'] = 100 - (100 / (1 + (df['close'].diff(1).clip(lower=0).rolling(14).mean() /
                                 abs(df['close'].diff(1)).clip(upper=0).rolling(14).mean())))
    df['volatility'] = df['returns'].rolling(20).std()
    df['volume_change'] = df['volume'].pct_change()
    df = df.dropna()
    # Target: 1 if price up in next hour, else 0
    df['target'] = (df['close'].shift(-1) > df['close']).astype(int)
    return df

# ------------------- Step 3: Train LightGBM Model -------------------
def train_model(df):
    features = ['returns', 'rsi', 'volatility', 'volume_change', 'open', 'high', 'low', 'close', 'volume']
    X = df[features]
    y = df['target']
    train_data = lgb.Dataset(X[:-100], y[:-100])  # Leave last 100 for "live" test
    params = {'objective': 'binary', 'metric': 'binary_logloss', 'learning_rate': 0.05, 'num_leaves': 31}
    model = lgb.train(params, train_data, num_boost_round=200)
    return model, features

# ------------------- Step 4: Explain with SHAP + Graphs -------------------
def explain_and_plot(model, features, X):
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X)

    # Summary Plot
    shap.summary_plot(shap_values, X, show=False)
    plt.savefig('shap_summary.png')
    plt.close()

    # Force Plot for latest prediction
    shap.force_plot(explainer.expected_value, shap_values[-1:], X.iloc[-1:], matplotlib=True, show=False)
    plt.savefig('shap_force_latest.png')
    plt.close()

    print("Graphs saved! Add to your GitHub repo for submission.")

# ------------------- Step 5: Counterfactual Risk + Trade Logic -------------------
def get_signal_and_risk(model, explainer, current_data, current_vol):
    pred = model.predict(current_data)[0]
    shap_vals = explainer.shap_values(current_data)[0]

    # Counterfactual: Simulate higher volatility
    counterfactual_data = current_data.copy()
    counterfactual_data['volatility'] *= VOL_SPIKE_FACTOR
    cf_pred = model.predict(counterfactual_data)[0]
    risk_reduction = max(0, (pred - cf_pred) / pred)  # Reduce size if riskier

    position_size = BASE_POSITION_USDT * (1 - risk_reduction)
    if position_size < 10:  # Min size to avoid idle
        return None, 0

    if pred > 0.55:  # Confidence threshold
        return 'LONG', min(LEVERAGE_MAX, 10 + 10*pred)  # Dynamic leverage
    elif pred < 0.45:
        return 'SHORT', min(LEVERAGE_MAX, 10 + 10*(1-pred))
    return None, 0

# ------------------- Main Loop (Live Trading Placeholder) -------------------
if __name__ == '__main__':
    df = fetch_data()
    df = add_features(df)
    model, features = train_model(df)
    X = df[features]

    explainer = shap.TreeExplainer(model)
    explain_and_plot(model, features, X[-100:])  # Explain recent data

    print("Bot ready! In live mode, this loop would run 24/7:")
    while False:  # Set to True during competition (on a cloud server)
        current_df = fetch_data().iloc[-1:]
        current_features = add_features(current_df)[features]
        current_vol = current_df['volatility'].values[0]

        signal, leverage = get_signal_and_risk(model, explainer, current_features, current_vol)
        if signal:
            print(f"Placing {signal} with size ${position_size:.2f} and {leverage}x leverage")
            # TODO: Replace with WEEX API order placement
            # client.place_order(symbol=SYMBOL, side=signal, size=position_size, leverage=leverage)
        time.sleep(3600)  # Wait 1 hour