"""
三阶段参数优化：Supertrend + DEMA Tunnel
约束：年交易次数 ≥ 365（日均 ≥1 笔）
"""
import time
import json
import pandas as pd
import numpy as np
from itertools import product
from backtest import run_backtest


def score(stats: dict) -> float:
    """综合评分：收益50% + 回撤惩罚30% + 夏普20%"""
    if stats["total_trades"] < 365:
        return -9999
    if stats["liquidations"] > 3:
        return -9999
    wr = stats["win_rate"]
    if wr < 10 or wr > 80:
        return -9999

    ret_score = stats["total_return"] * 0.5
    dd_penalty = abs(stats["max_drawdown"]) * 0.3
    sharpe_score = stats["sharpe"] * 10 * 0.2
    return ret_score - dd_penalty + sharpe_score


def make_config(st_atr_p, st_atr_m, dema_s, dema_l, vol_mult, candle_strength, min_sl, adx_threshold=25):
    return {
        "indicators": {
            "supertrend": {"atr_period": st_atr_p, "atr_multiplier": st_atr_m},
            "dema_short": {"length": dema_s},
            "dema_long": {"length": dema_l},
        },
        "risk": {
            "min_stop_distance_pct": min_sl,
            "vol_multiplier": vol_mult,
            "candle_strength": candle_strength,
            "adx_threshold": adx_threshold,
        },
    }


def run_and_score(config, df, label=""):
    t0 = time.time()
    result = run_backtest(df.copy(), config, silent=True)
    s = result["stats"]
    sc = score(s)
    elapsed = time.time() - t0
    status = "OK" if sc > 0 else "XX"
    print(f"  [{status}] {label:<50} | Ret={s['total_return']:+6.1f}% | "
          f"DD={s['max_drawdown']:5.1f}% | Trades={s['total_trades']:<4} | "
          f"WR={s['win_rate']:4.1f}% | Sharpe={s['sharpe']:5.2f} | "
          f"Score={sc:7.1f} | {elapsed:.0f}s")
    return {"config": config, "stats": s, "score": sc, "label": label}


