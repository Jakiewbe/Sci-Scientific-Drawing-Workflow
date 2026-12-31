"""Deterministic scientific color semantics, WCAG 2.2 contrast, and CVD (Machado 2009) safety auditor."""
from __future__ import annotations

import math
import re
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sci_fig.backends.external_svg import ExternalSvgError, load_external_svg

# Machado, Oliveira & Fernandes (2009) severity=1.0 linear-RGB CVD simulation matrices
_CVD_MATRICES: Dict[str, np.ndarray] = {
    "deuteranopia": np.array(
        [
            [0.367322, 0.860646, -0.227968],
            [0.280085, 0.672501, 0.047413],
            [-0.011820, 0.042940, 0.968881],
        ],
        dtype=np.float64,
    ),
    "protanopia": np.array(
        [
            [0.152286, 1.052583, -0.204868],
            [0.114503, 0.786281, 0.099216],
            [-0.003882, -0.048116, 1.051998],
        ],
        dtype=np.float64,
    ),
    "tritanopia": np.array(
        [
            [1.255528, -0.076749, -0.178779],
            [-0.078411, 0.930809, 0.147602],
            [0.004733, 0.691367, 0.303900],
        ],
        dtype=np.float64,
    ),
}

_SRGB_TO_XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float64,
)
_D65_WHITE = np.array([0.95047, 1.00000, 1.08883], dtype=np.float64)


def hex_to_srgb01(hex_color: str) -> np.ndarray:
    h = hex_color.strip() if isinstance(hex_color, str) else ""
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", h):
        raise ValueError(f"Invalid hex color (expected #RRGGBB): {hex_color!r}")
    return np.array([int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)], dtype=np.float64) / 255.0


def srgb01_to_hex(rgb: np.ndarray) -> str:
    clipped = np.clip(np.round(rgb * 255.0), 0, 255).astype(int)
    return f"#{clipped[0]:02X}{clipped[1]:02X}{clipped[2]:02X}"


def srgb_to_linear(c: np.ndarray) -> np.ndarray:
    """IEC 61966-2-1 sRGB to linear-light RGB conversion."""
    return np.where(c <= 0.04045, c / 12.92, np.power((c + 0.055) / 1.055, 2.4))


def _linear_to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)


def srgb_to_lab(hex_color: str) -> Tuple[float, float, float]:
    lin = srgb_to_linear(hex_to_srgb01(hex_color))
    xyz = (_SRGB_TO_XYZ @ lin) / _D65_WHITE

    def _f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > (6.0 / 29.0) ** 3 else (t / (3.0 * (6.0 / 29.0) ** 2)) + 4.0 / 29.0

    fx, fy, fz = _f(float(xyz[0])), _f(float(xyz[1])), _f(float(xyz[2]))
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def delta_e_lab(hex_a: str, hex_b: str) -> float:
    la, aa, ba = srgb_to_lab(hex_a)
    lb, ab, bb = srgb_to_lab(hex_b)
    return math.sqrt((la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2)


def simulate_cvd_hex(hex_color: str, deficiency: str = "deuteranopia") -> str:
    if deficiency not in _CVD_MATRICES:
        raise ValueError(f"Unknown CVD deficiency '{deficiency}'; choose from {sorted(_CVD_MATRICES)}")
    lin = srgb_to_linear(hex_to_srgb01(hex_color))
    sim_lin = np.clip(_CVD_MATRICES[deficiency] @ lin, 0.0, 1.0)
    return srgb01_to_hex(_linear_to_srgb(sim_lin))


def relative_luminance(hex_color: str) -> float:
    lin = srgb_to_linear(hex_to_srgb01(hex_color))
    return float(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])


