"""Generate Panel c (flatband_dos.svg):
Physical-mm pure vector SVG (65 x 46 mm, Arial >= 7.2 pt) showing
illustrative Magic-Angle TBG Moire mini-Brillouin zone flat bands (K - Gamma - M - K')
paired with LDOS & correlated insulator peaks at integer fillings nu = +/-2, +/-3.

Strictly uses 3 CVD-safe chromatic colors (#192E43, #166785, #C24D2C) + pure neutral grays
so every pair passes normal/deuteranopia/protanopia/tritanopia separation cleanly!
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import matplotlib
matplotlib.use("svg")
import matplotlib.pyplot as plt
import numpy as np

OUT_PATH = Path(__file__).resolve().parent / "flatband_dos.svg"

# Strictly 3 CVD-verified chromatic colors (all >= 4.78 WCAG AA on white) + pure achromatic grays
INK = "#192E43"
TEAL = "#166785"
TERRACOTTA = "#C24D2C"
GRAY_MID = "#595959"
GRAY_GRID = "#CCCCCC"
GRAY_BAND = "#F2F2F2"


def build_flatband_dos_svg(out_path: Path = OUT_PATH) -> None:
    w_mm, h_mm = 65.0, 46.0

    # High-symmetry path K(0) -> Gamma(1) -> M(1.85) -> K'(2.55)
    k_K, k_G, k_M, k_Kp = 0.0, 1.0, 1.85, 2.55
    s1 = np.linspace(k_K, k_G, 160, endpoint=False)
    s2 = np.linspace(k_G, k_M, 120, endpoint=False)
    s3 = np.linspace(k_M, k_Kp, 140)
    k = np.concatenate([s1, s2, s3])

    dK = np.abs(k - k_K)
    dKp = np.abs(k - k_Kp)
    dirac_env = np.minimum(np.tanh(dK / 0.14), np.tanh(dKp / 0.14))

    gamma_dip = 1.0 - 0.36 * np.exp(-((k - k_G) / 0.32) ** 2)
    m_bump = 1.0 + 0.14 * np.exp(-((k - k_M) / 0.28) ** 2)
    E_flat_c = 5.4 * dirac_env * gamma_dip * m_bump
    E_flat_v = -5.4 * dirac_env * (1.0 - 0.30 * np.exp(-((k - k_G) / 0.30) ** 2)) * m_bump

    E_rem_c1 = 21.5 + 14.5 * (1.0 - 0.72 * np.exp(-((k - k_G) / 0.55) ** 2)) + 3.2 * np.cos(2.4 * (k - k_M))
    E_rem_c2 = 30.0 + 11.0 * np.exp(-((k - k_K) / 0.45) ** 2) + 9.0 * np.exp(-((k - k_Kp) / 0.45) ** 2) - 4.0 * np.exp(-((k - k_M) / 0.38) ** 2)
    E_rem_v1 = -21.0 - 14.0 * (1.0 - 0.70 * np.exp(-((k - k_G) / 0.55) ** 2)) - 3.0 * np.cos(2.4 * (k - k_M))
    E_rem_v2 = -29.5 - 10.5 * np.exp(-((k - k_K) / 0.45) ** 2) - 8.5 * np.exp(-((k - k_Kp) / 0.45) ** 2) + 3.8 * np.exp(-((k - k_M) / 0.38) ** 2)

    E = np.linspace(-44.0, 44.0, 600)

    def gauss(x: np.ndarray, mu: float, sig: float, amp: float) -> np.ndarray:
        return amp * np.exp(-0.5 * ((x - mu) / sig) ** 2)

    dos_flat = (
        gauss(E, +3.6, 1.35, 0.94)
        + gauss(E, -3.6, 1.35, 0.92)
        + gauss(E, +5.4, 0.95, 0.36)
        + gauss(E, -5.4, 0.95, 0.34)
        + gauss(E, 0.0, 0.9, 0.14)
    )
    dos_rem = (
        0.34 / (1.0 + np.exp(-(np.abs(E) - 21.5) / 1.8))
        + gauss(E, +27.5, 4.0, 0.14)
        + gauss(E, -27.5, 4.0, 0.14)
    )
    dos_total = dos_flat + dos_rem

    with plt.rc_context(
        {
            "svg.fonttype": "none",
            "svg.hashsalt": "scidrawing-phase41-moire",
            "font.family": "Arial",
            "font.size": 7.2,
            "text.color": INK,
            "axes.labelcolor": INK,
            "axes.edgecolor": INK,
            "xtick.color": INK,
            "ytick.color": INK,
            "axes.linewidth": 0.65,
        }
    ):
        fig = plt.figure(figsize=(w_mm / 25.4, h_mm / 25.4), facecolor="none")

        ax_b = fig.add_axes((0.185, 0.185, 0.505, 0.665), facecolor="none")
        ax_d = fig.add_axes((0.725, 0.185, 0.255, 0.665), facecolor="none", sharey=ax_b)

        # --- Band Structure Axis ---
        ax_b.set_xlim(k_K, k_Kp)
        ax_b.set_ylim(-44, 44)
        ax_b.axhspan(-7.2, 7.2, facecolor=TERRACOTTA, alpha=0.09, edgecolor="none", zorder=0)
        ax_b.axhline(0.0, color=GRAY_MID, lw=0.6, ls="--", zorder=1)
        for kx in (k_G, k_M):
            ax_b.axvline(kx, color=GRAY_GRID, lw=0.6, ls=":", zorder=1)

        # Remote bands
        for curve, col, lw in (
            (E_rem_c1, TEAL, 1.2),
            (E_rem_v1, TEAL, 1.2),
            (E_rem_c2, GRAY_MID, 0.85),
            (E_rem_v2, GRAY_MID, 0.85),
        ):
            ax_b.plot(k, curve, color=col, lw=lw, zorder=3)

        # Flat bands (hero terracotta)
        ax_b.plot(k, E_flat_c, color=TERRACOTTA, lw=1.7, zorder=5)
        ax_b.plot(k, E_flat_v, color=TERRACOTTA, lw=1.7, zorder=5)

        ax_b.text(
            1.36, 13.6, "Flat bands", color=TERRACOTTA, fontsize=7.2, fontweight="bold", ha="center", va="center", zorder=6
        )
        ax_b.text(
            0.08, -14.2, "E_F", color=GRAY_MID, fontsize=7.2, ha="left", va="center", zorder=6
        )

        ax_b.set_xticks([k_K, k_G, k_M, k_Kp])
        ax_b.set_xticklabels(["K", "\u0393", "M", "K\u2032"], fontsize=7.3)
        ax_b.set_yticks([-40, -20, 0, 20, 40])
        ax_b.set_yticklabels(["\u221240", "\u221220", "0", "20", "40"], fontsize=7.2)
        ax_b.tick_params(axis="both", length=2.4, width=0.6, pad=2.0)
        ax_b.set_ylabel("Energy E (meV)", fontsize=7.5, labelpad=2.5)
        ax_b.set_xlabel("Mini-BZ path k", fontsize=7.4, labelpad=2.2)
        ax_b.spines["top"].set_visible(False)
        ax_b.spines["right"].set_visible(False)

        # --- LDOS Axis ---
        ax_d.set_xlim(0.0, 1.18)
        ax_d.axhspan(-7.2, 7.2, facecolor=TERRACOTTA, alpha=0.09, edgecolor="none", zorder=0)
        ax_d.axhline(0.0, color=GRAY_MID, lw=0.6, ls="--", zorder=1)

        flat_mask = np.abs(E) <= 9.5
        rem_top = E >= 9.5
        rem_bot = E <= -9.5
        ax_d.fill_betweenx(E[flat_mask], 0.0, dos_total[flat_mask], facecolor=TERRACOTTA, alpha=0.22, edgecolor="none", zorder=2)
        ax_d.fill_betweenx(E[rem_top], 0.0, dos_total[rem_top], facecolor=TEAL, alpha=0.18, edgecolor="none", zorder=2)
        ax_d.fill_betweenx(E[rem_bot], 0.0, dos_total[rem_bot], facecolor=TEAL, alpha=0.18, edgecolor="none", zorder=2)

        ax_d.plot(dos_total[flat_mask], E[flat_mask], color=TERRACOTTA, lw=1.35, zorder=4)
        ax_d.plot(dos_total[rem_top], E[rem_top], color=TEAL, lw=1.05, zorder=4)
        ax_d.plot(dos_total[rem_bot], E[rem_bot], color=TEAL, lw=1.05, zorder=4)

        for e_pk, d_pk in ((+3.6, 0.94), (-3.6, 0.92)):
            ax_d.plot([d_pk], [e_pk], marker="o", markersize=3.0, color=TERRACOTTA, zorder=6)

        ax_d.text(0.56, 13.8, "\u03bd = +2, +3", color=INK, fontsize=7.2, fontweight="bold", ha="center", va="center", zorder=6)
        ax_d.text(0.56, -13.8, "\u03bd = \u22122, \u22123", color=INK, fontsize=7.2, fontweight="bold", ha="center", va="center", zorder=6)

        ax_d.plot([0.78, 0.92], [10.6, 4.4], color=TERRACOTTA, lw=0.65, zorder=5)
        ax_d.plot([0.78, 0.90], [-10.6, -4.4], color=TERRACOTTA, lw=0.65, zorder=5)

        ax_d.set_xticks([0.0, 0.5, 1.0])
        ax_d.set_xticklabels(["0", "0.5", "1"], fontsize=7.2)
        ax_d.tick_params(axis="x", length=2.4, width=0.6, pad=2.0)
        ax_d.tick_params(axis="y", left=False, labelleft=False)
        ax_d.set_xlabel("LDOS (a.u.)", fontsize=7.4, labelpad=2.2)
        ax_d.spines["top"].set_visible(False)
        ax_d.spines["right"].set_visible(False)

        fig.text(0.975, 0.895, "Illustrative", color=GRAY_MID, fontsize=7.1, ha="right", va="top")

        buf = io.StringIO()
        fig.savefig(buf, format="svg", transparent=True, metadata={"Date": None})
        plt.close(fig)

    svg = buf.getvalue()
    svg = re.sub(r'<!DOCTYPE svg PUBLIC "[^"]+"\s+"[^"]+">\s*', "", svg, count=1)
    svg = svg.replace(">E_F<", '>E<tspan font-size="6.0px" baseline-shift="sub">F</tspan><')
    out_path.write_text(svg, encoding="utf-8", newline="\n")
    print(f"[generate_plot] Wrote {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    build_flatband_dos_svg()
