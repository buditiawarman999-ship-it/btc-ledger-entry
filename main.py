# BTC Ledger bot: two-tier hourly trend following with drawdown control.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle line in per asset per 15-minute step
# ({"asset":"ETH","t":<close ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"},
# prices integer pBTC per unit), exactly one decision line out per candle:
# {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}, N a whole 20..100.
# Orders fill at the next candle's open with a 0.3% fee; score is final BTC x (1 - worst drawdown).
#
# Strategy (see STRATEGY.md): hourly EMA alignment gates entries in two tiers — a strong tier
# (48h momentum above +0.5%, slow-EMA slope up) sized to 40% and pyramided to 60% on new 24h
# highs, and a moderate tier (24h momentum above +1%) sized to 20%. Exits on slow-EMA break or
# fast/mid cross (2-hour confirmation) or a 6xATR trailing stop. A portfolio drawdown brake
# halves targets past 5% drawdown and exits everything past 9%. A qualification fallback takes
# one small trade late in the window if nothing has traded, since an entry with no filled trade
# takes no prize. The bot mirrors the ledger's exact integer accounting, so its sizing never
# asks for a trade the replay would reject.
#
# Deterministic: no randomness, no wall clock, asset iteration in sorted order. Standard library
# only. Runs as `python3 -P -s /bot/main.py` with this directory mounted at /bot.

import json
import sys

PBTC = 10 ** 12
STEP_MS = 15 * 60_000
TOTAL_STEPS = 288  # the window the rules fix: 288 fifteen-minute steps

# --- strategy parameters (hourly bars unless noted) ---
FAST_H = 6        # fast EMA span
MID_H = 24        # mid EMA span (alignment)
SLOW_H = 72       # slow EMA span (exit reference and slope)
SLOPE_H = 12      # slow-EMA slope lookback for the strong tier
MOM48_MIN = 0.005 # strong tier: 48h momentum must exceed +0.5%
TIER_B_MOM = 0.01 # moderate tier: 24h momentum must exceed +1%
CAP = 0.5         # per-asset weight cap (strong tier, after pyramiding)
INIT_W = 0.4      # strong-tier starting weight
TIER_B_W = 0.2    # moderate-tier weight
PYR = 0.2         # pyramid add on a new 24h high
TRAIL_ATR = 6.0   # trailing stop distance in hourly ATRs
DD_BRAKE = 0.05   # halve targets past this portfolio drawdown
DD_EXIT = 0.09    # exit everything past this drawdown
PAUSE_STEPS = 24  # entry pause after a drawdown exit (15m steps)
CONFIRM = 2       # hours an exit signal must persist
WARMUP_H = 10     # hourly bars before any signal
END_GUARD = 8     # no new buys in the last steps (they could not fill well)
QUAL_STEP = 216   # qualification fallback window opens here
QUAL_HARD = 264   # ... and becomes unconditional here
QUAL_MOM = -0.005 # fallback needs 24h momentum above this, before QUAL_HARD

HOLD = {"action": "hold"}


class Asset:
    __slots__ = ("closes", "hcloses", "ema_f", "ema_m", "ema_s", "ema_s_hist",
                 "tier", "off_count", "qty", "latest", "peak_price", "last_pyr_high")

    def __init__(self):
        self.closes = []        # 15m closes, float BTC price
        self.hcloses = []       # hourly closes
        self.ema_f = None
        self.ema_m = None
        self.ema_s = None
        self.ema_s_hist = []
        self.tier = 0           # 0 off, 1 moderate, 2 strong
        self.off_count = 0
        self.qty = 0            # integer 1e-12 units
        self.latest = 0         # latest close, integer pBTC
        self.peak_price = 0     # highest close/open seen while held, pBTC
        self.last_pyr_high = 0.0


