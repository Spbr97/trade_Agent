# tradedesk

Short-term momentum scanner for NSE stocks using the INDstocks (INDmoney) API.
Evening scan on daily charts, live trigger monitoring, trades held hours to 10 sessions.
It alerts; the human places every order.

## Status

M1-M11 (NSE core: data, engine, live monitor, alerts, journal, paper book, prediction layer)
and M13 (crypto, CoinDCX) are built and tested. BSE was added as a third market via the
same INDstocks broker/credentials as NSE. M12 (order placement) has not started.

**The central, load-bearing finding, arrived at independently multiple times and not to be
re-litigated without new data:** none of the three live rule-based setups
(`base_breakout`/`trend_pullback`/`nr7_breakout`) show a real edge on NSE, BSE, or crypto.
Measured via a matched random-timing null (not just win rate/expectancy, which can look fine
while still losing to random): all three setups underperform random entry timing on every
market tested, and NSE's -0.557R / crypto's -0.515R backtested expectancy over 2023-2026
confirm it independently. `engine/scoring.py::eligibility()` therefore blocks all three from
ever alerting (500 resolved trades / 100 OOS / +0.05R after-cost expectancy /
beat-random-by-0.10R; accuracy is descriptive, and unknown evidence fails
closed) until real evidence says otherwise. One real gross edge was found -
`rsi2<10 & above ema50` beats random by +0.067-0.077R (t>3-7) - but does not clear crypto/NSE
costs at policy-compliant position sizing (breakeven ~0.75% risk/trade); it is tracked forward
only, never live, via `research_tracker.py`.
The ML/prediction layer (M11) is methodologically rigorous (purged walk-forward, a genuinely
locked final test set, drift-checked, shadow-only) but its own honest result is "confirms no
edge to filter" (ROC-AUC ~0.5-0.56), not "found one" - it was never the broken part; it was
pointed at a population with nothing to find.
`eod_learning.py` runs a bounded, once-a-day retrain per market (NSE/BSE/crypto) against
`research_tracker.py`'s forward-collected evidence only, never the mined 2023-2026 window;
any candidate that ever clears the eligibility gate is a `review_queue.py` item, never an
automatic promotion. A separate isolated research sandbox, `tradedesk_lab/` (M14-M18), is
where further exploration (statistical-rigor re-checks, prospective forward scoring, crypto
intraday research) happens with hash-verified guarantees that it never touches or is promoted
into production - see its own `README`/`decision.py`/`forward.py` for that contract.
`tradedesk_lab/harness/` is a reusable strategy-validation gauntlet (random-entry benchmark,
walk-forward, parameter sensitivity, Monte Carlo trade-reorder, regime split, kill criteria)
built on those same tested primitives; its first real run correctly killed
`crypto_intraday_research.py`'s `MomentumContinuation` at the random-entry-benchmark stage
(p=0.986 - worse than random timing), and every run's report surfaces at `/lab`'s Harness tab.

**Automation (since 2026-10-18 on an Oracle Always Free VM, not the laptop)**: the pipeline
runs on `ubuntu@140.245.20.98` (Ubuntu 24.04 ARM, repo at `/opt/tradedesk`, user `tradedesk`)
as 35 systemd timers rendered from `deploy/schedule.json` (exported from the old Windows tasks)
plus an always-on dashboard and Cloudflare quick tunnel - see docs/cloud-deploy.md. Deploys are
`git archive HEAD` copied over and `sudo bash deploy/linux/install.sh`, which also restarts the
dashboard (a running app keeps old code otherwise) and re-records the lab's base manifest for
the deployed code. The laptop's `tradedesk-*` Windows tasks are DISABLED as a cold standby:
never run both - the hash-chained ledgers must not fork. The server has no keychain:
secrets live in root-only `/etc/tradedesk/env` (ntfy topic, keyring-file password) and an
encrypted keyring file (`tradedesk.server_keyring`, INDstocks login); `tradedesk-cli` on the
server runs the CLI with that environment. Windows-sealed backslash paths in evidence resolve
via symlinks from `deploy/linux/link_windows_paths.py` - never edit modules that hash their own
source into evidence (`digest(Path(__file__))`) to fix paths. Alerts reach the phone through ntfy
(`task_health.alert`); `scripts/send_digest.py`, hooked as ExecStopPost on the jobs it reports
on, sends close-job, end-of-day, intraday-check, multi-day-call, earnings-drift and weekly
digests; drift calls go out whenever that day's price stages loaded, even if a later
research-only stage fails the after-close job, and review items go out as one push per run. Owner's decision 2026-10-24: about 5 pushes a weekday, not 30 - drift calls, review items, trade alerts and every failure/warning push at once; job successes are not pushed; each market's day (end-of-day, intraday study, movers, multi-day calls: count, live record, top 5) comes as one evening summary at 21:15 (`digests.evening_summary`, sent even if that job fails), crypto's intraday study and movers as one morning push; the full multi-day list with stop/target is on the dashboard's Research tab.
Every multi-day call push carries each rule's live record (avg rupees per Rs 10,000 call after
charges) beside the random picks. Owner's rule (2026-10-21): phone figures count everything
cut at the trade - all charges, STT, crypto's 1% TDS (0.56% of a Rs 10,000 delivery round trip
with the DP charge, not the study's 0.39%) - and never deduct the income tax settled at the
year-end filing. Research pass bars that were pre-registered after tax stay as they were. A paper monthly
BTC/ETH plan (src/tradedesk/crypto_monthly.py, Rs 5,000 each, never sold) runs beside the
normal crypto calls, recorded and pushed once a month from tradedesk-crypto-research-tracker.
Six files deploy with CRLF bytes (.gitattributes) because sealed research cohorts hashed them so. Oracle cost safety: a `free-tier-only` quota policy, a SGD budget alert, and
`deploy/oracle/billing_guard.py` every 5 min on both the server and the laptop (kill switch at
SGD 0.30) - the owner cannot afford any Oracle charge. Each machine keeps its own accepted
resource list: accept a new resource (`--accept`) on BOTH, or the other keeps pushing it
(2026-10-24: the laptop re-pushed the default "Tenant Admin Policy" accepted only on the server). Memory safety: every batch job runs in
`tradedesk-jobs.slice` (one shared cap at 85% of RAM, so a runaway job is stopped alone while the
dashboard, tunnel and billing guard keep room), a 4 GB swap file on the boot volume cushions peaks,
and `deploy/linux/memory_guard.py` (every minute) pushes low/critical memory, any out-of-memory
kill and the all-clear. Nightly backups of data/ are pulled to the
laptop (`deploy/linux/backup.py`, `deploy/laptop/pull_backups.py`); the laptop also watches
that the server is alive (`deploy/laptop/server_watch.py`), and `deploy/linux/heartbeat.py`
(every 5 min, from 2026-12-12) pings an outside dead man's switch while `health.json` is fresh,
so a dead server is reported even with the laptop off; it does nothing until the owner puts
`DEADMAN_PING_URL` in `/etc/tradedesk/env` (docs/cloud-deploy.md step 6b). Dashboard (2026-10-18 layout): Today
(NSE/BSE, opens with earnings-drift calls), Crypto, Scoreboard, Markets, Review, Research; the
research lab is mounted at `/lab` under the same origin/port. From 2026-12-03 ~16:45 the NSE and BSE websites (Akamai) answer this server with 403 (nsearchives.nseindia.com still works); the results calendar, filings watch and the results-short, IPO and convergence trials depend on it, and stored results dates end 2027-01-18, so drift calls would stop in the Jan-Feb season if it persists. `scripts/run_hidden.py` now fails an NSE-site job once, then lets them try once every 6 hours (data/reports/nse_site_access.json; the weekly digest flags it); filings-watch is hourly. Do not route around the block; fetching from the owner's own connection is the owner's call. The block lifted by itself by 2026-12-07 and the calendar loads twice a day again (window to 2027-02-16 on 18 Dec).