def wcag_contrast_ratio(hex_fg: str, hex_bg: str = "#FFFFFF") -> float:
    l1, l2 = relative_luminance(hex_fg), relative_luminance(hex_bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def audit_color_semantics(ir: Dict[str, Any], base_dir: Optional[Path] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Audit semantic color palette for normal-vision separation, unconditional Deuteranopia &
    Protanopia CVD safety (ΔE_cvd >= 9.5), palette budget, and WCAG 2.2 AA (4.5:1) callout contrast."""
    issues: List[Dict[str, Any]] = []
    colors: Dict[str, str] = ir.get("visual_direction", {}).get("color_semantics", {})
    keys = list(colors.keys())

    if len(keys) > 8:
        issues.append(
            {
                "layer": "L2_COLOR_CVD",
                "code": "PALETTE_BUDGET_HIGH",
                "severity": "warning",
                "target_id": "visual_direction.color_semantics",
                "message": f"Palette defines {len(keys)} semantic colors (> 8 recommended ceiling for scientific legibility).",
                "suggested_patch": {"action": "consolidate_secondary_neutral_tones", "target_max_colors": 8},
            }
        )

    # Validate hex syntax cleanly so invalid colors report structured errors rather than crashing
    valid_keys: List[str] = []
    for k in keys:
        try:
            hex_to_srgb01(colors[k])
            valid_keys.append(k)
        except Exception:
            issues.append(
                {
                    "layer": "L2_COLOR_CVD",
                    "code": "INVALID_HEX_COLOR",
                    "severity": "error",
                    "target_id": k,
                    "message": f"Semantic color '{k}' has invalid hex value '{colors[k]}'.",
                    "suggested_patch": {"color_key": k, "hint": "Use #RRGGBB hex format"},
                }
            )

    min_normal_de = float("inf")
    min_deut_de = float("inf")
    min_prot_de = float("inf")

    for i in range(len(valid_keys)):
        for j in range(i + 1, len(valid_keys)):
            ka, kb = valid_keys[i], valid_keys[j]
            ha, hb = colors[ka], colors[kb]
            de_norm = delta_e_lab(ha, hb)
            min_normal_de = min(min_normal_de, de_norm)

            if de_norm < 6.0:
                issues.append(
                    {
                        "layer": "L2_COLOR_CVD",
                        "code": "COLOR_NEAR_DUPLICATE",
                        "severity": "error",
                        "target_id": f"{ka}<->{kb}",
                        "message": f"Semantic colors '{ka}' ({ha}) and '{kb}' ({hb}) are nearly indistinguishable (ΔE={de_norm:.1f} < 6.0).",
                        "suggested_patch": {"color_key": kb, "hint": "Increase lightness or hue separation by ΔE >= 15"},
                    }
                )
            elif de_norm < 12.0:
                issues.append(
                    {
                        "layer": "L2_COLOR_CVD",
                        "code": "COLOR_LOW_SEPARATION",
                        "severity": "warning",
                        "target_id": f"{ka}<->{kb}",
                        "message": f"Semantic colors '{ka}' ({ha}) and '{kb}' ({hb}) have modest perceptual separation (ΔE={de_norm:.1f} < 12.0).",
                        "suggested_patch": {"color_key": kb, "hint": "Separate lightness L* by >= 15 units"},
                    }
                )

            # Unconditional Deuteranopia & Protanopia CVD check (no de_norm >= 15 loophole!)
            for cvd_kind in ("deuteranopia", "protanopia"):
                de_cvd = delta_e_lab(simulate_cvd_hex(ha, cvd_kind), simulate_cvd_hex(hb, cvd_kind))
                if cvd_kind == "deuteranopia":
                    min_deut_de = min(min_deut_de, de_cvd)
                else:
                    min_prot_de = min(min_prot_de, de_cvd)
                if de_norm >= 6.0 and de_cvd < 9.5:
                    sev = "error" if de_cvd < 6.5 else "warning"
                    issues.append(
                        {
                            "layer": "L2_COLOR_CVD",
                            "code": f"CVD_{cvd_kind.upper()}_COLLISION",
                            "severity": sev,
                            "target_id": f"{ka}<->{kb}",
                            "message": (
                                f"Colors '{ka}' ({ha}) and '{kb}' ({hb}) collide under {cvd_kind} "
                                f"(normal ΔE={de_norm:.1f} -> {cvd_kind} ΔE={de_cvd:.1f} < 9.5)."
                            ),
                            "suggested_patch": {
                                "color_key": kb,
                                "hint": "Shift one color along the blue-yellow axis or separate L* lightness by >= 20",
                            },
                        }
                    )

    # Check callout annotation text legibility against white (#FFFFFF) per W3C WCAG 2.2 AA normal text (>= 4.5:1 for 7pt bold).
    # Annotations may override the object's semantic colour with a darker `text_color` (leader/dot keep semantic colour).
    for ann in ir.get("layout", {}).get("annotations", []):
        ck = ann.get("semantic_color_key")
        text_override = ann.get("text_color")
        text_hex: Optional[str] = None
        source = ""
        if isinstance(text_override, str):
            try:
                hex_to_srgb01(text_override)
                text_hex = text_override
                source = f"text_color {text_override}"
            except Exception:
                issues.append(
                    {
                        "layer": "L2_COLOR_CVD",
                        "code": "INVALID_HEX_COLOR",
                        "severity": "error",
                        "target_id": ann["annotation_id"],
                        "message": f"Callout '{ann['annotation_id']}' text_color '{text_override}' is not a valid #RRGGBB hex colour.",
                        "suggested_patch": {"annotation_id": ann["annotation_id"], "hint": "Use #RRGGBB hex format or remove text_color"},
                    }
                )
        if text_hex is None and ck and ck in valid_keys:
            text_hex = colors[ck]
            source = f"'{ck}' ({colors[ck]})"
        if text_hex is not None:
            ratio = wcag_contrast_ratio(text_hex, "#FFFFFF")
            if ratio < 2.0:
                issues.append(
                    {
                        "layer": "L2_COLOR_CVD",
                        "code": "CALLOUT_CONTRAST_FAIL",
                        "severity": "error",
                        "target_id": ann["annotation_id"],
                        "message": f"Callout '{ann['annotation_id']}' text colour {source} has contrast {ratio:.2f}:1 on white (< 2.0 illegible).",
                        "suggested_patch": {"color_key": ck or "text_color", "hint": "Darken callout text colour to achieve >= 4.5:1 WCAG 2.2 AA contrast on white"},
                    }
                )
            elif ratio < 4.5:
                issues.append(
                    {
                        "layer": "L2_COLOR_CVD",
                        "code": "CALLOUT_CONTRAST_LOW",
                        "severity": "warning",
                        "target_id": ann["annotation_id"],
                        "message": f"Callout '{ann['annotation_id']}' text colour {source} has contrast {ratio:.2f}:1 on white (< 4.5 WCAG 2.2 AA for 7 pt text).",
                        "suggested_patch": {"color_key": ck or "text_color", "hint": "Darken text tone (or add annotation text_color) to achieve >= 4.5:1 contrast on white"},
                    }
                )

    metrics = {
        "color_count": len(keys),
        "min_normal_delta_e": round(min_normal_de, 2) if min_normal_de != float("inf") else None,
        "min_deuteranopia_delta_e": round(min_deut_de, 2) if min_deut_de != float("inf") else None,
        "min_protanopia_delta_e": round(min_prot_de, 2) if min_prot_de != float("inf") else None,
    }
    external_colors = {}
    for node in ir.get("geometry_nodes", []):
        if node["generator"] != "external_svg":
            continue
        oid = node["object_id"]
        try:
            svg = load_external_svg(node["params"], base_dir)
        except ExternalSvgError as exc:
            issues.append({
                "layer": "L2_COLOR_CVD", "code": exc.code, "severity": "error",
                "target_id": oid, "message": str(exc), "suggested_patch": {},
            })
            continue
        external_colors[oid] = {
            "all": sorted(svg.colors | svg.gradient_colors | svg.role_excluded_colors),
            "chromatic": svg.chromatic_colors,
            "gradient_stop_count_distinct": len(svg.gradient_colors),
            "role_excluded_count": len(svg.role_excluded_colors),
        }
        # Retain the worst example and count per rule/severity for dense sampled bands.
        summaries = {}
        palette = svg.chromatic_colors
        labs = {c: srgb_to_lab(c) for c in palette}
        simulated = {kind: {c: srgb_to_lab(simulate_cvd_hex(c, kind)) for c in palette}
                     for kind in ("deuteranopia", "protanopia")}
        for ha, hb in combinations(palette, 2):
            normal = math.dist(labs[ha], labs[hb])
            checks = [("COLOR_NEAR_DUPLICATE" if normal < 6 else "COLOR_LOW_SEPARATION", normal, 6.0, 12.0)]
            for kind, values in simulated.items():
                cvd = math.dist(values[ha], values[hb])
                checks.append((f"CVD_{kind.upper()}_COLLISION", cvd, 6.5, 9.5))
            for code, delta, error_floor, warning_floor in checks:
                if delta < warning_floor:
                    severity = "error" if delta < error_floor else "warning"
                    key = (code, severity)
                    count, worst, previous = summaries.get(key, (0, float("inf"), None))
                    if delta >= worst:
                        summaries[key] = (count + 1, worst, previous)
                        continue
                    summaries[key] = (count + 1, delta, {
                        "layer": "L2_COLOR_CVD", "code": code,
                        "severity": severity,
                        "target_id": f"{oid}:{ha}<->{hb}",
                        "message": f"External SVG colors {ha} and {hb} have ΔE {delta:.1f} (threshold {warning_floor:g}).",
                        "suggested_patch": {"hint": "Separate the series colors in the source plot."},
                    })
        for count, _, issue in summaries.values():
            if count > 1:
                issue["message"] += f" Worst of {count} affected pairs in this panel."
                issue["affected_pairs"] = count
            issues.append(issue)
    metrics["external_svg_colors"] = external_colors
    return issues, metrics