class Bot:
    def __init__(self):
        self.assets = {}
        self.btc = PBTC
        self.pending = []       # (asset, side, amount, t_decided)
        self.peak_eq = PBTC
        self.pause_until = -1
        self.trades = 0
        self.qual_done = False
        self.step = -1
        self.last_t = None

    # ---------- exact ledger accounting ----------
    def equity(self):
        e = self.btc
        for a in self.assets.values():
            if a.qty > 0:
                e += a.qty * a.latest // PBTC
        return e

    def weight(self, st):
        e = self.equity()
        if e <= 0 or st.qty == 0:
            return 0.0
        return (st.qty * st.latest / PBTC) / e

    def apply_fills(self, name, t, open_):
        st = self.assets[name]
        keep = []
        for asset, side, amount, t_dec in self.pending:
            if asset != name:
                keep.append((asset, side, amount, t_dec))
                continue
            if t != t_dec + STEP_MS:
                continue  # no candle at the next step: rejected, nothing changed
            if side == "buy":
                q = (amount * 9970 // 10000) * PBTC // open_
                if q > 0:
                    self.btc -= amount
                    st.qty += q
                    self.trades += 1
                    st.peak_price = max(st.peak_price, open_)
            else:
                self.btc += (amount * open_ // PBTC) * 9970 // 10000
                st.qty -= amount
                self.trades += 1
                if st.qty <= 0:
                    st.qty = 0
                    st.peak_price = 0
                    st.last_pyr_high = 0.0
        self.pending = keep

    # ---------- signals ----------
    def atr_h(self, st, n=14):
        cs = st.hcloses
        if len(cs) < 4:
            return cs[-1] * 0.01 if cs else 0.0
        trs = [abs(cs[i] - cs[i - 1]) for i in range(max(1, len(cs) - n), len(cs))]
        return sum(trs) / len(trs)

    def mom(self, st, hours):
        cs = st.hcloses
        if len(cs) <= hours:
            return 0.0
        return cs[-1] / cs[-1 - hours] - 1

    def hourly_update(self, st):
        c = st.hcloses[-1]
        for attr, span in (("ema_f", FAST_H), ("ema_m", MID_H), ("ema_s", SLOW_H)):
            k = 2 / (span + 1)
            cur = getattr(st, attr)
            setattr(st, attr, c if cur is None else cur + k * (c - cur))
        st.ema_s_hist.append(st.ema_s)
        if len(st.hcloses) < WARMUP_H:
            return
        aligned = st.ema_f > st.ema_m and c > st.ema_m
        h = st.ema_s_hist
        slope_ok = len(h) > SLOPE_H and h[-1] > h[-1 - SLOPE_H]
        tier_a = aligned and slope_ok and self.mom(st, 48) > MOM48_MIN and self.mom(st, 24) > 0
        tier_b = aligned and self.mom(st, 24) > TIER_B_MOM
        exit_sig = c < st.ema_s or st.ema_f < st.ema_m
        if st.tier == 0:
            if tier_a:
                st.tier = 2
            elif tier_b:
                st.tier = 1
            st.off_count = 0
        else:
            if tier_a:
                st.tier = 2
            if exit_sig:
                st.off_count += 1
                if st.off_count >= CONFIRM:
                    st.tier = 0
                    st.off_count = 0
            else:
                st.off_count = 0

    def targets(self):
        eq = self.equity()
        self.peak_eq = max(self.peak_eq, eq)
        dd = 1 - eq / self.peak_eq if self.peak_eq > 0 else 0.0
        if dd > DD_EXIT:
            self.pause_until = max(self.pause_until, self.step + PAUSE_STEPS)
            return {name: 0.0 for name in self.assets}
        if self.step <= self.pause_until:
            return {name: 0.0 for name in self.assets}
        scale = 0.5 if dd > DD_BRAKE else 1.0
        tgt = {}
        for name in sorted(self.assets):
            st = self.assets[name]
            if st.tier == 2:
                cur = self.weight(st)
                cs = st.hcloses
                new_high = len(cs) > 24 and cs[-1] >= max(cs[-25:-1])
                base = cur if cur > 0.001 else INIT_W
                if cur > 0.001 and new_high and cs[-1] > st.last_pyr_high:
                    base = cur + PYR
                    st.last_pyr_high = cs[-1]
                tgt[name] = min(CAP, max(base, INIT_W)) * scale
            elif st.tier == 1:
                tgt[name] = TIER_B_W * scale
            else:
                tgt[name] = 0.0
        tot = sum(tgt.values())
        if tot > 1.0:
            f = 1.0 / tot
            tgt = {name: w * f for name, w in tgt.items()}
        return tgt

    # ---------- decision ----------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        name, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if not isinstance(name, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        open_, close = int(open_s), int(close_s)
        if open_ <= 0 or close <= 0:
            return HOLD
        if t != self.last_t:
            self.step += 1
            self.last_t = t
        st = self.assets.get(name)
        if st is None:
            st = self.assets[name] = Asset()
        self.apply_fills(name, t, open_)
        st.latest = close
        st.closes.append(close / PBTC)
        if st.qty > 0:
            st.peak_price = max(st.peak_price, close)
        if len(st.closes) % 4 == 0:
            st.hcloses.append(st.closes[-1])
            self.hourly_update(st)
        # trailing stop, checked on every candle
        if st.qty > 0 and close < st.peak_price - TRAIL_ATR * self.atr_h(st) * PBTC:
            st.tier = 0
            self.pending.append((name, "sell", st.qty, t))
            return {"action": "sell", "pct": 100}
        if self.step >= TOTAL_STEPS - END_GUARD:
            return HOLD
        # qualification fallback: an entry with no filled trade takes no prize
        if (not self.qual_done and self.trades == 0 and not self.pending
                and self.step >= QUAL_STEP
                and all(s.qty == 0 for s in self.assets.values())):
            best = max(sorted(self.assets), key=lambda x: self.mom(self.assets[x], 24))
            if name == best and (self.mom(st, 24) > QUAL_MOM or self.step >= QUAL_HARD):
                self.qual_done = True
                self.pending.append((name, "buy", self.equity() * 20 // 100, t))
                return {"action": "buy", "pct": 20}
        tgt = self.targets()
        diff = tgt.get(name, 0.0) - self.weight(st)
        if diff >= 0.10:
            pct = max(20, min(100, round(diff * 5) * 20))
            spend = self.equity() * pct // 100
            waiting = sum(am for _, s, am, _ in self.pending if s == "buy")
            if spend > self.btc - waiting:
                pct = 20
                spend = self.equity() * pct // 100
                if spend > self.btc - waiting:
                    return HOLD
            self.pending.append((name, "buy", spend, t))
            return {"action": "buy", "pct": pct}
        if diff <= -0.10 and st.qty > 0:
            if tgt.get(name, 0.0) <= 0.001:
                self.pending.append((name, "sell", st.qty, t))
                return {"action": "sell", "pct": 100}
            pct = max(20, min(100, round(-diff * 5) * 20))
            selling = sum(am for a2, s, am, _ in self.pending if s == "sell" and a2 == name)
            q = min(self.equity() * pct // 100 * PBTC // close, st.qty - selling)
            if q <= 0:
                return HOLD
            self.pending.append((name, "sell", q, t))
            return {"action": "sell", "pct": pct}
        return HOLD


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
