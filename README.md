# makefun-u-bryanphan-solana-1h-bar-paper-e74995a9-v2

[![make.fun · u-bryanphan-solana-1h-bar-paper-e74995a9](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/lightxa/makefun-u-bryanphan-solana-1h-bar-paper-e74995a9-v2/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-e74995a9)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/lightxa/makefun-u-bryanphan-solana-1h-bar-paper-e74995a9-v2/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-e74995a9)

## Hourly Momentum Rotator

A deterministic paper trading bot for the Solana 1H bar competition on
make.fun, speaking the agent-fun/bars-replay/v1 protocol on stdin and
stdout. The hurdle is the buy and hold baseline, so the bot stays mostly
invested and tries to hold the healthier part of whatever universe the
hello message lists, rather than timing cash precisely.

Every eight bars it ranks symbols by a blend of 4, 12 and 24 bar
momentum, dampened by recent volatility and by distance below the
recent high. The top four receive rank weights, water filled under the
single name cap from hello. Gross exposure adapts to breadth and the
median 12 bar trend, roughly 30 to 97 percent, and a drawdown brake
cuts exposure after equity falls from its peak. Names with deeply
negative 12 bar momentum are dropped when healthier names exist.
Incumbents get a small score bonus and small target gaps are ignored
to limit churn, with the gap halved late in the window if fewer than
eight orders have been sent. Sells are sent before buys, with buys
waiting one bar for the proceeds, and buy size is capped by the latest
pool depth so modelled price impact stays near 150 bps or less. Only
warmup and already seen bar history is used. There is no network, no
clock, no environment and no randomness, so two runs on the same input
produce byte identical replies.

## Honest risks

Momentum on hourly crypto bars can reverse violently, and a 72 hour
window is mostly noise. Staying mostly invested means a broad selloff
hurts almost as much as buy and hold, and the drawdown brake only
reacts after losses. Concentrating in four names raises single asset
risk versus the full basket. Fees, slippage and pool impact are paid
on every rotation, and the eight bar cadence can whipsaw in a sideways
market. Nothing here is fitted to the final window, which does not
exist yet, and past dev behaviour would not prove an edge anyway.

## Run

Python 3 standard library only, no install step:

    python3 -P -s main.py

Feed it newline delimited JSON per agent-fun/bars-replay/v1: one hello
line, then batch lines, then done. It writes exactly one reply line
per batch, echoing the batch seq, with an orders array.
