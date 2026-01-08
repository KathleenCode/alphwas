WEEX AI Wars: Alpha Awakens - Explainable AI Trading Bot with Portfolio and Sentiment Twists

Project Title: Explainable AI Trading Bot with Counterfactual Risk, Sentiment Analysis, and Portfolio Management


Overview
A beginner-friendly AI trading bot for the WEEX AI Hackathon, featuring explainable predictions, counterfactual risk management, multi-pair portfolio optimization, and sentiment analysis from news.

Core Model: LightGBM for price direction prediction on 1h timeframe.
Explainability: SHAP for feature importance and decision rationale.
Risk Management: Counterfactual simulation to adjust position size dynamically.
Portfolio Twist: Manages multiple pairs (BTC, ETH, SOL) with rebalancing.
Sentiment Twist: Integrates real-time news sentiment as a model feature.
Live Trading Ready: Automated with WEEX API; meets min 10-trade rule.

Allowed Pairs: BTC/USDT, ETH/USDT, SOL/USDT (easily expandable).
Key Features

Deep AI integration with transparency.
Sentiment from CryptoPanic API for market mood.
Portfolio rebalancing for diversification and risk spread.
Generates visual explanations (SHAP plots).

Setup & Running

Fill API keys in code.
Install dependencies:Bashpip install pandas numpy lightgbm shap matplotlib requests
Run:Bashpython weex_ai_bot.py


Use screen for 24/7: screen -S weexbot; python weex_ai_bot.py
Currently prints orders — uncomment send_signed_request for live.


SHAP plots (generated on run).
Policy & AI Description: LightGBM for predictions, SHAP for explainability, sentiment/portfolio for twists, counterfactuals for risk.
