"""Show the short inline maths that models write, such as $2^{52.39}$, as HTML.

This covers powers, indices and common symbols. Anything else is left exactly as
written, because a wrong formula is worse than a raw one.
"""

import html
import re

_SYMBOLS = {
    "times": "×", "cdot": "·", "pm": "±", "mp": "∓", "div": "÷", "ast": "*",
    "approx": "≈", "sim": "~", "simeq": "≃", "equiv": "≡", "neq": "≠", "ne": "≠", "propto": "∝",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ll": "≪", "gg": "≫",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "mapsto": "↦",
    "infty": "∞", "partial": "∂", "nabla": "∇", "sum": "∑", "prod": "∏", "int": "∫",
    "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩",
    "forall": "∀", "exists": "∃", "oplus": "⊕", "otimes": "⊗", "circ": "∘", "ell": "ℓ",
    "ldots": "…", "dots": "…", "cdots": "⋯", "langle": "⟨", "rangle": "⟩", "mid": "|",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ",
    "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ",
    "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ",
    "Omega": "Ω", "quad": " ", "left": "", "right": "",
    **{name: name for name in ("log", "ln", "exp", "min", "max", "sin", "cos", "tan", "lim", "det", "gcd")},
}
_PLAIN_GROUPS = {"text", "mathrm", "mathbf", "mathit", "mathcal", "mathbb", "mathsf", "operatorname"}
_TOKEN = re.compile(r"\\[A-Za-z]+|\\.|[{}^_]|[^\\{}^_]")
_MAX_DEPTH = 8

# A dollar pair is maths only if it hugs its content and is not followed by a digit,
# so "from $5 to $10" stays money.
MATHS = re.compile(r"\\\((?P<paren>[^\n]{1,200}?)\\\)|(?<![\\$\w])\$(?=[^\s$])(?P<dollar>[^$\n]{1,200}?)(?<=[^\s\\])\$(?![\w$])")


class _Unknown(ValueError):
    pass


def maths_html(match: re.Match[str]) -> str:
    """Return escaped HTML for a MATHS match."""
    source = match["paren"] or match["dollar"]
    raw = html.escape(match[0], quote=True)
    # "$5 or 10$" is money too.
    if match["dollar"] and source[0].isdigit() and not re.search(r"[\\^_=]", source):
        return raw
    try:
        tokens = _TOKEN.findall(source)
        result = _sequence(tokens, 0)
        return raw if tokens else result
    except _Unknown:
        return raw


def _sequence(tokens: list[str], depth: int, closing: bool = False) -> str:
    parts = []
    while tokens:
        if tokens[0] == "}":
            if not closing:
                raise _Unknown
            tokens.pop(0)
            return "".join(parts)
        parts.append(_one(tokens, depth))
    if closing:
        raise _Unknown
    return "".join(parts)


def _one(tokens: list[str], depth: int) -> str:
    if not tokens or depth > _MAX_DEPTH:
        raise _Unknown
    token = tokens.pop(0)
    if token == "{":
        return _sequence(tokens, depth + 1, closing=True)
    if token in "^_":
        tag = "sup" if token == "^" else "sub"
        return f"<{tag}>{_one(tokens, depth + 1)}</{tag}>"
    if not token.startswith("\\"):
        return html.escape(token.replace("-", "−"), quote=True)
    name = token[1:]
    if name in _SYMBOLS:
        return _SYMBOLS[name]
    if name in _PLAIN_GROUPS:
        return _one(tokens, depth + 1)
    if name == "sqrt":
        return f"√({_one(tokens, depth + 1)})"
    if name in ("frac", "tfrac", "dfrac"):
        top, bottom = _one(tokens, depth + 1), _one(tokens, depth + 1)
        return f"({top})/({bottom})"
    if name in ",;: !":
        return "" if name == "!" else " "
    if name in "{}%$#&_|":
        return html.escape(name)
    raise _Unknown
