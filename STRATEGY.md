# Strategy

The bot trades ETH, SOL and RAY against BTC on 15-minute candles, starting from
1 BTC of paper money. The score is the final BTC multiplied by one minus the
worst drawdown of the equity curve, so the strategy is built around two goals
in order: never give back much, and stay invested while a real uptrend runs.
Every trade costs 0.3% and must be at least 20% of total holdings, so turnover
is kept low: on the practice window the bot trades about a dozen times.

## Signals (hourly bars)

Candles are aggregated into hourly closes (every fourth 15-minute close). Three
EMAs run on those closes: fast (6h), mid (24h) and slow (72h). An asset is
*aligned* when the fast EMA is above the mid EMA and the close is above the
mid EMA.

Two entry tiers, checked hourly:

- **Strong tier.** Aligned, the slow EMA is rising over the last 12 hours,
  48-hour momentum above +0.5%, and 24-hour momentum positive. The 48-hour
  momentum gate is the workhorse: on the practice window and on resampled
  windows it kept the bot out of flat and falling markets, where trend systems
  usually bleed fees.
- **Moderate tier.** Aligned with 24-hour momentum above +1%. This keeps some
  participation in younger trends before the 48-hour gate can pass.

## Sizing

- Strong tier: start at 40% of total holdings, then pyramid +20% on each new
  24-hour high, up to a 60% per-asset cap.
- Moderate tier: 20%.
- Combined exposure is capped at 100% (scaled down proportionally).
- Orders are rounded to whole 20% steps of total holdings, matching the
  minimum trade size, and only sent when the gap to target is at least 10%.

## Exits and drawdown control

- Trend exit: the hourly close breaks below the slow EMA, or the fast EMA
  crosses below the mid EMA, persisting for 2 consecutive hours.
- Trailing stop: a position is sold in full if the 15-minute close falls more
  than 6 hourly ATRs (14-hour average true range) below its post-entry peak.
- Portfolio brake: past 5% drawdown from the equity peak, all targets halve;
  past 9%, everything is sold and entries pause for 24 steps (6 hours).
- No new buys in the last 8 steps of the 288-step window.

## Qualification fallback

An entry with no filled trade ranks below every entry that traded and takes no
prize. If nothing has traded by step 216, the bot buys 20% of the asset with
the best 24-hour momentum (provided it is above −0.5%); from step 264 the
trade is taken unconditionally. The position then follows the normal exit
rules, so the insurance costs at most about 0.12% in fees plus one short
holding period.

## Accounting

The bot mirrors the ledger's exact integer arithmetic — BTC balance, position
quantities, pending fills at the next candle's open, the 0.3% fee, and total
holdings marked at latest closes — so every order it sends is one the replay
accepts, and its weights are the replay's weights. Decisions are
deterministic: no randomness, no clock, assets iterated in sorted order.

## Validation

Parameters were chosen on the practice window (1–4 Dec 2026) and checked for
plateau robustness rather than peak fit: neighbouring values of every
parameter score within a few tenths of a percent. The strategy was also run
on block-bootstrapped windows (joint 6-hour blocks across the three assets),
on drift-removed windows, and on drift-inverted (downtrend) windows. On the
practice window it scores 1.0287 (final 1.0451 BTC, worst drawdown 1.57%,
11 trades), against 1.0689 for buy-and-hold ETH, 0.6209 for the kit's
momentum baseline, and 1.0000 for never trading. On drift-removed resamples
its median score is 0.971 and on inverted (falling) resamples 0.983, where
buy-and-hold ETH medians are 0.933 and 0.840: the drawdown controls earn
their keep exactly in the regimes where holding loses.