def main():
    print("=" * 100)
    print("  策略参数优化 — Supertrend + DEMA Tunnel")
    print("  约束：年交易 >=365 笔 | 5%保证金 x100x | ETH-USDT-SWAP 15m")
    print("=" * 100)

    df = pd.read_csv("data/eth_15m_1year.csv", index_col=0, parse_dates=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    print(f"\n数据: {len(df)} 根K线 | {df.index[0]} -> {df.index[-1]}\n")

    all_results = []

    # ===== Stage 1: Supertrend 参数扫描 (35 组合) =====
    print("-" * 100)
    print("  Stage 1/3: Supertrend 参数扫描 (ATR周期 x 乘数)")
    print("-" * 100)

    st_atr_periods = [7, 8, 10, 14, 20]
    st_atr_multipliers = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0]

    stage1_results = []
    for p, m in product(st_atr_periods, st_atr_multipliers):
        cfg = make_config(p, m, 144, 169, 0.5, 0.0, 0.0032)
        label = f"ST({p},{m}) DEMA(144/169)"
        r = run_and_score(cfg, df, label)
        stage1_results.append(r)

    stage1_results.sort(key=lambda x: x["score"], reverse=True)
    all_results.extend(stage1_results)

    print(f"\n  Stage 1 TOP 5:")
    for i, r in enumerate(stage1_results[:5]):
        c = r["config"]
        print(f"    #{i+1}  ST({c['indicators']['supertrend']['atr_period']},"
              f"{c['indicators']['supertrend']['atr_multiplier']})  "
              f"Score={r['score']:.1f}  Ret={r['stats']['total_return']:+.1f}%  "
              f"DD={r['stats']['max_drawdown']:.1f}%  Trades={r['stats']['total_trades']}")

    # ===== Stage 2: DEMA 隧道参数 (基于 TOP5 ST) =====
    print("\n" + "-" * 100)
    print("  Stage 2/3: DEMA 隧道参数扫描 (基于Top5 ST)")
    print("-" * 100)

    dema_short_vals = [100, 120, 144, 169, 200]
    dema_long_vals = [169, 200, 240, 288]

    stage2_results = []
    for r in stage1_results[:5]:
        c = r["config"]
        st_p = c["indicators"]["supertrend"]["atr_period"]
        st_m = c["indicators"]["supertrend"]["atr_multiplier"]
        for ds, dl in product(dema_short_vals, dema_long_vals):
            if dl <= ds:
                continue
            cfg = make_config(st_p, st_m, ds, dl, 0.5, 0.0, 0.0032)
            label = f"ST({st_p},{st_m}) DEMA({ds}/{dl})"
            r2 = run_and_score(cfg, df, label)
            stage2_results.append(r2)

    stage2_results.sort(key=lambda x: x["score"], reverse=True)
    all_results.extend(stage2_results)

    print(f"\n  Stage 2 TOP 5:")
    for i, r in enumerate(stage2_results[:5]):
        c = r["config"]
        print(f"    #{i+1}  ST({c['indicators']['supertrend']['atr_period']},"
              f"{c['indicators']['supertrend']['atr_multiplier']})  "
              f"DEMA({c['indicators']['dema_short']['length']}/"
              f"{c['indicators']['dema_long']['length']})  "
              f"Score={r['score']:.1f}  Ret={r['stats']['total_return']:+.1f}%  "
              f"DD={r['stats']['max_drawdown']:.1f}%  Trades={r['stats']['total_trades']}")

    # ===== Stage 3: 过滤器微调 (基于 TOP5) =====
    print("\n" + "-" * 100)
    print("  Stage 3/3: 过滤器微调 (成交量 + K线强度)")
    print("-" * 100)

    vol_mult_vals = [0, 0.25, 0.5, 0.75]
    strength_vals = [0.0, 0.3, 0.6]
    min_sl_vals = [0.002, 0.0032, 0.005]
    adx_vals = [0, 20, 25, 30]

    stage3_results = []
    for r in stage2_results[:5]:
        c = r["config"]
        st_p = c["indicators"]["supertrend"]["atr_period"]
        st_m = c["indicators"]["supertrend"]["atr_multiplier"]
        ds = c["indicators"]["dema_short"]["length"]
        dl = c["indicators"]["dema_long"]["length"]
        for vm, cs, ms, adx in product(vol_mult_vals, strength_vals, min_sl_vals, adx_vals):
            cfg = make_config(st_p, st_m, ds, dl, vm, cs, ms, adx)
            label = f"ST({st_p},{st_m}) DEMA({ds}/{dl}) vol={vm} str={cs} sl={ms} adx={adx}"
            r3 = run_and_score(cfg, df, label)
            stage3_results.append(r3)

    stage3_results.sort(key=lambda x: x["score"], reverse=True)
    all_results.extend(stage3_results)

    # ===== 最终汇总 =====
    all_results.sort(key=lambda x: x["score"], reverse=True)

    print("\n" + "=" * 100)
    print("  最终 TOP 10 参数组合")
    print("=" * 100)
    header = (f"  {'Rank':<5} {'Score':<8} {'Return%':<9} {'MaxDD%':<8} "
              f"{'Sharpe':<7} {'WR%':<6} {'Trades':<7} {'Liq':<4} "
              f"{'ST(P,M)':<12} {'DEMA(s/l)':<14} "
              f"{'Vol':<5} {'Str':<5} {'MinSL':<7} {'ADX':<5}")
    print(header)
    print("  " + "-" * 95)

    for rank, r in enumerate(all_results[:10], 1):
        c = r["config"]
        s = r["stats"]
        st_p = c["indicators"]["supertrend"]["atr_period"]
        st_m = c["indicators"]["supertrend"]["atr_multiplier"]
        ds = c["indicators"]["dema_short"]["length"]
        dl = c["indicators"]["dema_long"]["length"]
        vm = c["risk"]["vol_multiplier"]
        cs = c["risk"]["candle_strength"]
        ms = c["risk"]["min_stop_distance_pct"]
        adx = c["risk"].get("adx_threshold", 0)
        print(f"  {rank:<5} {r['score']:<8.1f} {s['total_return']:<+9.1f} "
              f"{s['max_drawdown']:<8.1f} {s['sharpe']:<7.2f} {s['win_rate']:<6.1f} "
              f"{s['total_trades']:<7} {s['liquidations']:<4} "
              f"({st_p},{st_m:<4.1f})  ({ds}/{dl:<4})       "
              f"{vm:<5.2f} {cs:<5.2f} {ms:<7.4f} {adx:<5}")

    # 最优组合月度明细
    best = all_results[0]
    print("\n" + "=" * 100)
    print("  最优组合 - 月度收益明细")
    print("=" * 100)
    monthly = best["stats"].get("monthly", {})
    if hasattr(monthly, "items"):
        for m, v in monthly.items():
            print(f"    {m}: ${v:+,.2f}")

    print(f"\n  最优参数：")
    c = best["config"]
    print(f"    Supertrend: ATR={c['indicators']['supertrend']['atr_period']}, "
          f"Multiplier={c['indicators']['supertrend']['atr_multiplier']}")
    print(f"    DEMA Tunnel: Short={c['indicators']['dema_short']['length']}, "
          f"Long={c['indicators']['dema_long']['length']}")
    print(f"    Filters: Vol x{c['risk']['vol_multiplier']}, "
          f"Strength={c['risk']['candle_strength']}, MinSL={c['risk']['min_stop_distance_pct']}")

    # 保存 JSON
    output = []
    for i, r in enumerate(all_results[:20]):
        c = r["config"]
        output.append({
            "rank": i + 1,
            "score": r["score"],
            "st_atr_period": c["indicators"]["supertrend"]["atr_period"],
            "st_atr_multiplier": c["indicators"]["supertrend"]["atr_multiplier"],
            "dema_short": c["indicators"]["dema_short"]["length"],
            "dema_long": c["indicators"]["dema_long"]["length"],
            "vol_multiplier": c["risk"]["vol_multiplier"],
            "candle_strength": c["risk"]["candle_strength"],
            "min_sl_pct": c["risk"]["min_stop_distance_pct"],
            "adx_threshold": c["risk"].get("adx_threshold", 0),
            "return": r["stats"]["total_return"],
            "max_dd": r["stats"]["max_drawdown"],
            "sharpe": r["stats"]["sharpe"],
            "win_rate": r["stats"]["win_rate"],
            "trades": r["stats"]["total_trades"],
        })
    with open("optimize_result.json", "w") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\n结果已保存到 optimize_result.json")
    print("=" * 100)


if __name__ == "__main__":
    main()
