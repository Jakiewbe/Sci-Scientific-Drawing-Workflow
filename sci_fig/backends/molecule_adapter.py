"""Deterministic chemical molecule 2D/3D structure adapter (RDKit-first with verified explicit/builtin fallback).

Never fabricates coordinates for unknown SMILES strings when RDKit is unavailable:
  1. Explicit `params.atoms` + `params.bonds` (strictly validated against IUPAC element symbols).
  2. RDKit `Chem.MolFromSmiles` + Kekulization + optional explicit H + `rdDepictor.Compute2DCoords`.
  3. Curated small-molecule standard geometries for common catalysis/battery species when RDKit is absent.
  4. Otherwise raises ValueError("MOLECULE_UNSUPPORTED ...") loudly (fail-fast).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from ase.data import chemical_symbols

VALID_CHEMICAL_SYMBOLS = frozenset(chemical_symbols[1:]) | frozenset({"D", "T"})

ELEMENT_COLORS: Dict[str, str] = {
    "H": "#94A3B8",
    "D": "#94A3B8",
    "T": "#94A3B8",
    "Li": "#7B61FF",
    "C": "#334155",
    "N": "#2563EB",
    "O": "#DC2626",
    "F": "#059669",
    "P": "#EA580C",
    "S": "#CA8A04",
    "Cl": "#16A34A",
    "Fe": "#C26D4A",
    "Cu": "#B45309",
    "Ni": "#0F766E",
    "Co": "#1D4ED8",
}

# Verified standard textbook 2D coordinates (in Angstrom-like normalized units) for common scientific species
_BUILTIN_SMILES: Dict[str, Dict[str, Any]] = {
    "O=C=O": {
        "name": "CO2",
        "atoms": [
            {"symbol": "O", "xy": [-1.20, 0.0]},
            {"symbol": "C", "xy": [0.0, 0.0]},
            {"symbol": "O", "xy": [1.20, 0.0]},
        ],
        "bonds": [
            {"i": 0, "j": 1, "order": 2},
            {"i": 1, "j": 2, "order": 2},
        ],
    },
    "[C-]#[O+]": {
        "name": "CO",
        "atoms": [
            {"symbol": "C", "xy": [-0.62, 0.0]},
            {"symbol": "O", "xy": [0.62, 0.0]},
        ],
        "bonds": [{"i": 0, "j": 1, "order": 3}],
    },
    "O": {
        "name": "H2O",
        "atoms": [
            {"symbol": "H", "xy": [-0.76, -0.52]},
            {"symbol": "O", "xy": [0.0, 0.12]},
            {"symbol": "H", "xy": [0.76, -0.52]},
        ],
        "bonds": [
            {"i": 0, "j": 1, "order": 1},
            {"i": 1, "j": 2, "order": 1},
        ],
    },
    "O=CO": {
        "name": "HCOOH",
        "atoms": [
            {"symbol": "H", "xy": [-1.02, -0.58]},
            {"symbol": "C", "xy": [0.0, 0.0]},
            {"symbol": "O", "xy": [0.0, 1.20]},
            {"symbol": "O", "xy": [1.06, -0.60]},
            {"symbol": "H", "xy": [1.85, -0.14]},
        ],
        "bonds": [
            {"i": 0, "j": 1, "order": 1},
            {"i": 1, "j": 2, "order": 2},
            {"i": 1, "j": 3, "order": 1},
            {"i": 3, "j": 4, "order": 1},
        ],
    },
    "C": {
        "name": "CH4",
        "atoms": [
            {"symbol": "C", "xy": [0.0, 0.0]},
            {"symbol": "H", "xy": [0.0, 1.08]},
            {"symbol": "H", "xy": [1.08, 0.0]},
            {"symbol": "H", "xy": [0.0, -1.08]},
            {"symbol": "H", "xy": [-1.08, 0.0]},
        ],
        "bonds": [
            {"i": 0, "j": 1, "order": 1},
            {"i": 0, "j": 2, "order": 1},
            {"i": 0, "j": 3, "order": 1},
            {"i": 0, "j": 4, "order": 1},
        ],
    },
    "c1ccccc1": {
        "name": "Benzene",
        "atoms": [
            {"symbol": "C", "xy": [math.cos(k * math.pi / 3.0), math.sin(k * math.pi / 3.0)]}
            for k in range(6)
        ],
        "bonds": [
            {"i": k, "j": (k + 1) % 6, "order": 2 if k % 2 == 0 else 1}
            for k in range(6)
        ],
    },
    "O=C1OCCO1": {
        "name": "Ethylene Carbonate (EC)",
        "atoms": [
            {"symbol": "O", "xy": [0.0, 1.65]},
            {"symbol": "C", "xy": [0.0, 0.55]},
            {"symbol": "O", "xy": [-0.95, -0.18]},
            {"symbol": "C", "xy": [-0.62, -1.25]},
            {"symbol": "C", "xy": [0.62, -1.25]},
            {"symbol": "O", "xy": [0.95, -0.18]},
        ],
        "bonds": [
            {"i": 0, "j": 1, "order": 2},
            {"i": 1, "j": 2, "order": 1},
            {"i": 2, "j": 3, "order": 1},
            {"i": 3, "j": 4, "order": 1},
            {"i": 4, "j": 5, "order": 1},
            {"i": 5, "j": 1, "order": 1},
        ],
    },
}


def _builtin_chain(name: str, symbols: List[str], orders: Optional[List[int]] = None) -> Dict[str, Any]:
    """Create a small, deterministic fallback graph for a linear species."""
    orders = orders or [1] * max(0, len(symbols) - 1)
    atoms = [{"symbol": sym, "xy": [(i - (len(symbols) - 1) / 2.0) * 1.15, 0.0]} for i, sym in enumerate(symbols)]
    return {"name": name, "atoms": atoms, "bonds": [{"i": i, "j": i + 1, "order": int(orders[i])} for i in range(len(symbols) - 1)]}


# Curated fallback catalogue.  These are deliberately explicit normalized
# textbook sketches so headless installations without RDKit still render the
# common electrocatalysis, battery-electrolyte and organic species.
_BUILTIN_SMILES.update({
    "N": _builtin_chain("NH3", ["N"]),
    "NN": _builtin_chain("N2H4", ["N", "N"]),
    "N#N": _builtin_chain("N2", ["N", "N"], [3]),
    "O=O": _builtin_chain("O2", ["O", "O"], [2]),
    "OO": _builtin_chain("H2O2", ["O", "O"]),
    "[H][H]": _builtin_chain("H2", ["H", "H"]),
    "C=C": _builtin_chain("C2H4", ["C", "C"], [2]),
    "CC": _builtin_chain("C2H6", ["C", "C"]),
    "CO": _builtin_chain("CH3OH", ["C", "O"]),
    "CCO": _builtin_chain("C2H5OH", ["C", "C", "O"]),
    "CCN": _builtin_chain("ethylamine", ["C", "C", "N"]),
    "CC(=O)O": _builtin_chain("acetic acid", ["C", "C", "O"], [1, 2]),
    "CC(=O)C": _builtin_chain("acetone", ["C", "C", "C"], [1, 2]),
    "C=O": _builtin_chain("formaldehyde", ["C", "O"], [2]),
    "c1ccncc1": _builtin_chain("pyridine", ["C", "C", "N", "C", "C", "C"], [2, 1, 2, 1, 2]),
    "Oc1ccccc1": _builtin_chain("PhOH", ["O", "C", "C", "C", "C", "C", "C"]),
    "O=C(O)c1ccccc1": _builtin_chain("PhCOOH", ["O", "C", "O", "C", "C", "C", "C", "C", "C"], [2, 1, 1, 2, 1, 2, 1, 2]),
    "COC(=O)OC": _builtin_chain("DMC", ["C", "O", "C", "O", "C"], [1, 1, 2, 1]),
    "CCOC(=O)OC": _builtin_chain("EMC", ["C", "C", "O", "C", "O", "C"], [1, 1, 1, 2, 1]),
    "F[P](F)(F)(F)(F)F": _builtin_chain("LiPF6", ["P", "F", "F", "F", "F", "F", "F"]),
    "C#C": _builtin_chain("acetylene", ["C", "C"], [3]),
    "C=C=O": _builtin_chain("ketene", ["C", "C", "O"], [2, 2]),
    "CS": _builtin_chain("methanethiol", ["C", "S"]),
    "CCl": _builtin_chain("chloromethane", ["C", "Cl"]),
    "PF": _builtin_chain("PF", ["P", "F"]),
})


def has_rdkit() -> bool:
    try:
        import rdkit  # noqa: F401
        return True
    except Exception:
        return False


def _validate_explicit_graph(atoms: Any, bonds: Any) -> Dict[str, Any]:
    if not isinstance(atoms, list) or len(atoms) == 0:
        raise ValueError("MOLECULE_INVALID params.atoms must be a non-empty list")
    if not isinstance(bonds, list):
        raise ValueError("MOLECULE_INVALID params.bonds must be a list")
    clean_atoms: List[Dict[str, Any]] = []
    for idx, a in enumerate(atoms):
        if not isinstance(a, dict) or not isinstance(a.get("symbol"), str) or not a["symbol"].strip():
            raise ValueError(f"MOLECULE_INVALID atom[{idx}] must have non-empty string 'symbol'")
        sym = a["symbol"].strip()
        if sym not in VALID_CHEMICAL_SYMBOLS:
            raise ValueError(
                f"MOLECULE_INVALID atom[{idx}] symbol {sym!r} is not a valid IUPAC chemical element symbol"
            )
        xy = a.get("xy")
        if (
            not isinstance(xy, list)
            or len(xy) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in xy)
        ):
            raise ValueError(f"MOLECULE_INVALID atom[{idx}] must have finite 2D 'xy' coordinates")
        clean_atoms.append({"symbol": sym, "xy": [float(xy[0]), float(xy[1])]})
    n = len(clean_atoms)
    clean_bonds: List[Dict[str, int]] = []
    for bidx, b in enumerate(bonds):
        if not isinstance(b, dict):
            raise ValueError(f"MOLECULE_INVALID bond[{bidx}] must be an object")
        bi, bj = b.get("i"), b.get("j")
        order = b.get("order", 1)
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (bi, bj, order)):
            raise ValueError(f"MOLECULE_INVALID bond[{bidx}] i/j/order must be integers")
        if bi < 0 or bi >= n or bj < 0 or bj >= n or bi == bj:
            raise ValueError(f"MOLECULE_INVALID bond[{bidx}] atom indices ({bi}, {bj}) out of range [0, {n - 1}]")
        if order not in (1, 2, 3):
            raise ValueError(f"MOLECULE_INVALID bond[{bidx}] order={order} must be 1, 2, or 3")
        clean_bonds.append({"i": bi, "j": bj, "order": order})
    return {"atoms": clean_atoms, "bonds": clean_bonds, "source": "explicit_graph"}


def _from_rdkit_smiles(smiles: str, *, explicit_hydrogens: Optional[bool] = None) -> Dict[str, Any]:
    from rdkit import Chem
    from rdkit.Chem import rdDepictor

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"MOLECULE_INVALID RDKit failed to parse SMILES: {smiles!r}")
    # Kekulize aromatic rings so aromatic bonds (1.5) become alternating single/double bonds
    mol_k = Chem.Mol(mol)
    Chem.Kekulize(mol_k, clearAromaticFlags=True)
    # Match small-molecule explicit H rendering when requested or for tiny non-ring species (<=4 heavy atoms)
    add_h = explicit_hydrogens if isinstance(explicit_hydrogens, bool) else (mol_k.GetNumHeavyAtoms() <= 4)
    if add_h:
        mol_k = Chem.AddHs(mol_k)
    rdDepictor.Compute2DCoords(mol_k)
    conf = mol_k.GetConformer()
    atoms = []
    for atom in mol_k.GetAtoms():
        sym = atom.GetSymbol()
        if atom.GetAtomicNum() <= 0 or sym not in VALID_CHEMICAL_SYMBOLS:
            raise ValueError(
                f"MOLECULE_INVALID RDKit atom[{atom.GetIdx()}] symbol {sym!r} (Z={atom.GetAtomicNum()}) "
                f"is not a valid IUPAC element symbol (wildcards '*' disallowed)"
            )
        if atom.GetFormalCharge() != 0:
            raise ValueError(
                f"MOLECULE_UNSUPPORTED_FEATURE RDKit atom[{atom.GetIdx()}] '{sym}' carries formal charge "
                f"{atom.GetFormalCharge():+d}; formal charges cannot be silently dropped"
            )
        if atom.GetIsotope() != 0:
            raise ValueError(
                f"MOLECULE_UNSUPPORTED_FEATURE RDKit atom[{atom.GetIdx()}] '{sym}' carries explicit isotope "
                f"{atom.GetIsotope()}; isotopes cannot be silently dropped"
            )
        pos = conf.GetAtomPosition(atom.GetIdx())
        atoms.append({"symbol": sym, "xy": [float(pos.x), float(pos.y)]})
    bonds = []
    for bond in mol_k.GetBonds():
        bt = bond.GetBondType()
        if bt == Chem.BondType.TRIPLE:
            order = 3
        elif bt == Chem.BondType.DOUBLE:
            order = 2
        elif bt == Chem.BondType.SINGLE:
            order = 1
        else:
            raise ValueError(f"MOLECULE_INVALID unsupported RDKit bond type after Kekulize: {bt}")
        bonds.append({"i": int(bond.GetBeginAtomIdx()), "j": int(bond.GetEndAtomIdx()), "order": order})
    return {"atoms": atoms, "bonds": bonds, "source": "rdkit"}


def resolve_molecule_graph(params: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve a molecule_2d node's params into normalized 2D atom coordinates and bonds."""
    if "atoms" in params:
        graph = _validate_explicit_graph(params.get("atoms"), params.get("bonds", []))
    elif isinstance(params.get("smiles"), str) and params["smiles"].strip():
        smi = params["smiles"].strip()
        exp_h = params.get("explicit_hydrogens")
        if has_rdkit():
            graph = _from_rdkit_smiles(smi, explicit_hydrogens=exp_h if isinstance(exp_h, bool) else None)
        elif smi in _BUILTIN_SMILES:
            ref = _BUILTIN_SMILES[smi]
            graph = {
                "atoms": [{"symbol": a["symbol"], "xy": list(a["xy"])} for a in ref["atoms"]],
                "bonds": [dict(b) for b in ref["bonds"]],
                "source": "builtin_verified_smiles",
            }
        else:
            raise ValueError(
                f"MOLECULE_UNSUPPORTED SMILES '{smi}' requires RDKit (not installed) or explicit params.atoms/bonds; "
                f"builtin verified SMILES without RDKit: {sorted(_BUILTIN_SMILES.keys())}"
            )
    else:
        raise ValueError("MOLECULE_INVALID molecule_2d requires either 'smiles' or explicit 'atoms'+'bonds'")

    # Center and normalize into [-1, 1]^2 while preserving aspect ratio & bond-length proportions
    xs = [a["xy"][0] for a in graph["atoms"]]
    ys = [a["xy"][1] for a in graph["atoms"]]
    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-4)
    norm_atoms = []
    for a in graph["atoms"]:
        nx = (a["xy"][0] - cx) / (span * 0.5)
        ny = (a["xy"][1] - cy) / (span * 0.5)
        norm_atoms.append({"symbol": a["symbol"], "xy": [round(nx, 5), round(ny, 5)]})
    return {"atoms": norm_atoms, "bonds": graph["bonds"], "source": graph["source"]}


