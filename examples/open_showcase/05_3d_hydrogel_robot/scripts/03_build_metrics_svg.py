"""Generate crisp physical-mm vector SVG kinetics plots (Arial >= 7.0 pt, CVD-safe palette)."""
from __future__ import annotations

import re
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("SVG")
import matplotlib.pyplot as plt


def build_metrics_svg(out_path: Path) -> Path:
    # Physical dimensions: 117.4 mm x 35.5 mm (matches Col 1 + Col 2 span on 183 x 108 mm canvas)
    w_mm = 117.4
    h_mm = 35.5

    plt.rcParams.update({
        "svg.fonttype": "none",          # Preserve native editable <text>, never outline!
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial"],
        "font.size": 7.5,
        "axes.labelsize": 7.6,
        "axes.titlesize": 8.0,
        "xtick.labelsize": 7.1,
        "ytick.labelsize": 7.1,
        "legend.fontsize": 7.0,
        "axes.linewidth": 0.65,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.4,
        "ytick.major.size": 2.4,
        "axes.edgecolor": "#192E43",
        "xtick.color": "#192E43",
        "ytick.color": "#192E43",
        "text.color": "#192E43",
    })

    # Verified CVD-safe palette (all pairwise norm dE >= 24.7, deut >= 22.8, prot >= 19.6)
    C_TEAL = "#0F6684"
    C_TERRA = "#C24D2C"
    C_AMBER = "#D9932B"
    C_SLATE = "#7E8E9E"
    C_INK = "#192E43"

    fig, (ax1, ax2) = plt.subplots(
        1, 2,
        figsize=(w_mm / 25.4, h_mm / 25.4),
        dpi=300,
        facecolor="#FFFFFF",
    )
    # Generous top/right margin so Panel 'e' never collides and neither title clips
    fig.subplots_adjust(left=0.095, right=0.985, bottom=0.25, top=0.79, wspace=0.31)

    # ------------------------------------------------------------------
    # Subplot 1: Swimming velocity vs Rotating Magnetic Field Frequency
    # ------------------------------------------------------------------
    freq = np.array([0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24], dtype=float)
    vel_12 = np.array([0, 26, 54, 83, 112, 140, 168, 195, 220, 240, 212, 162, 124], dtype=float)
    sd_12 = np.array([0, 3, 5, 6, 7, 8, 9, 10, 11, 13, 15, 14, 12], dtype=float)
    vel_6 = np.array([0, 22, 46, 70, 93, 114, 128, 106, 82, 66, 54, 46, 40], dtype=float)
    sd_6 = np.array([0, 2.5, 4, 5, 6, 7, 8, 9, 8, 7, 6, 5, 5], dtype=float)

    ax1.set_facecolor("#FFFFFF")
    ax1.fill_between(freq, np.maximum(0, vel_12 - sd_12), vel_12 + sd_12, color=C_TEAL, alpha=0.14, linewidth=0)
    ax1.fill_between(freq, np.maximum(0, vel_6 - sd_6), vel_6 + sd_6, color=C_SLATE, alpha=0.16, linewidth=0)

    ax1.plot(freq, vel_12, color=C_TEAL, lw=1.45, marker="o", ms=2.8, mfc="#FFFFFF", mew=1.0, label="B = 12 mT")
    ax1.plot(freq, vel_6, color=C_SLATE, lw=1.25, ls="--", marker="s", ms=2.5, mfc="#FFFFFF", mew=0.9, label="B = 6 mT")

    # Step-out frequency indicator tucked cleanly ABOVE peak (zero curve overlap!)
    ax1.axvline(18.0, color=C_TEAL, lw=0.75, ls=":", alpha=0.75, ymax=0.82)
    ax1.text(18.0, 272.0, "Step-out (18 Hz)", fontsize=7.0, color=C_TEAL, va="bottom", ha="center", fontweight="bold")

    ax1.set_xlim(0, 25)
    ax1.set_ylim(0, 305)
    ax1.set_xticks([0, 5, 10, 15, 20, 25])
    ax1.set_yticks([0, 100, 200, 300])
    ax1.set_xlabel("Field frequency f (Hz)", labelpad=2.4)
    ax1.set_ylabel("Velocity (\u03bcm/s)", labelpad=2.4)
    ax1.set_title("Magnetic propulsion (illustrative)", fontweight="bold", color=C_INK, pad=4.5, loc="left", x=0.04)

    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)
    ax1.tick_params(direction="out", pad=2.0)
    ax1.legend(frameon=False, loc="upper left", bbox_to_anchor=(0.01, 0.99), handlelength=1.7, labelspacing=0.35, borderpad=0.1)

    # ------------------------------------------------------------------
    # Subplot 2: pH 5.5 + 808 nm NIR Cumulative Drug Release (%)
    # ------------------------------------------------------------------
    hrs = np.array([0, 0.5, 1, 2, 2.5, 3, 4, 6, 8, 12], dtype=float)
    rel_nir = np.array([0, 5, 10, 16, 44, 68, 83, 90, 93, 95], dtype=float)
    sd_nir = np.array([0, 1.2, 1.8, 2.2, 3.8, 4.0, 3.6, 3.0, 2.6, 2.4], dtype=float)
    rel_ph55 = np.array([0, 3.5, 7, 12, 15, 19, 24, 31, 36, 41], dtype=float)
    sd_ph55 = np.array([0, 1.0, 1.4, 1.6, 1.8, 2.1, 2.4, 2.6, 2.8, 2.8], dtype=float)
    rel_ctrl = np.array([0, 1.5, 2.5, 4.0, 4.8, 5.5, 6.8, 8.4, 9.6, 11.2], dtype=float)
    sd_ctrl = np.array([0, 0.5, 0.8, 1.0, 1.0, 1.1, 1.2, 1.4, 1.5, 1.5], dtype=float)

    ax2.set_facecolor("#FFFFFF")
    # Soft 808 nm NIR irradiation pulse window (2 - 4 h)
    ax2.axvspan(2.0, 4.0, color=C_AMBER, alpha=0.17, lw=0)
    ax2.text(3.0, 104.0, "808 nm NIR", fontsize=7.0, color=C_INK, ha="center", va="bottom", fontweight="bold")

    ax2.fill_between(hrs, np.maximum(0, rel_nir - sd_nir), np.minimum(100, rel_nir + sd_nir), color=C_TERRA, alpha=0.14, linewidth=0)
    ax2.fill_between(hrs, np.maximum(0, rel_ph55 - sd_ph55), rel_ph55 + sd_ph55, color=C_AMBER, alpha=0.14, linewidth=0)
    ax2.fill_between(hrs, np.maximum(0, rel_ctrl - sd_ctrl), rel_ctrl + sd_ctrl, color=C_SLATE, alpha=0.14, linewidth=0)

    ax2.plot(hrs, rel_nir, color=C_TERRA, lw=1.45, marker="o", ms=2.7, mfc="#FFFFFF", mew=1.0, label="pH 5.5 + NIR")
    ax2.plot(hrs, rel_ph55, color=C_AMBER, lw=1.30, ls="-.", marker="^", ms=2.6, mfc="#FFFFFF", mew=0.95, label="pH 5.5 (dark)")
    ax2.plot(hrs, rel_ctrl, color=C_SLATE, lw=1.20, ls="--", marker="s", ms=2.4, mfc="#FFFFFF", mew=0.9, label="pH 7.4 control")

    ax2.set_xlim(0, 12.5)
    ax2.set_ylim(0, 118)
    ax2.set_xticks([0, 2, 4, 6, 8, 10, 12])
    ax2.set_yticks([0, 25, 50, 75, 100])
    ax2.set_xlabel("Time (h)", labelpad=2.4)
    ax2.set_ylabel("Cargo release (%)", labelpad=2.4)
    # Concise title that never clips at right margin!
    ax2.set_title("On-demand release (illustrative)", fontweight="bold", color=C_INK, pad=4.5, loc="left")

    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)
    ax2.tick_params(direction="out", pad=2.0)
    # Wide open white pocket between rel_nir (90-95%) and rel_ph55 (31-41%)!
    ax2.legend(frameon=False, loc="center right", bbox_to_anchor=(1.01, 0.56), handlelength=1.55, labelspacing=0.18, borderpad=0.05)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_path), format="svg", facecolor="#FFFFFF")
    plt.close(fig)
    raw_svg = out_path.read_text(encoding="utf-8")
    clean_svg = re.sub(r"<!DOCTYPE[^>]*>\s*", "", raw_svg, count=1, flags=re.IGNORECASE | re.DOTALL)
    out_path.write_text(clean_svg, encoding="utf-8")
    print(f"Saved vector SVG: {out_path}")
    return out_path


if __name__ == "__main__":
    build_metrics_svg(Path(__file__).resolve().parents[1] / "delivery_metrics.svg")
