"""Deterministic chemical molecule 2D/3D structure adapter (RDKit-first with verified explicit/builtin fallback).

Never fabricates coordinates for unknown SMILES strings when RDKit is unavailable:
  1. Explicit `params.atoms` + `params.bonds` (strictly validated against IUPAC element symbols).
  2. Curated charged species with explicit label metadata, otherwise RDKit when available.
  3. Curated small-molecule standard geometries for common catalysis/battery species when RDKit is absent.
  4. Otherwise raises ValueError("MOLECULE_UNSUPPORTED ...") loudly (fail-fast).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

# Standard 119-entry IUPAC symbol table (index == atomic number Z; 0 == dummy "X").
chemical_symbols: Tuple[str, ...] = (
    "X",
    "H", "He",
    "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar",
    "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr",
    "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd",
    "In", "Sn", "Sb", "Te", "I", "Xe",
    "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy",
    "Ho", "Er", "Tm", "Yb", "Lu",
    "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi",
    "Po", "At", "Rn",
    "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf",
    "Es", "Fm", "Md", "No", "Lr",
    "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc",
    "Lv", "Ts", "Og",
)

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

def _point(origin, angle, length=1.0):
    theta = math.radians(angle)
    return (origin[0] + length * math.cos(theta), origin[1] + length * math.sin(theta))


def _graph(name, symbols, points, edges):
    """Fit the centered sketch in [-1, 1] without changing angles or bond proportions."""
    xs, ys = zip(*points)
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    half_span = max(max(xs) - min(xs), max(ys) - min(ys)) / 2 or 1.0
    return {
        "name": name,
        "atoms": [{"symbol": sym, "xy": [(x - cx) / half_span, (y - cy) / half_span]}
                  for sym, (x, y) in zip(symbols, points, strict=True)],
        "bonds": [{"i": i, "j": j, "order": order} for i, j, order in edges],
    }


def _zigzag_chain(name, symbols, orders=None, *, linear=False):
    points = [(0., 0.)]
    for i in range(len(symbols) - 1):
        angle = 0 if linear or len(symbols) == 2 else (30 if i % 2 == 0 else -30)
        points.append(_point(points[-1], angle))
    orders = orders or [1] * (len(symbols) - 1)
    return _graph(name, symbols, points, [(i, i + 1, order) for i, order in enumerate(orders)])


def _regular_ring(symbols, *, aromatic=False, start=0):
    n = len(symbols)
    radius = 0.5 / math.sin(math.pi / n)
    points = [_point((0, 0), start + i * 360 / n, radius) for i in range(n)]
    edges = [(i, (i + 1) % n, 2 if aromatic and i % 2 == 0 else 1) for i in range(n)]
    return points, edges


def _aromatic(name, symbols, substituent=None):
    points, edges = _regular_ring(symbols, aromatic=True)
    prefix_symbols, prefix_points, prefix_edges = (), [], []
    if substituent == "O":
        prefix_symbols = ("O",)
        prefix_points = [_point(points[0], 0)]
        prefix_edges = [(0, 1, 1)]
    elif substituent == "C":
        prefix_symbols = ("C",)
        prefix_points = [_point(points[0], 0)]
        prefix_edges = [(0, 1, 1)]
    elif substituent == "COOH":
        carbonyl = _point(points[0], 0)
        prefix_symbols = ("O", "C", "O")
        prefix_points = [_point(carbonyl, 60), carbonyl, _point(carbonyl, -60)]
        prefix_edges = [(0, 1, 2), (1, 2, 1), (1, 3, 1)]
    offset = len(prefix_symbols)
    edges = prefix_edges + [(i + offset, j + offset, order) for i, j, order in edges]
    return _graph(name, (*prefix_symbols, *symbols), prefix_points + points, edges)


def _branched(name, center, branches):
    """Each arm contains (element, absolute angle, length, bond order) steps."""
    symbols, points, edges = [center], [(0., 0.)], []
    for arm in branches:
        parent = 0
        for symbol, angle, length, order in arm:
            points.append(_point(points[parent], angle, length))
            edges.append((parent, len(symbols), order))
            symbols.append(symbol)
            parent = len(symbols) - 1
    return _graph(name, symbols, points, edges)


def _carbonyl(name, left, right):
    graph = _branched(name, "C", ((("O", 90, 1, 2),), left, right))
    # Heavy atoms follow their order in the corresponding SMILES.
    left_indices = range(1 + len(left), 1, -1)
    right_indices = range(2 + len(left), len(graph["atoms"]))
    indices = [*left_indices, 0, 1, *right_indices]
    position = {old: new for new, old in enumerate(indices)}
    graph["atoms"] = [graph["atoms"][i] for i in indices]
    for bond in graph["bonds"]:
        bond["i"], bond["j"] = position[bond["i"]], position[bond["j"]]
    return graph


def _with_charges(graph, charges):
    for i, charge in charges.items():
        graph["atoms"][i]["charge"] = charge
    return graph


def _octahedral_proj():
    # Project the three perpendicular F–P–F axes along a cubic body diagonal.
    graph = _branched("PF6−", "P", [(("F", a, 1, 1),) for a in range(0, 360, 60)])
    return _with_charges(graph, {0: -1})


def _ethylene_carbonate():
    symbols = ("C", "O", "C", "C", "O")
    points, edges = _regular_ring(symbols, start=90)
    return _graph("Ethylene Carbonate (EC)", ("O", *symbols),
                  [_point(points[0], 90), *points],
                  [(0, 1, 2), *((i + 1, j + 1, order) for i, j, order in edges)])


def _aryl_arm(name, ring, order):
    points, edges = _regular_ring(ring)
    # Furan oxygen is the last atom and has two single bonds.
    edges = [(i+2, j+2, 2 if i % 2 == 0 and j else 1) for i,j,_ in edges]
    carbon = _point(points[0], 0)
    return _graph(name, "OC"+ring, [_point(carbon, 60), carbon, *points],
                  [(0, 1, order), (1, 2, 1), *edges])


def _para_oxygen(name, order):
    points, edges = _regular_ring("CCCCCC")
    # Preserve SMILES atom order, including the branch at the para position.
    ids = (1, 2, 3, 4, 6, 7)
    double = (1, 4) if order == 2 else (0, 2, 4)
    return _graph(name, "OCCCCOCC", [_point(points[0], 0), *points[:4], _point(points[3], 180), *points[4:]],
                  [(0,1,order), (4,5,order), *((ids[i], ids[j], 2 if i in double else 1) for i,j,_ in edges)])


_METHYL_LEFT = (("C", 210, 1, 1),)
_METHYL_RIGHT = (("C", 330, 1, 1),)
_METHOXY_LEFT = (("O", 210, 1, 1), ("C", 150, 1, 1))
_METHOXY_RIGHT = (("O", 330, 1, 1), ("C", 30, 1, 1))

# Curated textbook projections. Organic skeletons carry implicit hydrogens
# unless the geometry of the small molecule itself requires their depiction.
_BUILTIN_SMILES: Dict[str, Dict[str, Any]] = {
    "O=C=O": _zigzag_chain("CO2", ("O", "C", "O"), [2, 2], linear=True),
    "[C-]#[O+]": _with_charges(_zigzag_chain("CO", ("C", "O"), [3]), {0: -1, 1: 1}),
    "O": _graph("H2O", ("H", "O", "H"), [(-.76, -.52), (0, .07), (.76, -.52)],
                [(0, 1, 1), (1, 2, 1)]),
    "O=CO": _graph("HCOOH", ("H", "C", "O", "O", "H"),
                   [(-1.02, -.58), (0, 0), (0, 1.2), (1.06, -.60), (1.85, -.14)],
                   [(0, 1, 1), (1, 2, 2), (1, 3, 1), (3, 4, 1)]),
    "C": _branched("CH4", "C", [(("H", a, 1, 1),) for a in (90, 0, 270, 180)]),
    "c1ccccc1": _aromatic("Benzene", "CCCCCC"),
    "c1ccncc1": _aromatic("Pyridine", "CCCNCC"),
    "Oc1ccccc1": _aromatic("PhOH", "CCCCCC", "O"),
    "O=C(O)c1ccccc1": _aromatic("PhCOOH", "CCCCCC", "COOH"),
    "O=Cc1ccccc1": _aryl_arm("benzaldehyde", "CCCCCC", 2),
    "OCc1ccccc1": _aryl_arm("benzyl_alcohol", "CCCCCC", 1),
    "O=Cc1ccco1": _aryl_arm("furfural", "CCCCO", 2),
    "OCc1ccco1": _aryl_arm("furfuryl_alcohol", "CCCCO", 1),
    "Oc1ccc(O)cc1": _para_oxygen("hydroquinone", 1),
    "O=C1C=CC(=O)C=C1": _para_oxygen("benzoquinone", 2),
    "O=C1OCCO1": _ethylene_carbonate(),
    "N": _branched("NH3", "N", [(("H", a, .85, 1),) for a in (90, 210, 330)]),
    "NN": _graph("N2H4", ("N", "N", "H", "H", "H", "H"),
                 [(0, 0), (1, 0), _point((0, 0), 110, .75), _point((0, 0), 230, .75),
                  _point((1, 0), 40, .75), _point((1, 0), 290, .75)],
                 [(0, 1, 1), (0, 2, 1), (0, 3, 1), (1, 4, 1), (1, 5, 1)]),
    "N#N": _zigzag_chain("N2", ("N", "N"), [3]),
    "O=O": _zigzag_chain("O2", ("O", "O"), [2]),
    "OO": _graph("H2O2", ("O", "O", "H", "H"),
                 [(0, 0), (1, 0), _point((0, 0), 100, .75), _point((1, 0), 280, .75)],
                 [(0, 1, 1), (0, 2, 1), (1, 3, 1)]),
    "[H][H]": _zigzag_chain("H2", ("H", "H")),
    "C=C": _zigzag_chain("C2H4", ("C", "C"), [2]),
    "CC": _zigzag_chain("C2H6", ("C", "C")),
    "CO": _zigzag_chain("CH3OH", ("C", "O")),
    "CCO": _zigzag_chain("C2H5OH", ("C", "C", "O")),
    "CCN": _zigzag_chain("ethylamine", ("C", "C", "N")),
    "CC(=O)O": _carbonyl("acetic acid", _METHYL_LEFT, (("O", 330, 1, 1),)),
    "CC(=O)C": _carbonyl("acetone", _METHYL_LEFT, _METHYL_RIGHT),
    "C=O": _zigzag_chain("formaldehyde", ("C", "O"), [2]),
    "COC(=O)OC": _carbonyl("DMC", _METHOXY_LEFT, _METHOXY_RIGHT),
    "CCOC(=O)OC": _carbonyl("EMC", (*_METHOXY_LEFT, ("C", 210, 1, 1)), _METHOXY_RIGHT),
    "F[P](F)(F)(F)(F)F": _octahedral_proj(),  # legacy spelling
    "F[P-](F)(F)(F)(F)F": _octahedral_proj(),
    "C#C": _zigzag_chain("acetylene", ("C", "C"), [3]),
    "C=C=O": _zigzag_chain("ketene", ("C", "C", "O"), [2, 2], linear=True),
    "CS": _zigzag_chain("methanethiol", ("C", "S")),
    "CCl": _zigzag_chain("chloromethane", ("C", "Cl")),
    "PF": _zigzag_chain("PF", ("P", "F")),
    # Phase 32 publication catalogue additions.  Curated 2D topologies used when
    # RDKit is unavailable, with accurate valence, ring closure, and charges.
    "[O-][N+](=O)[O-]": _with_charges(
        _branched("NO3-", "N", ((("O", 90, 1, 2),), (("O", 210, 1, 1),), (("O", 330, 1, 1),))),
        {0: 1, 2: -1, 3: -1},
    ),
    "[O-]S(=O)(=O)[O-]": _with_charges(
        _branched("SO4^2-", "S", ((("O", 45, 1, 2),), (("O", 135, 1, 2),), (("O", 225, 1, 1),), (("O", 315, 1, 1),))),
        {3: -1, 4: -1},
    ),
    "[O-]Cl(=O)(=O)=O": _with_charges(
        _branched("ClO4-", "Cl", ((("O", 45, 1, 2),), (("O", 135, 1, 2),), (("O", 225, 1, 2),), (("O", 315, 1, 1),))),
        {4: -1},
    ),
    "[O-]Cl(=O)=O": _with_charges(
        _branched("ClO3-", "Cl", ((("O", 90, 1, 2),), (("O", 210, 1, 2),), (("O", 330, 1, 1),))),
        {3: -1},
    ),
    "ClO3-": _with_charges(
        _branched("ClO3-", "Cl", ((("O", 90, 1, 2),), (("O", 210, 1, 2),), (("O", 330, 1, 1),))),
        {3: -1},
    ),
    "[O-]C(=O)[O-]": _with_charges(
        _branched("CO3^2-", "C", ((("O", 90, 1, 2),), (("O", 210, 1, 1),), (("O", 330, 1, 1),))),
        {2: -1, 3: -1},
    ),
    "O=C(O)O": _graph(
        "H2CO3", ("O", "C", "O", "O", "H", "H"),
        [(0, 1.0), (0, 0), (-.866, -.5), (.866, -.5), (-1.52, -.12), (1.52, -.12)],
        [(0, 1, 2), (1, 2, 1), (1, 3, 1), (2, 4, 1), (3, 5, 1)],
    ),
    "OC(=O)O": _graph(
        "H2CO3", ("O", "C", "O", "O", "H", "H"),
        [(0, 1.0), (0, 0), (-.866, -.5), (.866, -.5), (-1.52, -.12), (1.52, -.12)],
        [(0, 1, 2), (1, 2, 1), (1, 3, 1), (2, 4, 1), (3, 5, 1)],
    ),
    "CC#N": _zigzag_chain("MeCN", ("C", "C", "N"), [1, 3], linear=True),
    "CS(=O)C": _branched("DMSO", "S", ((("O", 90, 1, 2),), _METHYL_LEFT, _METHYL_RIGHT)),
    "CN(C)C=O": _graph(
        "DMF", ("C", "N", "C", "C", "O"),
        [(-1.25, .62), (-.50, .05), (-1.25, -.55), (.48, .05), (.98, .88)],
        [(0, 1, 1), (1, 2, 1), (1, 3, 1), (3, 4, 2)],
    ),
    "C1CCOC1": _graph(
        "THF", ("C", "C", "C", "O", "C"),
        [(-.81, .26), (0, .85), (.81, .26), (.50, -.69), (-.50, -.69)],
        [(0, 1, 1), (1, 2, 1), (2, 3, 1), (3, 4, 1), (4, 0, 1)],
    ),
    "ClCCl": _zigzag_chain("CH2Cl2", ("Cl", "C", "Cl")),
    "Cc1ccccc1": _aromatic("toluene", "CCCCCC", "C"),
    "CCOC(=O)OCC": _carbonyl("DEC", (*_METHOXY_LEFT, ("C", 210, 1, 1)), (*_METHOXY_RIGHT, ("C", 330, 1, 1))),
    "LiPF6": _with_charges(
        _graph(
            "LiPF6", ("Li", "P", "F", "F", "F", "F", "F", "F"),
            [(-1.85, 0.0), (0.35, 0.0), *(_point((0.35, 0.0), a, 0.95) for a in range(0, 360, 60))],
            [(1, k, 1) for k in range(2, 8)],
        ),
        {0: 1, 1: -1},
    ),
    "[Li+].F[P-](F)(F)(F)(F)F": _with_charges(
        _graph(
            "LiPF6", ("Li", "P", "F", "F", "F", "F", "F", "F"),
            [(-1.85, 0.0), (0.35, 0.0), *(_point((0.35, 0.0), a, 0.95) for a in range(0, 360, 60))],
            [(1, k, 1) for k in range(2, 8)],
        ),
        {0: 1, 1: -1},
    ),
    "CO2-": _with_charges(_zigzag_chain("CO2-", ("O", "C", "O"), [2, 1]), {2: -1}),
    "[N]=O": _zigzag_chain("NO", ("N", "O"), [2], linear=True),
    "NH2OH": _zigzag_chain("hydroxylamine", ("N", "O")),
    "CC=O": _branched("acetaldehyde", "C", ((("O", 90, 1, 2),), _METHYL_LEFT, (("H", 330, 0.85, 1),))),
    "CH3CHO": _branched("acetaldehyde", "C", ((("O", 90, 1, 2),), _METHYL_LEFT, (("H", 330, 0.85, 1),))),
    "CH3COCH3": _carbonyl("acetone_alt", _METHYL_LEFT, _METHYL_RIGHT),
    "CH3CH2OH": _zigzag_chain("ethanol", ("C", "C", "O")),
    "CH3COOH": _carbonyl("acetic acid alt", _METHYL_LEFT, (("O", 330, 1, 1),)),
    "H2S": _zigzag_chain("H2S", ("H", "S", "H")),
    "SO2": _zigzag_chain("SO2", ("O", "S", "O"), [2, 2]),
    "O=S=O": _zigzag_chain("SO2", ("O", "S", "O"), [2, 2]),
}

# Non-SMILES chemical formula aliases kept for user convenience; never pass directly to RDKit.
_NON_SMILES_ALIASES = frozenset({
    "LiPF6", "ClO3-", "CO2-", "NH2OH", "CH3CHO", "CH3COCH3", "CH3CH2OH", "CH3COOH", "H2S", "SO2",
})


def has_rdkit() -> bool:
    """Return True only when RDKit's native ``rdkit.Chem`` extension actually imports."""
    try:
        from rdkit import Chem  # noqa: F401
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
        entry: Dict[str, Any] = {"symbol": sym, "xy": [float(xy[0]), float(xy[1])]}
        if "charge" in a and a["charge"] is not None:
            ch = a["charge"]
            if isinstance(ch, bool) or not isinstance(ch, int) or not -8 <= ch <= 8:
                raise ValueError(f"MOLECULE_INVALID atom[{idx}] charge must be an integer in [-8, 8]")
            if ch != 0:
                entry["charge"] = ch
        clean_atoms.append(entry)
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
        smi = next((k for k, v in _BUILTIN_SMILES.items() if v["name"] == smi), smi) if smi not in _BUILTIN_SMILES else smi
        exp_h = params.get("explicit_hydrogens")
        ref = _BUILTIN_SMILES.get(smi)
        curated_charge = ref is not None and any("charge" in atom for atom in ref["atoms"])
        use_curated = curated_charge or (smi in _NON_SMILES_ALIASES and ref is not None)
        if not use_curated and has_rdkit():
            try:
                graph = _from_rdkit_smiles(smi, explicit_hydrogens=exp_h if isinstance(exp_h, bool) else None)
            except (ValueError, ImportError, OSError):
                if ref is None:
                    raise
                graph = {
                    "atoms": [{**a, "xy": list(a["xy"])} for a in ref["atoms"]],
                    "bonds": [dict(b) for b in ref["bonds"]],
                    "source": "builtin_verified_smiles",
                }
        elif ref is not None:
            graph = {
                "atoms": [{**a, "xy": list(a["xy"])} for a in ref["atoms"]],
                "bonds": [dict(b) for b in ref["bonds"]],
                "source": "builtin_verified_smiles",
            }
        else:
            raise ValueError(
                f"MOLECULE_UNSUPPORTED SMILES '{smi}' requires RDKit (not installed) or explicit params.atoms/bonds; "
                f"builtin verified SMILES without RDKit: {sorted(_BUILTIN_SMILES.keys())}. "
                "Hint: install with `pip install \"sci-drawing-workflow[chemistry]\"` or `pip install rdkit`, "
                "or use atoms: [{symbol: C, xy: [0, 0]}] and bonds: []"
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
        norm_atoms.append({**a, "xy": [round(nx, 5), round(ny, 5)]})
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
