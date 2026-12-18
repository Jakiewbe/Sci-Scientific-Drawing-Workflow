"""Generate the schematic external display asset with matplotlib 3.11.2."""
from __future__ import annotations

import argparse
import io
import re
from pathlib import Path

import matplotlib

matplotlib.use("svg")
import matplotlib.pyplot as plt


def write_svg(path: Path) -> None:
    # Positions illustrate relative levels in the device and have no units.
    colors = ("#2F6180", "#95502F")
    with matplotlib.rc_context({
        "svg.fonttype": "none", "svg.hashsalt": "scifig-band-v2",
        "font.family": "Arial", "font.size": 7.5, "text.color": "#252525",
        "axes.labelcolor": "#252525", "axes.edgecolor": "#505050",
    }):
        fig = plt.figure(figsize=(66 / 25.4, 42 / 25.4), facecolor="none")
        ax = fig.add_axes((.135, .165, .84, .68), facecolor="none")
        ax.set(xlim=(0, 3), ylim=(0, 1), yticks=[], xticks=[])
        fig.text(.135, .94, "Illustrative band alignment", fontsize=8.2, weight="bold", va="top")
        for side in ("top", "bottom", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["left"].set_linewidth(.6)
        ax.plot([-.036, 0, .036], [.96, 1., .96], color="#505050", lw=.6, clip_on=False)
        ax.set_ylabel("Energy", labelpad=6)
        ax.axvspan(1, 2, facecolor="#F1F1F1", edgecolor="none")
        for i, name in enumerate(("SnO{2}", "γ-CsPbI{3}", "Spiro-OMeTAD")):
            ax.text(i + .5, -.105, name, ha="center", va="top", fontsize=7.4)
        for levels, color, label, ls in zip(
            ((.69, .63, .87), (.14, .32, .43)), colors, ("CB / LUMO", "VB / HOMO"), ("-", "--"), strict=True,
        ):
            for index, y in enumerate(levels):
                ax.plot([index + .055, index + .945], [y, y], color=color, lw=1.35,
                        linestyle=ls, solid_capstyle="butt")
                if index > 0:
                    ax.plot([index, index], sorted((y, levels[index - 1])), color="#777777",
                            lw=.55, linestyle=":")
            ax.text(.07, levels[0] + .08, label, color=color, fontsize=7.4, va="bottom")
        buf = io.StringIO()
        fig.savefig(buf, format="svg", transparent=True, metadata={"Date": None})
        plt.close(fig)

    # matplotlib emits a standard external W3C declaration. The embedding
    # boundary accepts standalone SVG XML without a DTD.
    svg = re.sub(r'<!DOCTYPE svg PUBLIC "[^"]+"\s+"[^"]+">\s*', "", buf.getvalue(), count=1)
    # Keep chemical subscripts as Arial text, including on hosts whose Arial
    # lacks the dedicated Unicode subscript glyphs.
    svg = re.sub(r"\{([23])\}(?=</text>)", r'<tspan font-size="6.1px" baseline-shift="sub">\1</tspan>', svg)
    path.write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, nargs="?", default=Path(__file__).with_name("perovskite_band_alignment.svg"))
    write_svg(parser.parse_args().out)
