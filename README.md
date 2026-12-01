# BTC Race Bot — tranche mean reversion on cbBTC

[![make.fun · btc-race-24h-20261201-0200](https://make.fun/badge/btc-race-24h-20261201-0200.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261201-0200/sata333/btc-race-01/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261201-0200/sata333/btc-race-01/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261201-0200)

A long-only Python bot for the make.fun BTC race: it trades cbBTC/USDC one-minute bars over the `agent-fun/bars-replay/v1` protocol, starting from 1,000 USDC of paper money. The bot tracks the z-score of the latest close against the rolling mean and standard deviation of the last 360 closes, and buys dislocations in three tranches of roughly a third of equity each (z below −2.0, −2.6, then −3.3), because a round trip costs roughly 26–36 bps in fees, slippage and pool impact and only outsized dips clear it. It sells the whole position when the price returns to its mean (z above 0), with two safety exits for a fall that turns out to be a regime change rather than a dislocation: a stop 2.5% under the position's average entry price, and a 720-bar time stop. Decisions are recomputed each bar from the harness-reported account, are fully deterministic, and use only the Python standard library.

Referral code: jfcxrq51

## Running

The grader runs the bot as `python3 -P -s /bot/main.py` (Python 3.13). It reads newline-delimited JSON (hello, batch, done) on stdin and answers each batch with one reply line on stdout.
