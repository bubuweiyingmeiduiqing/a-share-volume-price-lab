"""Charts for the 520 report (English labels to avoid CJK font issues)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RES = ROOT / "results"
FIG = ROOT / "figures"
FIG.mkdir(exist_ok=True)

plt.rcParams.update({
    "figure.dpi": 140, "savefig.dpi": 160, "font.size": 9,
    "axes.grid": True, "grid.alpha": 0.25, "axes.spines.top": False,
    "axes.spines.right": False,
})


def eq(path):
    d = pd.read_csv(path, parse_dates=["date"], index_col="date")
    return d["equity"]


def norm(s):
    return s / s.iloc[0]


def main():
    base = eq(RES / "base_equity.csv")
    opt = eq(RES / "optim_equity.csv")
    bm = pd.read_csv(RES / "benchmarks.csv", parse_dates=["date"], index_col="date")
    csi = bm["csi300"] / bm["csi300"].iloc[0]
    ew = bm["ew_allA"] / bm["ew_allA"].iloc[0]

    # ---- fig 1: equity + drawdown ----
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True,
                             gridspec_kw={"height_ratios": [2.2, 1]})
    ax = axes[0]
    ax.plot(norm(base).index, norm(base), label="Base (article rules)", lw=1.1, color="#999999")
    ax.plot(norm(opt).index, norm(opt), label="Optimized", lw=1.5, color="#1f77b4")
    ax.plot(csi.index, csi, label="CSI 300 (price)", lw=1.0, color="#ff7f0e")
    ax.plot(ew.index, ew, label="All-A equal weight (hfq, gross)", lw=1.0, color="#2ca02c")
    ax.set_yscale("log")
    ax.set_ylabel("growth of 1 (log)")
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title("520 strategy: base vs optimized vs benchmarks (2014-2026)")
    ax = axes[1]
    for s, lab, col in [(base, "Base", "#999999"), (opt, "Optimized", "#1f77b4"),
                        (bm["csi300"], "CSI 300", "#ff7f0e"), (bm["ew_allA"], "All-A EW", "#2ca02c")]:
        dd = s / s.cummax() - 1
        ax.plot(dd.index, dd * 100, label=lab, lw=1.0, color=col)
    ax.set_ylabel("drawdown (%)")
    ax.legend(loc="lower left", fontsize=8, ncol=4)
    fig.tight_layout()
    fig.savefig(FIG / "fig1_equity_drawdown.png")
    plt.close(fig)

    # ---- fig 2: period CAGR ----
    pstats = pd.read_csv(RES / "period_stats.csv")
    bstats = pd.read_csv(RES / "benchmark_stats.csv")
    order = ["2014-15", "dev16-19", "val20-21", "locked22-25", "fwd26"]
    fig, ax = plt.subplots(figsize=(10, 4.5))
    xs = np.arange(len(order))
    w = 0.2
    for i, (name, lab, col) in enumerate([("base", "Base", "#999999"),
                                          ("optim", "Optimized", "#1f77b4"),
                                          ("CSI300", "CSI 300", "#ff7f0e"),
                                          ("EW_allA", "All-A EW", "#2ca02c")]):
        if name in ("CSI300", "EW_allA"):
            d = bstats[bstats["benchmark"] == name].set_index("period")["cagr"]
        else:
            d = pstats[pstats["config"] == name].set_index("period")["cagr"]
        vals = [d.get(k, np.nan) for k in order]
        ax.bar(xs + (i - 1.5) * w, vals, width=w, label=lab, color=col)
    ax.set_xticks(xs)
    ax.set_xticklabels(order)
    ax.axhline(0, color="black", lw=0.6)
    ax.set_ylabel("annualized return (%)")
    ax.set_title("CAGR by sub-period")
    ax.legend(fontsize=8, ncol=4)
    fig.tight_layout()
    fig.savefig(FIG / "fig2_period_cagr.png")
    plt.close(fig)

    # ---- fig 3: ablation ----
    abl = pd.read_csv(RES / "ablation_clean.csv")
    abl = abl.sort_values("cagr")
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.barh(abl["label"], abl["cagr"], color="#1f77b4")
    for i, (c, s_, m) in enumerate(zip(abl["cagr"], abl["sharpe"], abl["mdd"])):
        ax.text(c + 0.1, i, f"{c:.1f}%  Sharpe {s_:.2f}  MDD {m:.0f}%", va="center", fontsize=7)
    ax.set_xlabel("CAGR (%)")
    ax.set_title("Optimized config: leave-one-out ablation")
    ax.set_xlim(0, abl["cagr"].max() * 1.35)
    fig.tight_layout()
    fig.savefig(FIG / "fig3_ablation.png")
    plt.close(fig)

    # ---- fig 4: parameter heatmap ----
    sw = pd.read_csv(RES / "sweep_devvol.csv")
    sw["slope"] = sw["label"].str.extract(r"s(-?[0-9.]+)_v")
    sw["vol"] = sw["label"].str.extract(r"_v([0-9.]+)")
    for col in ("slope", "vol"):
        sw[col] = sw[col].astype(float)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for ax, metric, title in [(axes[0], "cagr", "CAGR (%)"), (axes[1], "sharpe", "Sharpe")]:
        piv = sw.pivot_table(index="slope", columns="vol", values=metric)
        im = ax.imshow(piv.values, aspect="auto", cmap="viridis")
        ax.set_xticks(range(len(piv.columns)))
        ax.set_xticklabels([f"{v*100:.1f}%" for v in piv.columns])
        ax.set_yticks(range(len(piv.index)))
        ax.set_yticklabels([f"{v*100:.1f}%" for v in piv.index])
        ax.set_xlabel("20-day vol cap")
        ax.set_ylabel("MA20 3-day slope floor")
        ax.set_title(title)
        for i in range(piv.shape[0]):
            for j in range(piv.shape[1]):
                ax.text(j, i, f"{piv.values[i, j]:.1f}", ha="center", va="center",
                        color="white", fontsize=7)
        fig.colorbar(im, ax=ax, fraction=0.046)
    fig.suptitle("Parameter neighborhood (3%/7% stabilization, dev+vol score, MA200, batch<=300, hold 40)")
    fig.tight_layout()
    fig.savefig(FIG / "fig4_param_heatmap.png")
    plt.close(fig)

    # ---- fig 5: trade distribution / concentration ----
    tr = pd.read_parquet(RES / "optim_trades.parquet")
    hold = pd.read_parquet(RES / "optim_holdings.parquet")
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    r = tr["net_ret"].clip(-0.2, 0.5) * 100
    axes[0].hist(r, bins=60, color="#1f77b4", alpha=0.8)
    axes[0].axvline(0, color="black", lw=0.7)
    axes[0].set_title("Trade net returns (clipped)")
    axes[0].set_xlabel("%")
    axes[1].hist(tr["held_sessions"].clip(upper=45), bins=40, color="#2ca02c", alpha=0.8)
    axes[1].set_title("Holding period (sessions)")
    axes[1].set_xlabel("sessions")
    if "pnl_approx" not in hold.columns:
        hold["pnl_approx"] = hold["shares"] * (hold["exit_px"] - hold["entry_px"])
    pnl = hold["pnl_approx"].sort_values(ascending=False)
    cum = pnl.cumsum() / pnl.sum()
    axes[2].plot(np.arange(1, len(cum) + 1), cum.values * 100, lw=1.2)
    axes[2].set_xscale("log")
    top10 = pnl.head(10).sum() / pnl.sum() * 100
    axes[2].set_title(f"Cumulative P&L of best trades (final net = 100%)")
    axes[2].set_xlabel("number of best trades")
    axes[2].set_ylabel("cumulative P&L / final net P&L (%)")
    axes[2].axhline(100, ls="--", lw=0.6, color="grey")
    axes[2].axhline(top10, ls=":", lw=0.6, color="red")
    axes[2].text(1.2, top10 + 3, f"top 10 = {top10:.1f}%", fontsize=7, color="red")
    fig.tight_layout()
    fig.savefig(FIG / "fig5_trade_distribution.png")
    plt.close(fig)


    # ---- fig 6: data audit (600663 hfq/raw ratio) ----
    try:
        raw = pd.read_csv(ROOT / "data" / "raw_600663.csv", parse_dates=["date"]).set_index("date")["close"]
        sina = pd.read_csv(ROOT / "data" / "sina" / "600663.csv", parse_dates=["date"]).set_index("date")["close"]
        all_a = pd.read_csv(ROOT.parent / "投研团队" / "data" / "allA" / "600663.csv",
                            parse_dates=["date"]).set_index("date")["close"]
        m = pd.DataFrame({"raw": raw, "sina": sina, "allA": all_a}).dropna()
        ra = m["allA"] / m["raw"]; rs = m["sina"] / m["raw"]
        fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
        axes[0].plot(ra.index, ra / ra.iloc[0], label="allA (Eastmoney hfq) / raw", lw=0.9, color="#d62728")
        axes[0].plot(rs.index, rs / rs.iloc[0], label="Sina hfq / raw", lw=1.0, color="#1f77b4")
        axes[0].set_title("600663: hfq/raw ratio (normalised to 1)")
        axes[0].legend(fontsize=7)
        d1 = m["allA"].pct_change() - m["raw"].pct_change()
        d2 = m["sina"].pct_change() - m["raw"].pct_change()
        axes[1].hist(d1.dropna() * 100, bins=80, alpha=0.6, label="allA - raw", color="#d62728")
        axes[1].hist(d2.dropna() * 100, bins=80, alpha=0.6, label="Sina - raw", color="#1f77b4")
        axes[1].set_title("daily return difference vs raw (%)")
        axes[1].legend(fontsize=7)
        fig.tight_layout()
        fig.savefig(FIG / "fig6_data_audit.png")
        plt.close(fig)
    except Exception as exc:
        print("data audit chart skipped:", exc)


if __name__ == "__main__":
    main()
