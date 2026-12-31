"""Analyze completed case_summary.csv; produce group statistics and figures.
Usage: python scripts/analyze.py --input results/<run-directory>
No invented results: refuses to run if case_summary.csv is empty.
"""
import argparse
import math
from pathlib import Path

METRICS = [
    "gas_insert_mean", "stored_total_bytes", "ciphertext_expansion_pct",
    "encryption_total_ms", "decryption_total_ms", "insert_rpc_receipt_total_ms",
    "fetch_rpc_total_ms", "total_insert_e2e_ms", "total_retrieve_display_ms",
    "total_anon_retrieve_display_ms", "total_dp_retrieve_display_ms",
    "anon_total_ms", "dp_total_ms", "python_cpu_ms",
    "python_rss_mb_end", "insert_records_per_sec", "fetch_records_per_sec",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    args = parser.parse_args()
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.stats import t

    raw_file = args.input / "case_summary.csv"
    if not raw_file.is_file():
        parser.error("Missing case_summary.csv")
    data = pd.read_csv(raw_file)
    if data.empty:
        parser.error("No measured case results present")
    out = args.input / "analysis"
    charts = out / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    for col in METRICS:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data["epsilon"] = pd.to_numeric(data["epsilon"], errors="coerce")
    rows = []
    for (category, scenario, n, epsilon), group in data.groupby(
        ["category", "scenario", "records", "epsilon"], dropna=False):
        for metric in METRICS:
            s = group[metric].dropna()
            if s.empty:
                continue
            count = int(s.size)
            avg = float(s.mean())
            sd = float(s.std(ddof=1)) if count > 1 else float("nan")
            half = float(t.ppf(0.975, count - 1) * sd / math.sqrt(count)) if count > 1 else float("nan")
            rows.append({"category": category, "scenario": scenario, "records": int(n),
                         "epsilon": epsilon if pd.notna(epsilon) else "", "metric": metric,
                         "trials": count, "mean": avg, "stddev": sd,
                         "ci95_low": avg-half if count > 1 else float("nan"),
                         "ci95_high": avg+half if count > 1 else float("nan")})
    pd.DataFrame(rows).to_csv(out / "metric_summary.csv", index=False)

    dp = data[data["scenario"] == "S3_ENCRYPTED_PRIVACY"].copy()
    if not dp.empty:
        for col in ["privacy_abs_error", "privacy_sq_error", "privacy_noise", "privacy_true_count",
                    "privacy_theoretical_variance", "privacy_relative_error_pct"]:
            dp[col] = pd.to_numeric(dp[col], errors="coerce")
        dpg = dp.groupby(["category", "records", "epsilon"], dropna=False).agg(
            trials=("privacy_abs_error", "count"),
            mae=("privacy_abs_error", "mean"),
            mse=("privacy_sq_error", "mean"),
            empirical_noise_variance=("privacy_noise", "var"),
            theoretical_noise_variance=("privacy_theoretical_variance", "mean"),
            mean_relative_error_pct=("privacy_relative_error_pct", "mean"),
            true_count=("privacy_true_count", "mean"),
        ).reset_index()
        dpg["rmse"] = dpg["mse"].pow(0.5)
        dpg.to_csv(out / "privacy_utility_summary.csv", index=False)

        for category, portion in dpg.groupby("category"):
            size = max(portion["records"])
            selected = portion[portion["records"] == size].sort_values("epsilon")
            fig, ax = plt.subplots(figsize=(8, 5))
            ax.plot(selected["epsilon"], selected["mae"], marker="o", label="Measured MAE")
            ax.plot(selected["epsilon"], selected["theoretical_noise_variance"].pow(0.5), linestyle="--", label="Theoretical noise SD")
            ax.set(title=f"{category} – DP error at n={size}", xlabel="Privacy budget ε", ylabel="Count units")
            ax.legend()
            fig.tight_layout()
            fig.savefig(charts / f"{category}_privacy_utility.png", dpi=150)
            plt.close(fig)
            # Separate anonymization retrieval and DP-query retrieval by epsilon.
            dp_times = dp[(dp["category"] == category) & (dp["records"] == size)]
            grouped = dp_times.groupby("epsilon").agg(
                dp_total_ms=("total_dp_retrieve_display_ms", "mean"),
                anonymized_total_ms=("total_anon_retrieve_display_ms", "mean")).sort_index()
            if not grouped.empty:
                fig, ax = plt.subplots(figsize=(8, 5))
                ax.plot(grouped.index, grouped["dp_total_ms"], marker="o", label="DP query retrieval path")
                ax.plot(grouped.index, grouped["anonymized_total_ms"], marker="o", label="De-identified record retrieval path")
                ax.set(title=f"{category} – Research access processing at n={size}",
                       xlabel="Privacy budget ε", ylabel="Client retrieval/process/format duration (ms)")
                ax.legend()
                fig.tight_layout()
                fig.savefig(charts / f"{category}_research_retrieval_times.png", dpi=150)
                plt.close(fig)

    selected_metrics = [
        ("total_insert_e2e_ms", "Total insert time (ms)"),
        ("total_retrieve_display_ms", "Fetch + decode + JSON display (ms)"),
        ("gas_insert_mean", "Gas used per inserted record"),
        ("stored_total_bytes", "Total submitted payload bytes")
    ]
    for category, sub in data.groupby("category"):
        for field, label in selected_metrics:
            fig, ax = plt.subplots(figsize=(8, 5))
            for scenario in ("S1_PLAINTEXT", "S2_ENCRYPTED"):
                sub_s = sub[sub["scenario"] == scenario]
                grouped = sub_s.groupby("records")[field].agg(["mean", "std"]).sort_index()
                if not grouped.empty:
                    ax.errorbar(grouped.index, grouped["mean"], yerr=grouped["std"].fillna(0),
                                marker="o", capsize=3, label=scenario)
            ax.set(title=f"{category} – {label}", xlabel="Dataset size (records)", ylabel=label)
            ax.legend()
            fig.tight_layout()
            fig.savefig(charts / f"{category}_{field}.png", dpi=150)
            plt.close(fig)
    print("Created:", out / "metric_summary.csv", "and", out / "privacy_utility_summary.csv")
    print("Figures:", charts)
    print("NOTE: S3 shares on-chain S2 operations; do not treat its duplicate gas values as additional trials.")
    print("NOTE: 5 trial DP variance estimates are noisy. Report this limitation.")


if __name__ == "__main__":
    main()