**What may alert (2026-10-18)**: `profit_gate.py` judges every setup per market daily on LIVE
calls after costs (time-uniform confidence sequence, NSE+BSE pooled): TRADEABLE (lower bound >
+0.05R, 50+ calls) alerts at full size; PROVISIONAL (500+ historical gauntlet trades at +0.20R or
better on that market, NSE/BSE) alerts at a quarter size and is stopped automatically below
break-even or after 12 straight losses; `build_watchlist` takes these verdicts (score floor,
regime, filters and risk limits still apply; a missing or stale status allows nothing).
Owner-approved 2026-10-28: the momentum rule setups (`r_*` except mean-reversion triggers) are one bet, so
on one evening their alertable calls share ONE full position's risk (`evening_scan.cap_momentum_class`,
best score first); and the self-review's rolling monitor flags a setup when its 20-day window loses money
after costs (mean net R < 0, each call once), no longer when its hit rate is under 30%.
From 2026-11-05 (owner) `signal_tracker.flag_setup_failures`, the separate lifetime check behind the "underperforming" review items, judges money too: 9+ traded calls under one exit contract, 95% confident a call loses after costs; the hit rate is only reported. A 403 that survives or triggers a token refresh now logs the token ages, never the token (`rest.py`), to find the cause of the 29 Oct and 3 Nov failures.
`earnings_drift.py` is the one strategy that passed a pre-registered bar after costs
(tradedesk_lab/edge_hunt.py: liquid NSE stocks jumping 5%+ vs the market on 2x volume after
results beat the market over 20 sessions, 2016-2026 - by +1.6% BEFORE costs, about +0.7% after
the real 0.564% round trip of a Rs 10,000 call; +1.8% net a call; better above NIFTY's 200-day
average, +2.2%, than below, +0.8% - tradedesk_lab/earnings_drift_timing.py): calls after each NSE close, Rs
10,000 each, sold at +10% or the 20th close (from 2026-10-19, tradedesk_lab/takeoff_capture.py: ~32% more
rupees a year on Rs 1 lakh), no stop, stops issuing if live results trail the market. The owner's real
fills are read after each close (read-only order book, src/tradedesk/owner_trades.py) and matched
to the calls; each call says how many of the ten Rs 10,000 slots are in use. From 2026-10-24
(owner) a call whose reaction closed on a market down day (equal-weight liquid market -1% or
worse that session) is marked "DOWN DAY - weaker" and real money should skip it: in history
(live rule, exploratory split) such calls made +0.84% a call but only +0.23% over the market
(256 calls, 45% of years ahead) against +1.25% and +0.94% on other days (1,349, 91%). They are
still issued and kept on paper; calls from before the mark get one appended `annotated` event,
and the scorecard reports the two groups apart.
Tested and failed on 2026-10-18 (do not re-test without new data): the intraday playbook (ORB,
VWAP pullback, breakout-retest, first-hour momentum - tradedesk_lab/intraday_playbook.py), daily
setups' entries held 5 sessions (daily_twin_test.py), NIFTY 50 trend rules and sector rotation
(edge_hunt.py). Also failed on 2026-10-19 (the owner's algo plan): ORB with a volume filter and
VWAP band + RSI reversion on 1-minute history (tradedesk_lab/intraday_plan_test.py), dual-momentum
rotation and Donchian-55 with a 3xATR trail (tradedesk_lab/multiday_rotation.py).
Crypto multi-day alternatives also fail after 30% tax (tradedesk_lab/crypto_multiday_alternatives.py, 2026-10-20): BTC/ETH above their 200-day average and a BTC+ETH trend pair grow money but less than holding BTC and not better than random timing; top-5 coin momentum loses 66%. Liquidity-sweep fades also fail (tradedesk_lab/sweep_and_reversion.py); its multi-day dip buy
(RSI2<5 above EMA200) passes on paper but is erased by the real 0.56% round trip at Rs 10,000 a
trade - and as a 10-slot Rs 25,000 book (Rs 2.5 lakh assumed, 0.36% round trip,
tradedesk_lab/dip_book.py, 2026-10-24) it still fails: ~10%/yr, beats all 200 matched random
books, but no better than holding the market (11.6%/yr) and a 45% fall (bar 25%); charges run
~16%/yr of the capital at ~440 round trips a year. Down-day leaders fail too (2026-10-24,
tradedesk_lab/down_day_leaders.py): stocks closing up 1%+ on volume while the market fell 1%+
then trail the market by ~1.6% over 10-20 sessions in every year 2017-2026 (t -4 to -7).
That is why drift calls made on a market down day are marked weaker (see earnings_drift above).
Buying a results-day pop as it happens fails too (2026-10-28, tradedesk_lab/results_reaction.py, 15-minute
bars 2025-10 to 2026-10, 1,656 stocks, 8,927 results events): a results stock up 2% or 4% over the market on
3x usual volume loses 0.7-0.8% by the close (t -5.5 to -6.2) and 1.5-2.1% over 5-20 sessions, worse than
no-news pops - the pop tends to fade, which is why drift waits for the jump to hold into the close. The
mirror trade (short the pop, cover at 15:15) was suggested by that data, so it is judged only forward from
2026-10-29 (`run_fade_forward`, nightly 20:30, paper; pass: 150+ trades, 20+ days, t >= 2.5, both halves).
New listings fail too (2026-10-28, tradedesk_lab/new_listings.py, NSE listings 2017-2026 still listed today):
buying every debut, a 5%+ debut, or the first close above the listing-period high, held 20 or 60 sessions
after real costs - none reaches t >= 3 over entry weeks. Closest: listing-period high held 60 sessions,
+5.7% a call, +3.3% over the market, t 1.7, both halves positive, ~25 calls a year - a weak lead that
survivorship flatters, too rare to prove forward in under several years. Medians are about zero or below.
Special-situation events fail too (2026-10-31, tradedesk_lab/event_studies.py, NSE filings 2021-2026, lock-ins from listings 2017 on): buying the next open after the first rights-issue, buyback or open-offer filing, 30 sessions after a rights filing, or after a 30/90/180-day IPO lock-in expiry, held 20 or 60 sessions - none of 14 variants passes (bar: 60+ calls, t >= 3 over entry weeks, both halves). Rights-issue filings are followed by underperformance (-4.6% vs market over 20 sessions, t -5.5) and buyback filings too (-2.5%, t -3.7) - unusable long-only; avoiding them in other calls would be a new hypothesis needing its own test. Closest: lock-in day 30, +1.3% vs market, t 1.7.
Insider buying fails too (2026-10-31, tradedesk_lab/insider_buying.py, NSE SEBI-PIT disclosures 2021-01 to 2026-04, 14,604 open-market buys by promoters/directors/KMP, bought the next open after NSE published them): 4 rules (any Rs 10 lakh+, Rs 1 crore+, two insiders within 30 days, half a day's turnover) x liquid/small stocks x 20/60 sessions - none of 16 passes; the stocks rose but no more than the market (excess t -0.9 to +1.75). Closest: two insiders in Rs 1-5 crore stocks over 60 sessions, +2.8% vs market, t 1.75, all in 2021-23. NSE's PIT API returns nothing from May 2026.
Index changes fail too (2026-10-31, tradedesk_lab/index_changes.py, 249 equity press releases parsed from 1,191 NSE Indices PDFs 2016-2026, 3,178 add/drop events): index funds must buy an added stock and sell a dropped one at a known close, but by the time the release is public the move has happened - all 9 variants (large/mid/broad tier x bought the next open and sold at the pre-effective close / held 20 sessions from the effective date / dropped stocks held 20 sessions) fail. Closest: a Nifty 500 or Smallcap add held to the funds' buying close, +1.07% over the market, t 1.68, both halves positive, 580 calls - but -2.0% a call in real money after costs, so it only beats a market that fell harder. Nifty 50 / Next 50 adds are negative over the market both ways (-0.28% to -1.74%): the stock NSE promotes has already run.
Trade size does not rescue intraday (2026-11-05, tradedesk_lab/amount_test.py, 15-minute history 2025-12 to 2026-11): intraday charges fall from 0.156% at Rs 10,000 to 0.047% at Rs 1 lakh, but the playbook's 16 variants fail at all four amounts (Rs 10,000 / 25,000 / 50,000 / 1 lakh) and most lose to random timing before charges. The owner's stated target for the agent (2026-11-05) is a few successful trades that start intraday and can run 2-3 months; paper only until it earns their confidence.
Letting drift winners run fails too (2026-11-05, tradedesk_lab/drift_runner.py, 1,520 calls): 10% and 15% trails, a 60-session hold, a same-day-exit-or-carry rule and a half-and-half exit make more per call (up to +4.7%) but no more over the market (t -1.2 to 0.8) with up to 3x the fall, so the live +10% or 20th-close exit stays.
Reading results overnight fails too (2026-11-06, tradedesk_lab/results_reading.py, NSE results XBRL 2019-2026, 41,939 filings, bought at the first open after publication): 17 variants (profit up 25% and sales up 10%, a profit surprise, quiet or loud opening gap, x same day / 20 / 60 sessions / sell-at-first-close-or-trail, plus shorting weak results). Buying good numbers at the open loses by that close in every era (-1.03% a call, -0.84% vs market, t -7.0, 3,927 calls); closest long: strong results gapping 3%+ held 60 sessions, +2.01% vs market, t 1.68. The mirror (short strong results at the open, cover at the close) was judged only on held-out entries before 2023-07 and fails its bar: +0.56% a call, 62% win, +0.43% vs market, t 2.33, second half -0.07%; on later data +0.51%, 59% win, t 1.53 - much of it the whole market sliding from its open.
Because that mirror made about +0.5% a call and about 60% wins in both periods, the owner approved a forward paper trial on 2026-11-07 (`tradedesk_lab/results_short_forward.py`, nightly 20:40 from 2026-11-09; the fade's bar: 150+ trades, 20+ days, net profit at Rs 10,000, t >= 2.5, both halves; other amounts reported beside it). It collects evidence for a rule that failed in history; a pass is a proposal, never a live call.
Its paper prices cannot be had (2026-12-25, tradedesk_lab/results_short_execution.py, rule written before the run, 1,276 of the rule's trades
from 2025-10 to 2026-12 on 15-minute bars): the paper +0.63% a trade (sold at the auction open, covered at the close) becomes -0.05% when sold at the
average price of the first 15 minutes and covered at 15:15 (15:00 for futures stocks from 3 Aug to 4 Dec 2026, when brokers cut them before the closing
auction), with the 20 stocks locked at their limit booked at a further 20% loss; +0.28% (t 1.7, 45% of the paper gain) if a locked stock costs nothing
extra; about zero from 09:30. So a pass of that trial is not a proposal for real money, and no live bids and asks are to be recorded for it.
One pass is not enough for the two day-trade trials (2026-12-25, tradedesk_lab/trial_repeat.py, written before any had passed; their bars are
unchanged): the first night the fade or the results short meets its bar, a fresh block of the next 20 trading days is read once and needs mean
net > 0, mean lead > 0, t >= 1.0. Read nightly, a worthless day trade meets its bar 4.4% of the time, with the repeat 0.7%. Convergence and IPOs
pass on their own bar, met once (amended the same day, before either had a closed call): simulated from their own calls, a worthless rule meets
that bar within four years in only 2-3% of cases, while a repeat would have cut the chance of recognising a real lead within three years from 65%
to 25% (IPOs) and from 84% to 36% (convergence). The weekly digest says where each stands; "PASSED TWICE" (day trades) or "PASSED on <date>" (slow
trials) is a proposal, never an order. The digest also reports, never judges, the 40 convergence calls entered 17 Aug-8 Nov 2026 that fell between
the study and its trial (tradedesk_lab/convergence_unscored.csv, picked by the rule alone; five had closed before the list was made and were inside that morning's 204-call average, 35 close by 20 January 2027, the last on 3 February).
Institutional stakes fail too (2026-11-06, tradedesk_lab/institutional_stakes.py, NSE shareholding XBRL, entries 2022-2026, 36,977 filings): 24 variants (FPI up, mutual funds up, both, rising two quarters, under-owned stocks found, more funds holding x liquid/small x 20/60 sessions). Closest: FPI and mutual funds both up in liquid stocks held 60 sessions, +3.78% vs market, t 1.99, about what the best of 24 tries gives by chance.
Bulk and block deals fail too (2026-11-07, tradedesk_lab/bulk_block_deals.py, NSE deal lists 2016-2026; use its CSV form, the JSON form silently stops at 70 rows): 26 variants (a named domestic fund buying, any big one-sided buyer, a fund in the block window, a repeat buyer x same day / 20 / 60 sessions x liquid/small, plus shorting big one-sided sellers). Closest: a fund's bulk buy in a liquid stock held 60 sessions, +2.53% vs market, t 2.08, both halves positive, 363 calls.
Convergence is a live lead, not a proven edge (2026-11-07, tradedesk_lab/convergence.py, convergence_checks.py): a liquid stock showing 2 of 3 near-miss signals (a domestic fund's bulk buy, FPI and mutual funds both raising stakes, strong results gapping 3%+) within 60 sessions, bought at the next open and held 60 sessions, passes its six-part bar: 199 calls 2021-2026, +6.75% net, +5.88% vs market, t 3.28, +5.47% vs equally strong stocks, t 3.06. The signals were picked after seeing them, so it needs forward proof. Its first timing placebo failed (42.2%) because moving events earlier buys ahead of the news; the later-only placebo holds (1.8%). 42% of its summed excess is 5 stocks. Forward paper trial from 2026-11-09 (`tradedesk_lab/convergence_forward.py`, nightly 21:00; 30+ closed calls, net profit, t >= 2.0 over the market, both halves), which takes over a year; a pass is a proposal, never a live call.
Participant positioning fails too (2026-11-07, tradedesk_lab/positioning.py, NSE's daily participant open interest 2018-2026): following or fading FII's index-futures long share, fading retail clients', and FII shifts, at 1, 5 and 20 sessions on the Nifty, 12 variants, each side judged against simply being long. Day trades lose to costs either way; best: fade retail over 20 sessions, +0.63% vs drift, t 1.05, 75 trades. As a drift filter it fails too: friendly positioning makes more rupees but no more over the market (t -0.34).
IPOs that open 10-30% over the issue price keep rising, a lead that failed its second sample on 2026-12-25, see below (2026-11-07, tradedesk_lab/ipo_listing.py, ipo_checks.py, 457 mainboard IPOs 2016-2026): 20 sessions from the listing open +7.58%, +7.80% vs market, t 3.55, 101 IPOs, all 11 years positive, surviving every committed attack; a buyer after charges and a 1% worse entry makes +5.95% a call, median +4.10%, 55% win. Under 10% and over 30% show nothing and no test favours selling at the open. Listing-day trading opens at 10:00 after an auction; issues under Rs 250 crore cannot be sold the same day. Forward paper trial from 2026-11-09 (`ipo_forward.py`, nightly 20:50; 30+ closed calls, net profit, t >= 2.0, both halves). The 9:20 straddle cannot be settled by a model: `straddle_model.py` failed its own credibility line against our real trades, and one time-decay assumption moved it from -Rs 710 to +Rs 692 a day.
Simple Nifty timing fails too (2026-11-07, tradedesk_lab/index_timing.py): first-half-hour momentum into the last half hour has no edge even before costs (+0.0004%, 633 days 2024-2026); the overnight drift is real before costs (+0.09% a night, 2016-2026) but +0.01% after index-future costs, t 0.76; shorting the session -0.02%. The results short may be partly untradable: the broker's calculator asks 20% margin on larger stocks but 100% on 5 of 11 recent signals, so its forward trial records each trade's margin and reports the shortable group apart.
The owner's one number (2026-11-07, `src/tradedesk/money_board.py`, nightly 21:10, top of the Scoreboard tab): rupees after charges against holding the Nifty over the same days. Drift is scored as the book Rs 1 lakh could hold (ten Rs 10,000 slots, skipping marked calls and calls with every slot full), not all paper calls. Options are divided by one lot's margin at its expiry-day need, from NSE Clearing's published risk file (`scripts/option_margin.py`; owner, 2026-12-25: online figures are good enough until real trading starts): Rs 3 lakh plain (Rs 2.1-2.5 lakh on other days), Rs 1.6 lakh protected (about Rs 85,000), Rs 1.5 lakh for the condor (about Rs 80,000 when opened). The same method lands within 6% of the broker's own single-option quotes. Owner's framing the same day: IPO allotments already make them money, so IPOs do not count as the agent earning; a stop date of 2027-03-31 was proposed if nothing has passed forward by then.
Drift as a Rs 1 lakh book, by period (2026-11-07, tradedesk_lab/drift_months.py): the owner's bar is total profit above total loss. Over 2016-2026 ten slots made Rs 1,01,318 without compounding (profit Rs 2,83,582, loss Rs 1,82,264), beating loss in 68% of months and 70% of quarters but only 8 of 10 full years (2016, 2022), so its committed period bar fails. 2025 made +Rs 958 and 2026 so far -Rs 18. The Nifty's yearly gains on Rs 1 lakh sum to about Rs 1,22,300 for 2017-2026 and beat the book in 6 of 10 years. A 60-session pause was not adopted: it cuts the worst fall 37% but costs 17% of the rupees, over its 10% limit; no other window may be tried. Straddles get an untestable risk limit on the board instead: PAUSE if the last 20 sessions sum to a loss.
Buyback tenders fail too (2026-12-25, tradedesk_lab/buyback_tender.py and buyback_events.csv, rule and eight-part bar committed before the run, 129 NSE tender buybacks 2021 to Sep 2026 with an offer 10%+ above the market on the buying morning, small-holder acceptance read from the completion notices): bought the session before the ex-date, everything tendered, the rest sold after settlement, it makes +2.07% a call after charges and profit 1.98 times loss, in all 200 orders of the Rs 1 lakh book (median +Rs 46,976), but no more than the market (-0.49% a call, t -0.23; the Nifty made Rs 60,474 on Rs 1 lakh). The tender adds 6.7% a call and the stock then falls 7.2% behind the market (t -6.9): the price before the record date already charges for the right. No other gap, size, holding rule or haircut is to be tried on these events. Final offer prices look ahead: L&T 2023 and Zydus 2026 were raised the evening after the buying day.
The IPO lead fails on IPOs it had never seen (2026-12-25, tradedesk_lab/ipo_second_sample.py and .csv, rule and four-part bar committed before the one run; all 314 main-board IPOs listed on NSE from Sep 2006 to 13 Oct 2016, priced from NSE's daily files, later-delisted companies included): the 77 that opened 10-30% up lose 5.8% a call after charges (36% win, profit 0.55 of loss) and trail the market by 4.9% (t -1.64), both halves negative; without 2008 still -2.4% a call. Recounted from the raw files with separate code: the same. The 65 from before listing-day auctions began (20 Jan 2012) lost 8.3% a call; the 12 since made 7.9% (8 won, lead t 1.8), like the first study's, but 12 prove nothing and that split was only to be reported. By the rule fixed before the run the lead counts as zero in every profit estimate until the forward trial, unchanged, decides; no other band, hold or entry is to be judged on these IPOs. Even in the first study's own IPOs (107 by now) the lead needs the opening price: +6.2% over the market bought at the open, +5.2% at 1% above it, +4.1% at the day's average, +2.8% at the first close, and +0.6% when the first close also decides which to buy.
Owner's operating manual from 2026-11-11 (docs/nifty-swing-manual.md): a Nifty 50 swing system, long only, 2-10 sessions, 3 positions, 0.5% risk a trade, paper only, no strategy traded before it passes on history; and from the same day the owner is ASKED IN CHAT before anything in the agent is changed (proposals welcome). Its first validation fails (2026-11-11, tradedesk_lab/nifty_swing.py, the index as it stood each day 2017-2026): seven daily-bar rules (EMA pullback, breakout-retest, relative strength, momentum, structure break, liquidity sweep, support bounce) under one plan (1.5-ATR stop, half off at +2R, rest at +3R or the 10th close) all lose, -0.11R to -0.23R a trade after charges, in and out of sample, none ahead of buying any index stock on any day (-0.14R) and three significantly behind it. Before charges any-day entries make +0.002R; charges are 0.14R because Rs 500 of risk buys only about Rs 12,800 of stock; the stop is hit on 43% of trades and the stop-and-target plan gives up the +0.26% a plain ten-session hold makes. No swing strategy is approved for paper; the manual's answer is NO TRADE until a new hypothesis passes its own bar.
The manual's plan on drift signals fails too (2026-11-11, tradedesk_lab/drift_swing.py, 1,605 calls, all liquid stocks by the owner's agreement): the same calls traded with the 1.5-ATR stop, +2R/+3R targets, 10-session limit and three positions make +0.027R a trade (in sample +0.169R, out of sample -0.030R) and a Rs 1 lakh book of +Rs 9,009 in ten years, against +Rs 1,03,205 for drift's own ten-slot +10%-or-20th-close exit; on the same calls the manual plan returns +0.17% of the money against +1.31% (t -3.7). Under that same plan drift signals still beat any-day entries by +0.238R (t 4.66, both periods): the signal is real and a tight stop wastes it. The live exit stays; no ATR stop, R target or 10-session limit is to be re-tested on drift calls.
Drift's Rs 1 lakh cannot be used better by size or by ranking (2026-11-11, tradedesk_lab/drift_capital.py, 200 random same-day orders each): 5 x Rs 20,000 and 4 x Rs 25,000 pay lower charges (0.40%, 0.36% against 0.58%) but make no more (median +Rs 65,241 and +Rs 85,663 against +Rs 88,024 for ten Rs 10,000 slots) with falls 1.6-1.7 times as deep; taking the biggest reaction, the biggest volume multiple or the most traded stock first predicts nothing per call (t 0.38, 0.09, -1.48). The live slots and arrival order stay. The same run shows the live book made +Rs 84,829 on the first half of its calls and +Rs 3,298 on the second (from 2024-02-15): per call +1.82% then +0.86%, over the market +0.84% (t 2.67) then +0.59% (t 1.19); by year 2024 +2.68%, 2025 -0.46%, 2026 +0.49% a call. Calls still beat the market every year, by less lately; a long-only book earns little when the market goes nowhere.
A hedged 9:20 straddle is in a forward paper trial from 2026-11-11 (owner approved; tradedesk_lab/hedged_straddle.py, replay of the 14 saved sessions, which reproduces the live straddle ledger to the paisa): the live entry plus a call 300 points above and a put 300 below bought as protection keeps about half the income - with the 30% stop +Rs 12,678 a lot (profit Rs 21,388, loss Rs 8,710), with the 40% stop +Rs 10,574 (Rs 14,263, Rs 3,689), against +Rs 24,659 and +Rs 24,383 unhedged - and without stops it loses Rs 14,093. Mean cap Rs 6,775 a session; the margin of the four-leg position comes from NSE's risk file since 2026-12-25 (Rs 1.39-1.56 lakh on expiry days, Rs 79,000-86,000 on others), so bar 4 is judged on Rs 1.6 lakh. Forward bar fixed in the module: 60 sessions, profit 1.5 times loss, inside the cap, last 20 sessions positive, ahead of the Nifty on the real margin. `tradedesk-hedged-straddle-forward` (weekdays 15:45, scripts/hedged_straddle_forward.py) replays each day's saved minutes into data/m14_m18/hedged_straddle/ledger.jsonl without touching the live watcher, and the money board shows the three books per lot and per Rs 1 lakh.
From 2026-11-13 the owner lets the agent change things without asking ("hard rule is profit"); the standing limits stay: no orders, paper only until a bar is passed, bars fixed before a run.
Drift with its free slots in the Nifty passed on 2026-11-13 BY AN ACCIDENT OF CALL ORDER - see the 2026-11-18 correction below (tradedesk_lab/drift_core.py): the ten-slot book holds only 3.95 slots on average, so about 60% of the Rs 1 lakh sat idle and the board compared a mostly idle book with money fully in the market. Keeping every free slot in the Nifty and paying one index round trip (0.35%) per call made Rs 1,57,215 over 2016-2026 against Rs 1,19,245 for holding the Nifty and Rs 1,03,115 for the plain book; ahead in 7 of 10 years and both halves; worst fall equal to the Nifty's (Rs 46,123), far deeper than the plain book's. A liquid fund for the idle cash instead gives Rs 1,33,583-1,42,723 (5-6.5%) with the plain book's small falls (reported, not judged). The money board shows "Drift + Nifty in free slots" from that day, scored on the live calls (`money_board.core_index_inr`).
The protected straddle held overnight fails (2026-11-13, tradedesk_lab/overnight_straddle.py, after Bhat, Pandey & Rao 2024: Nifty option sellers are paid overnight, not in the day): sold at 15:15 with 300-point protection and closed at the next 09:20, 12 saved nights lost Rs 8,623 a lot (2 won); unprotected it lost Rs 15,256. No forward trial; do not re-run with another time, width or stop.
Drift without survivorship FAILS its bar (2026-11-14, tradedesk_lab/drift_survivors.py on NSE's daily bhavcopy, tradedesk_lab/bhavcopy.py: 2,521 sessions 2016-2026 with every delisted and renamed stock, kept in data/m14_m18/bhavcopy/): with the 810 stocks INDstocks leaves out, 1,664 calls make +1.09% a call after charges and +0.51% over the market, but t 1.42 over entry weeks (bar 2.0; survivors alone: 1,609 calls, +1.18%, t 2.21). The 46 added calls lost 1.37% a call - Jet Airways 2018, DHFL 2019, Ujjivan, Reliance Capital, Future Retail: collapses a survivors-only history cannot hold. Profit still beats loss (Rs 2,91,612 vs 2,02,332 on the ten-slot book) and Drift + Nifty in free slots passed drift_core's bar on these calls in one unordered run (Rs 1,43,405 vs the Nifty's 1,19,493; not a real pass, see the 2026-11-18 correction), but drift's lead over the market is not proven: real money should not lean on it; the paper record continues and HISTORY stays (gap 0.10 points, under the 0.2 line). NSE's PREVCLOSE is NOT adjusted on ex-dates; splits come from corporate_actions plus a deep-ratio guard. From the same day every new study reports 2020 and 2022 (stress years) and who is on the other side and why it could fail (owner's Quant Desk plan); the plan's nightly ten-hypothesis search and 18/25 score were rejected (multiple testing, no random benchmark). The ten-slot book's rupees used to move by ~10 trades between runs because same-session calls arrived in DuckDB's unordered DISTINCT order; from 2026-11-18 `edge_hunt.load_panels` orders events by date and symbol, so lab runs repeat exactly.
Drift + Nifty did NOT pass (correction, 2026-11-18): with the fixed order its unchanged bar fails (ahead in 6 of 10 full years, 2026 counted while still running), and over 200 random same-day orders it passes in only 19.5% - behind the Nifty in 2018, 2022 and 2025 in essentially every order, ahead in both halves in 44%. It does end with more rupees than the Nifty in all 200 orders (median Rs 1,45,548 vs Rs 1,20,209, worst fall within the bar), so it is a weak lead, not an approved way to hold real money; the money board keeps scoring it on paper. Any study whose book depends on same-day order must report the share of random orders that pass, not one order. Checked the same day: the live +10%-or-20th-close exit (tradedesk_lab/takeoff_capture.py) does not depend on order - over 200 random same-day orders it makes more book rupees than the 20-session rule in all 200 and at least its 1.2x bar in 97% (median 1.52x); the other drift studies were judged per call (drift_runner, drift_swing, drift_survivors' t) or already shuffled (drift_months, drift_capital).
Drift timing (2026-10-28, tradedesk_lab/drift_timing.py): buying the reaction day's close instead of the next
open adds nothing (+0.01% a call, t 0.8). Dating results by filing time - judging intraday-filed results on
the same day's close and calling a session sooner - made +1.6% more a call on 28 paired events (t 1.4): under
its bar (30 pairs, t 2.0). Re-run 2026-12-20 on filings back to 2021: it prints a pass (228 pairs, t 2.31) that
does NOT count - a pair must still qualify at the next close, which the early buyer cannot know at that open;
with the 80 faders (-2.66% each) put back the earlier call gains +0.01%, t 0.02. Live timing stays; do not re-test.
Drift's idle cash in a liquid fund fails its bar (2026-12-20, tradedesk_lab/cash_buffer.py, redemptions taking two
sessions, 3.5%, 200 random orders): none of five policies passes; closest, cash kept for two slots, Rs 1,05,741
against the plain book's Rs 84,844 but ahead in 7 of 10 years (bar 8). Skipping stocks under surveillance (BE/BZ)
or down by half fails too (tradedesk_lab/crash_exclusion.py): the flagged calls make money (+1.53% and +0.64%).
Owner, 2026-12-25: no real trade until the agent is confident it is profitable, so zero real orders is expected;
do not ask for fills, a broker choice or broker-app figures until then.
Drift reads results dates from two sources from 2026-12-25: the exchange's calendar and the companies' own stored
results filings (`earnings_drift.filed_results`, `with_filed`; the calendar's date wins). On what was stored at 16:00
those evenings it finds all four calls missed for late calendar dates (TITAN, VINCOFE, TALBROAUTO, STYLEBAAZA), and no
other call of the last 90 days appears or disappears. The evening multi-day list now opens "PAPER TEST, do not buy" and
gives no buy day, stop or target, because every rule in it loses money after charges.
Recording fixes (2026-12-23): `earnings_drift.run` now replays the earlier stored sessions and appends a
`missed` event (recorded and pushed, never entered) for any call it should have made; the first run found 10
(six from the Sunday 8 Nov special session, which the weekday job never judged, plus TITAN, VINCOFE, TALBROAUTO,
STYLEBAAZA, whose results dates arrived after that evening). The live record, its stop and the exit push are
judged on the lead over the market AFTER charges (`net_excess`; `excess_return` stays stored before them), and
proof needs ~1,134 closed calls (`calls_for_proof`: the lead's spread 0.082 and entry-week overlap 1.48), not 92;
the money board's Drift + Nifty row has its own verdict. The grader (`outcome_resolver`) read `atr` from the scan's
feature row, which stores `atr14`, so every open above the trigger was graded chased: 3,434 NSE and 3,612 BSE
calls. It reads `atr14` now and fails closed without one. `scripts/regrade_chased.py` re-graded them into
data/reports/<market>_signal_regraded.jsonl/.json (trackers untouched): -0.44R (NSE) and -0.32R (BSE) a traded
call; with them the non-legacy record moves from -0.57R to -0.52R (NSE) and -0.47R to -0.42R (BSE). No verdict changes.
What the missed calls would have made is recorded apart once they close (`missed_result`, from 2026-12-25; never in the live record): with the first
ten back in, 102 closed calls average +2.7% after charges and +0.6% over the market, against +3.1% and +0.9% for the 92 the agent made.
Results season alarm (2026-12-25, `results_calendar.season_alarm`, hooked to tradedesk-results-calendar): from 11 days after a quarter ends to its filing
deadline (11 Jan-15 Feb), one urgent push a day when the exchange's calendar was last read over 23 hours ago or lists no results for the next 3 sessions.
Drift by market state (2026-10-28, tradedesk_lab/drift_market_split.py, live exit, 1,602 calls): reactions on a
market down day while NIFTY is below its 200-day average lost -1.5% a call (-2.1% vs market, t -2.2, 1 of 8
years positive, 87 calls) - real money should skip them; with NIFTY above its 200-day, down-day calls were the
best group (+2.2% a call, 8/10 years). So from 2026-10-28 (owner left the call to the agent) the live mark is
"FALLING-MARKET DOWN DAY - skip with real money" (`earnings_drift.skip_real_money`: down day AND NIFTY below
its 200-day); down-day calls in a rising market are normal calls. The scorecard reports those skip-marked calls apart from the calls to take (`by_real_money`). The raw `down_day` flag and the paper
record's down-day split are unchanged. The Rs 10,000 delivery round trip is 0.56%, not 0.39%.
Option income (9:20 straddle, Friday iron condor) cannot be backtested - INDstocks' expired-contract
candles return nothing yet - so `tradedesk_lab/option_income.py` paper-trades both FORWARD on real
Nifty quotes (scripts/option_income_watch.py, weekdays 09:17-15:20, saves every minute's chain);
the straddle's bar (written 2026-12-25, read once by the money board) judges only the 40% stop on the first 60
sessions from 2026-12-28, to about 2027-03-24: profit 1.5 times loss, t >= 2.0, last 20 sessions positive, ahead of
the Nifty on Rs 3 lakh. The 45 sessions before it had been seen and never count (Rs +38,976, 32 won, t 2.5, falling
from Rs 1,330 a session in October to Rs 478 in December). The condor has no bar. Paper only, one lot; F&O brokerage provisional. STT on sold options is 0.15% from 2026-04-01 (NSE circular
FATAX73524); rows up to 2026-12-24 were charged 0.1%, about Rs 9.5 a straddle session too little, and are not
rewritten. From 2026-10-31 the summary also reports each straddle rule's risk (worst open loss of a day, the both-legs-stopped day in average winning days, stop fill overshoot; older trades replayed from the saved minute chains), because a high win rate hides it.

**Scope limits, by design, not oversight**: paper trading and the live risk manager remain
NSE-only (crypto/BSE have no paper book to grade against). Crypto/BSE calls are
research/paper-only. The review-queue's self-analysis loop (`rolling_failure_monitor.py` ->
`self_review/orchestrate.py` -> `config_tuning.py`/`replacement_search.py`/`detector_authoring.py`
-> the harness gauntlet -> one human approval -> `apply()`) was NSE-only through 2026-09-26;
from 2026-09-27 it covers all three markets - crypto first (explicit user decision: the
loop's own validation path never depended on a paper book, only on the harness gauntlet's
backtest-based rigor, already market-generic), then BSE the same day on the same reasoning
(it runs the identical daily engine as NSE/crypto, so the earlier crypto exception applied
equally to it). Scheduled daily for all three (`tradedesk-nse-self-review` 16:25, after
`tradedesk-after-close`; `tradedesk-bse-self-review` 17:10, after the BSE research tracker that holds its store from 17:00 (2026-11-07: both at 16:40 made it fail on the lock; 2026-11-11: moved from 16:40/16:50, with BSE movers to 17:12 and the probation desk to 17:20, because `tradedesk-bse-after-close` now holds the store past 16:40 - its signal-tracker stage grew from 5 to 14 minutes in early November); `tradedesk-crypto-self-review` twice,
00:20 and 13:45, matching its 24/7 data).
**Retirement is per-market and never leaves a market with nothing being worked on**
(2026-09-29): `config/setups.yaml` serves every market, so an approved retirement adds the
market to that setup's `retired_markets` (never flips `enabled`, which would also switch it
off on the other markets); the setup keeps scanning there but `build_watchlist` rejects it
("retired by self-review on <market>"), so it never alerts yet is still logged
(`TrackedSignal.shadow`) and graded. Every self-review run with a flagged or retired setup
also runs `self_review/replacement_search.py`: improvement variants of those setups (their
own pattern + new trend/indicator filters and exits) and a grammar of new methods
(`tradedesk_lab/candidates/rules.py`: breakouts, momentum/MA/MACD crosses, squeezes, volume
thrusts, mean reversion), continuing from where the last run stopped and re-testing old
results on fresh data after 14 days. A candidate becomes a NEW_DETECTOR proposal only if it
clears the full gauntlet, +0.10R over random, a Bonferroni-adjusted random-benchmark p-value
and beats the retired setups' own forward result - the bar is never lowered to produce a
winner. A passing candidate already installed on that market, or whose entries a live rule
setup already takes more than half the time (`replacement_search.MAX_LIVE_OVERLAP`, measured on
the same history), is not proposed (2026-10-20: a Donchian-55 proposal was 100% inside the live
Donchian-20); 2026-10-24: improvement variants of rule setups skipped this check and sent six
proposals 97-100% inside live setups - they are now measured too, and count as one idea per base setup). 2026-10-25: the gauntlet's random stage was biased against random entries (drawn inside each real trade's window, force-closed at its exit, fixed target) and the lab ranked stocks by today's liquidity. The search now judges candidates on `tradedesk_lab/harness/fair_null.py` (random entries on any day the stock was in the point-in-time top 100 of 300, same exit, 20,000 cohorts, Bonferroni floor p 0.0001) and re-tests earlier passes first. Under it none of the ten installed `r_*` rules beats random by +0.10R (margins -0.28R to +0.05R; only NSE r_tsmom60_rsi_momentum is close, and adds +0.25R over random on its own filter days, p 0.00005): their history edge was mostly holding strong stocks with a trailing exit in a rising market. Owner's decision: they keep scanning and calling (replace, never blank), and a pass that fails the retest keeps its quarter-size permission until `profit_gate.GRANDFATHER_UNTIL` (2026-11-08), flagged on the scoreboard, for the owner to decide. The search judges candidates on sane bars only (`detector_authoring.sane_bars`): impossible bars are dropped and crypto history starts in 2021, because CoinDCX's 2018-2020 daily history is about 10% corrupt. The Review tab's "Replacement research" panel shows the plan and leaderboard.
**Replace, never retire into a blank** (owner's rule, 2026-10-18): the loop no longer raises retire-only items. A sustained failure stays on its market's roster (and stays a research target) until a candidate beats it; that candidate is one NEW_DETECTOR proposal whose `replaces` lists the setups it beat - only the original three or setups the profit gate has judged NO EDGE/STOPPED on live rupees (`orchestrate.failing_on_money`, 2026-10-21: the target-hit-rate monitor flags every trailing-exit trend setup, so swaps were set to retire live, gate-cleared setups), and `apply()` adds it and moves those to `retired_markets` in a single commit. The 2026-09-30 retire-only changes were restored the same day.
Full spec and milestone list: PLAN.md.

## Hard rules
- NEVER call or implement order placement, modification or cancellation unless the task explicitly says "Milestone M12".
- The API reference is docs/indstocks-api.md. Never guess endpoints, fields, formats or limits; read the doc.
- Every INDstocks call goes through broker/indstocks/ratelimit.py. Never exceed documented limits.
- NEVER hardcode tokens or the TOTP secret. Tokens live in memory; the TOTP secret comes from keyring.
- The live scanner and the backtester share engine/engine.py. No live-only or backtest-only signal logic.
- Fills are gap-aware everywhere: an open beyond a stop or trigger fills at the open.
- Overnight positions are long-only.
- No feature, signal or label may use data from after its timestamp. Every setup and feature has a look-ahead or leakage test.
- Portfolio limits (heat, positions, sector caps, daily and weekly limits) apply in backtests, paper book and live alike.
- Fail closed: stale data, a disconnected feed or API errors pause alerts and raise a health alert.
- Never block the asyncio event loop; CPU-heavy work runs in a worker thread.
- Timezone is Asia/Kolkata. Candle logic uses exchange timestamps, not the local clock.
- Claude output is advisory text only; it can never create a signal or change a price, level or quantity.
- The prediction layer can only lower grades or size, never raise size beyond config caps.
- Changes under engine/, setups/, live/ or data/ must pass tests/replay and tests/gaps.

## Commands
- Tests: uv run pytest
- Lint and types: uv run ruff check . && uv run mypy src
- Config check: uv run tradedesk config check
- Cost breakdown: uv run tradedesk costs --type delivery --qty 20 --entry 842 --exit 890
- Credentials: uv run tradedesk auth setup [--stdin] | auth status | auth check | auth clear   (keychain only; hidden input only works in a real Windows console, not Git Bash/mintty)
- Instruments: uv run tradedesk instruments refresh
- Candles / quote / stream: uv run tradedesk candles NSE_3045 --interval 1day --days 30 | quote NSE_3045 | stream NSE:3045 --seconds 30
- Data store: uv run tradedesk data sync-instruments | data load [--interval 1day] | data import-actions <nse.csv> | data import-results <nse.csv> | data quality [--out data/reports/q.csv] | data universe [--on YYYY-MM-DD] | data status
- Crypto data (M13, CoinDCX, no credentials needed): same data subcommands with `--market crypto` -> data/crypto.duckdb by default; scrip codes are `CDX_<coindcx_name>` e.g. CDX_BTCINR
- Live session: uv run tradedesk live [--watchlist data/watchlists/<date>.json] [--until 15:35] [--market nse|bse]   -> records data/sessions/<date>.jsonl (or data/sessions/<market>/<date>.jsonl, own journal, for bse/crypto)
- Replay: uv run tradedesk replay data/sessions/<date>.jsonl --watchlist data/watchlists/<date>.json [--alerts]
- Claude: uv run tradedesk scan --claude notify|veto ; uv run tradedesk review week ; uv run tradedesk mcp (also .mcp.json + .claude/skills analyze|review|backtest)
- Journal: uv run tradedesk journal fill <signal_id> --qty --price | journal exit <id> --qty --price --reason | journal stop <id> --to | journal positions | journal tag <id> rule_break "note" | journal stats | journal orders
- Paper book: uv run tradedesk paper update [--date]   (run after the close and `data load`)
- Alerts: uv run tradedesk alerts setup-telegram | alerts telegram-chat-id | alerts test ; dashboard: uv run tradedesk dashboard [--watchlist ...] [--session ...] [--journal data/journal.sqlite] (live embeds it by default at 127.0.0.1:8765; Today tab is the live view, Performance tab is EOD + weekly/monthly from the paper book)
- Evening scan: uv run tradedesk scan [--date YYYY-MM-DD] [--setup base_breakout] [--charts]   -> data/watchlists/<date>.json (+ PNGs)
- Backtest: uv run tradedesk backtest --setup base_breakout --from 2023-09-01 [--to ...] [--split 2025-09-01] [--out data/reports/trades.csv]
- Train model (shadow): uv run tradedesk train --from 2023-09-01 [--to ...] [--setup base_breakout] [--splits 4] [--dataset data/reports/ds.csv] [--final-test-frac 0.2] [--auto-threshold/--fixed-threshold]   -> data/models/<version>.joblib (+ .json); prints validation vs FINAL TEST metrics separately, a per-setup breakdown and a rules-vs-rules+ML economic comparison. `scan` then logs shadow probabilities to data/models/shadow.jsonl.
- Drift check: uv run tradedesk ml check-drift [--shadow-log data/models/shadow.jsonl] [--review-path data/reviews/queue.jsonl]   (also runs as a step of tradedesk-after-close; flags a review-queue item, never edits config/ml.yaml)

## Conventions
- Money and rates are `Decimal`, never float. Config percentages are fractions (0.001 = 0.1%). Market-data prices are float (pandas/DuckDB bound); accounting money is Decimal.
- Cost lines are rounded half-up to the paisa individually before summing; STT and stamp duty are rounded to the nearest RUPEE per trade. GST = 18% x (brokerage + exchange txn + SEBI) - not IPFT/STT/stamp. Brokerage = 0.1% capped at Rs 5 with a Rs 2 minimum.
- Net R:R = (gross reward − costs to target) / (gross risk + costs to stop). A stop-out loses more than 1R.
- The cost calculator never infers intraday vs delivery; the caller passes `TradeType`. Same-day buy+sell is INTRADAY.
- Charge rates live in config/risk.yaml under `costs:`. Real contract-note figures live in tests/golden/contract_notes.yaml; if INDmoney changes pricing, update both. tests/golden/rate_card_examples.yaml is a provisional stand-in for a missing real intraday note - delete once a real one lands.
- INDstocks facts baked into broker/indstocks/: REST codes are `NSE_3045`, WebSocket codes `NSE:3045`; candle `ts` is the OPEN time in epoch seconds, requests use epoch ms; ≤5 codes per candle call, ≤1000 per quote call, ≤3000 instruments per WS connection; one TOTP token live at a time (24h, 1 generation/min). From 2026-11-20 REST serves index candles and quotes only as `NIDX_`/`BIDX_` + id (`NSE_40000001` now answers DATA_NOT_AVAILABLE); `rest.api_code` translates at the boundary and stored data keeps `NSE_`/`BSE_` codes. The outage stopped the trading calendar at 2026-11-19, so after-close re-scanned that day, rewrote its watchlist and failed M9 on 20/23/25 Nov; the original file was restored from the 2026-11-20 backup (hash matches the evidence), the rewritten copy is in data/reports/rewritten_watchlists/, and those three sessions have no real evening scan. NSE gives a stock moved to trade-for-trade (series BE/BZ) a NEW security id and INDstocks drops the old one with an empty answer, no error (Raymond 2859 -> 6005, 2026-12-11: one M8 record could not resolve and after-close failed 14-18 Dec; 112 stored stocks had gone dark). `data/moved_scrips.py`: `sync-instruments` writes data/moved_scrips.json, the client asks for the new id, bars stay under the old code, and those stocks get no new scan or drift call. Follow the endpoint pages and the OpenAPI spec, never the doc's FAQ (it contradicts them).
- Indicators (engine/indicators.py) are hand-written pandas with TradingView conventions (ema seeded on first value; rma = Wilder, SMA-seeded, na until n finite values; population stdev). No TA-Lib: its C DLL hits Windows Smart App Control on this machine.
- Pattern detectors (engine/patterns.py) evaluate the LAST bar of the frame they receive and return geometry models; look-ahead freedom comes from slicing the frame to the evaluation date. Pivots carry `confirmed_at`.
- tests/engine/test_indicators.py::test_daily_features_have_no_look_ahead is the leakage test for every feature column; extend `daily_features` and it is covered automatically.
- engine/engine.py::scan_day is THE daily scan; engine/intraday_engine.py::scan_bar is its intraday sibling. Signals are created ONLY by these two functions. scan_bar takes an IntradaySnapshot and slices every frame to the last CLOSED bar itself via engine/mtf.py::last_closed_bar before any setup sees it.
- Entry confirmation is live/confirmation.py::confirm_trigger (15-minute CLOSE above the level; the 09:15 bar never triggers; bars starting >= 15:00 defer to the daily close). The backtester falls back to daily bars when no 15-minute candles exist (open beyond trigger+1 ATR = chased; open past the stop = out at the open; a bar touching both stop and target = stop).
- live/trigger_monitor.py fails closed: no ticks for 120s pauses alerts (DATA STALE); alerts raised while paused are delivered marked [delayed] on resume; after a WebSocket reconnect `resync()` checks triggers/stops against REST day high/low before alerts resume.
- Alerts (M8): alerts/router.py routes by the entry's grade (A -> desktop+Telegram+ntfy phone push+dashboard, B -> dashboard, C -> log only; config/alerts.yaml). Telegram sends are queued and drained by AlertRouter.worker so the monitor never blocks. Dashboard = FastAPI + SSE on 127.0.0.1 only; DashboardState.publish() pushes every change. "Took it"/"Skip" -> live/session.py::apply_decision moves TRIGGERED -> TAKEN/SKIPPED. httpx's ASGITransport buffers responses: test SSE against a real uvicorn server on a free port.
- Journal (M9) is SQLite at data/journal.sqlite. Real fills are entered by hand or via Telegram; the broker order-updates feed is only captured raw (messages carry no instrument).
- Paper book (paper/book.py) simulates EVERY triggered signal with the live exit rules and full costs, sized per risk.yaml against its own equity, deliberately WITHOUT portfolio crowding limits. A setup with a negative rolling-30 paper expectancy is benched (never alerts).
- Claude (M10) lives in claude/: output schemas in claude/models.py are TEXT ONLY (tests assert no int/float field exists); claude/chart_read.py::apply_reads can only add a note, lower a grade or reject an entry - never a price, level, quantity or score. Spend is logged to data/claude_usage.jsonl and capped by claude.yaml monthly_spend_limit_usd.
- mcp_server.py exposes read-only tools (get_watchlist, get_position, analyze, journal_stats, backtest) via the mcp 2.x MCPServer API.
- risk/limits.py::RiskManager rebuilds Portfolio counters from journaled live trades in exit order so restarts are deterministic; it adds the results blackout on top of Portfolio.can_enter.
- Signal lifecycle is engine/lifecycle.py (ARMED -> TRIGGERED/CHASED/EXPIRED/INVALIDATED -> TAKEN/SKIPPED -> OPEN -> CLOSED); illegal transitions raise.
- Evening scan = backtest/runner.py::prepare_market + build_snapshot + engine.scan_day, then engine/scoring.py (grade), risk/sizing.py, engine/filters.py.
- Charts: alerts/charts.py renders mplfinance PNGs headless (Agg); geometry bar indices refer to the FULL feature frame, so pass the unsliced frame up to the arming session.
- The INDstocks feed ALREADY serves split/bonus-adjusted daily history, so `CandleStore` defaults to `apply_corporate_actions=False` and `load(adjusted=True)` does NOT rescale. Applying factors on top double-adjusts and corrupts history. The corporate_actions table still drives the `suspected_unadjusted_split` heuristic/audit only - always confirm against it before acting (rights issues and genuine crashes also trip the ratio heuristic).
- The trading calendar is the benchmark index's daily candle dates (config/universe.yaml `benchmark`); universe membership is computed as-of-date from stored candles (survivorship caveat stays in every backtest report).
- 56 files are BYTE-SEALED, two ways: recorded in `docs/evidence/*.json` (a test asserts it), or listed in a LIVE contract a running job re-hashes daily (`tradedesk_lab/forward.py::_contract_hashes`, which froze `tradedesk_lab/portable.py`) where a mismatch fails the JOB, not a test - wrapping one long line in `portable.py` on 2026-10-31 made every `tradedesk-after-close` fail at the `lab_forward` stage until 2026-11-04. Kind one is: a sealed cohort records the sha256 of the exact bytes of the modules AND the tests that produced it, so reformatting one - a line break, an import re-sort - fails its digest assertion. The seal is NOT visible from the file: it can sit in another module's evidence, so grepping for `digest(Path(__file__))` misses most of them (that is how `tests_lab/test_osr_selector_race.py`, sealed as `osr-selector-race.json: tests_sha256`, was broken and reverted on 2026-10-31). Run `uv run python scripts/sealed_files.py <path>` BEFORE editing anything under `tradedesk_lab/` or `tests_lab/`; exit 1 means leave it alone, and a run with no argument reports any sealed file already modified. `tradedesk_lab/__main__.py` is sealed too, which is why every new lab study owns its own `main()` and is run as `python -m tradedesk_lab.<study>` instead of growing the shared CLI.
- `scripts/sealed_files.py` misses one more live seal: `momentum_ignition_watch_m22._contract` hashes the bytes of `src/tradedesk/momentum_ignition_watch.py`, so any edit there fails `tradedesk-crypto-pre-takeoff-watch` with "M22 activation contract mismatch" (2026-11-14, reverted). That watch writes latest.json and then appends to a ~94 MB hash chain it re-reads several times a run; killed at its 10-minute limit on 2026-11-13 between the two writes, it failed every run until latest.json matched the ledger head again. Its limit is 14 minutes now; if latest.json is ever ahead of `snapshots.jsonl`, back it up and restore it from the ledger head - never edit the module.
- `ruff check .` is therefore clean EXCEPT ten errors, all in sealed files: `tradedesk_lab/osr_selectors.py`, `osr_selection_population.py`, `osr_selector_race.py`, their three `tests_lab/test_osr_*` files and `tradedesk_lab/portable.py`. They are deliberate; any other ruff error is new. From 2026-12-12 `.github/workflows/checks.yml` runs on every PR and push to main: sealed files, the live contract, ruff (those ten excepted), `tests` and `tests_lab`. Deploys run `deploy/linux/check_live_contracts.py`, and install.sh exits 3 if a live contract broke.
- Windows Smart App Control is ON on this machine: it blocks unsigned DLLs in brand-new wheels. Pins in pyproject.toml exist for that reason; if a new package fails with "Application Control policy has blocked this file", pin an older, widely-distributed version. mypy itself is currently blocked here for the same reason - ruff + pytest are the reliable local checks.
- Prediction layer (M11) lives in prediction/: labeling.py (triple barrier: T1 -> 1, stop or gap-through-stop -> 0, vertical barrier max_hold -> 0), features.py (feature_version-tagged, all known at the arming close), train.py (purged walk-forward BY DATE with ml.yaml embargo_sessions, a genuinely locked final test set carved out before any fold, calibrated logistic/xgboost race, per-setup breakdown, compare_strategies() for the rules-vs-rules+ML economic comparison), predict.py (apply_probability can only LOWER a grade or halve qty, gated by ml.yaml enabled+not shadow; refuses to score a bundle whose feature_version doesn't match), calibration.py (drift_check pauses the layer when a bucket with >= 30 resolved signals drifts > 0.15). `tradedesk train` refuses --no-shadow; switching on is a config edit, never a CLI flag.
- Markets (M13) share one `Market` bundle (markets/market.py: name, code_prefix, CostModel, session/universe rules, benchmark, qty_step, min_notional, vix_required) so engine/backtest/scan code takes a `Market` instead of assuming NSE. `EquityCostModel` wraps risk/costs.py verbatim (NSE/BSE); `CryptoCostModel` computes CoinDCX's real charges directly (0.2% maker/taker, 1% Section 194S TDS on the sell leg only, 18% GST on the fee not the TDS, no STT/stamp/DP/SEBI). `qty_step`/`min_notional` support fractional crypto sizing (NSE stays whole-unit, qty_step=1.0). `Portfolio.sector_of` defaults to an empty dict, so a market with no sector mapping (crypto) simply never triggers the sector cap - no special-casing needed.
- CoinDCX quirks (broker/coindcx/): candles endpoint silently ignores startTime/endTime unless BOTH are passed together; `CoinDcxClient.candles_history()` takes tradedesk scrip codes, needing `register_pairs()` first or every call 422s; some 2019-2020 history has a synthetic duplicate-calendar-day phantom bar, deduped by `backtest/runner.py::_dedupe_by_calendar_day` (no-op for NSE). Crypto's INR-stablecoin pairs (USDTINR/USDCINR) are excluded from its universe (`Market.universe_rules.exclude_codes`) - their near-zero volatility otherwise pollutes breakout scans since they're also the most liquid pairs.
- A missing VIX reading fails the regime closed (RISK_OFF, size 0) only when `Market.vix_required` is True (NSE); crypto/BSE have no VIX and stay False so `vix=None` degrades quietly instead of blocking.
- Intraday infrastructure (mtf.py::align/last_closed_bar, intraday_regime.py::classify_intraday_regime, intraday_engine.py::scan_bar, intraday_signals.py, backtest/null_baseline.py::run_null_baseline) is real, tested against live NSE data, and NOT wired into any live session, CLI command or the eligibility gate. `null_baseline.py` is the reusable matched-random-timing gate any new intraday setup must clear before being trusted - built after VWAP Reclaim (setups/intraday/vwap_reclaim.py) was tested and found to NOT beat random timing (p=0.44), consistent with every rule-based setup tested in this project so far.
- `tradedesk_lab/` (M14-M18) is an isolated research sandbox: `verify-base`/`base_manifest.json` hash-checks the pre-existing repo to prove no production path was touched; its own SQLite Registry and `data/m14_m18/` output dir; CPCV/PBO/DSR statistical rigor for re-checks of the mined 2023-2026 window; `forward.py` scores new candidates prospectively against a frozen, hash-verified model from a fixed activation date - the only place in this sandbox generating genuinely new (not re-mined) evidence. `harness/gauntlet.py::run_gauntlet` reuses `backtest/null_baseline.py`, `validation.py::walk_forward`, and `markets/costs.py` rather than re-deriving them, stops at the first failing stage, and checks `spec.py::KillCriteria` (net expectancy, sample size, drawdown, losing streak) against the realised trade sequence, never a reshuffle. Anything here that clears the same eligibility bar as production becomes a `review_queue.py` item, never an automatic promotion. Served at `/lab` under the main dashboard's port via `app.mount()`; its own `fetch()` calls are prefixed at runtime (`API_BASE`) so they resolve correctly whether served standalone or mounted.
- `tradedesk-*` scheduled tasks that need repo-root imports from a console-script entry point (e.g. the dashboard importing `tradedesk_lab`) must explicitly extend `sys.path` - unlike `python -m`/pytest, a console script does not add the repo root automatically.