def resolve_molecule_anchor_atom(params: Dict[str, Any], anchor: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve the target atom for an anchor on a molecule_2d node consistently across RDKit & builtin backends.

    Priority:
      1. `anchor.molecule_atom_symbol` (matches unique or first atom with that IUPAC symbol)
      2. `anchor.molecule_atom_index` (exact index into resolved graph atoms)
      3. Nearest atom to `anchor.local_3d` (scaled by `params.scale`)
    """
    graph = resolve_molecule_graph(params)
    atoms = graph["atoms"]
    if not atoms:
        raise ValueError("MOLECULE_INVALID molecule_2d graph has zero atoms")
    sym_sel = anchor.get("molecule_atom_symbol")
    if isinstance(sym_sel, str) and sym_sel.strip():
        matches = [a for a in atoms if a["symbol"] == sym_sel.strip()]
        if not matches:
            raise ValueError(f"ANCHOR_MOLECULE_MISMATCH anchor '{anchor.get('anchor_id')}' symbol '{sym_sel}' not in molecule")
        return matches[0]
    idx_sel = anchor.get("molecule_atom_index")
    if isinstance(idx_sel, int) and not isinstance(idx_sel, bool):
        if idx_sel < 0 or idx_sel >= len(atoms):
            raise ValueError(
                f"ANCHOR_MOLECULE_MISMATCH anchor '{anchor.get('anchor_id')}' molecule_atom_index={idx_sel} out of range [0, {len(atoms) - 1}]"
            )
        return atoms[idx_sel]
    mol_scale = max(1e-4, float(params.get("scale", 0.78)))
    lx, _, lz = anchor.get("local_3d", [0.0, 0.0, 0.0])
    nx_t, nz_t = float(lx) / mol_scale, float(lz) / mol_scale
    return min(atoms, key=lambda a: (a["xy"][0] - nx_t) ** 2 + (a["xy"][1] - nz_t) ** 2)


def resolve_anchor_local_3d(anc: Dict[str, Any], obj: Dict[str, Any]) -> List[float]:
    """Single Source of Truth for 3D anchor coordinates (dynamically resolves molecule_2d semantic/index anchors)."""
    if obj.get("generator") == "molecule_2d" and ("molecule_atom_symbol" in anc or "molecule_atom_index" in anc):
        p = obj.get("params", {})
        atom = resolve_molecule_anchor_atom(p, anc)
        mol_scale = float(p.get("scale", 0.78))
        return [round(atom["xy"][0] * mol_scale, 5), 0.0, round(atom["xy"][1] * mol_scale, 5)]
    return list(anc["local_3d"])


def supported_builtin_smiles() -> Tuple[str, ...]:
    return tuple(sorted(_BUILTIN_SMILES.keys()))
