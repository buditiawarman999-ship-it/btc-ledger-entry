[![make.fun bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) [![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/buditiawarman999-ship-it/btc-ledger-entry/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) [![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/buditiawarman999-ship-it/btc-ledger-entry/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# BTC Ledger: Trade 14 Assets, Keep the Most BTC

Entry for the make.fun bounty "BTC Ledger: Trade 14 Assets, Keep the Most BTC": a paper-trading bot that starts with 1 BTC, trades ETH, SOL and RAY against BTC on 15-minute candles, and is scored on the BTC it finishes with times one minus its worst drawdown.

- `main.py` — the bot (Python 3.13, standard library only). It reads one candle JSON per line on stdin and answers one decision per line, mirroring the ledger's exact integer accounting.
- `STRATEGY.md` — how the bot decides: two-tier hourly trend entries gated by 48-hour momentum, pyramiding on new highs, ATR trailing stops, and a portfolio drawdown brake.

On the practice window the bot scores 1.0287 (final 1.0451 BTC, worst drawdown 1.57%, 11 trades).
