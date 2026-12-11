"""Формулы «как в тетради».

ИИ иногда пишет формулы в формате LaTeX: \\frac{3,6}{0,4}, \\sqrt{16}, 2 \\cdot 3. Ребёнок видит непонятное
«frac{3,6}{0,4}». Здесь такие записи переводятся в обычный школьный вид: 3,6/0,4, √16, 2 · 3.
"""
import re
from typing import Any, Dict

# \frac{a}{b}, \dfrac, \tfrac; и то же без «\» — его могли уже убрать раньше
_FRAC = re.compile(r"(?:\\|(?<![A-Za-z]))[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_SQRT = re.compile(r"(?:\\|(?<![A-Za-z]))sqrt\s*(?:\[([^\]]*)\])?\s*\{([^{}]*)\}")
_TEXT = re.compile(r"\\(?:text|mathrm|mathbf|textbf|operatorname|mbox)\s*\{([^{}]*)\}")
_POWER = re.compile(r"\^\{([^{}]*)\}")
_INDEX = re.compile(r"_\{([^{}]*)\}")
_SIMPLE = re.compile(r"[-−]?[\w,.^°√]+|\([^()]*\)")

_SYMBOLS = {
    "cdot": "·", "times": "×", "div": ":", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "pi": "π", "infty": "∞", "circ": "°", "degree": "°",
    "alpha": "α", "beta": "β", "gamma": "γ", "Delta": "Δ", "angle": "∠", "perp": "⊥", "parallel": "∥",
    "triangle": "△", "rightarrow": "→", "Rightarrow": "⇒", "to": "→",
}
_SYMBOL = re.compile(r"\\(" + "|".join(sorted(_SYMBOLS, key=len, reverse=True)) + r")(?![A-Za-z])")
_ROOTS = {"2": "√", "3": "∛", "4": "∜"}


def _group(part: str) -> str:
    """Числитель, знаменатель или подкоренное выражение: сложное — в скобки, чтобы не путать порядок действий."""
    part = part.strip()
    return part if _SIMPLE.fullmatch(part) else f"({part})"


def tidy_math(text: str) -> str:
    """Переводит LaTeX-формулы в обычную школьную запись. Текст без формул не меняется."""
    if not text or ("\\" not in text and "{" not in text):
        return text
    text = _TEXT.sub(r"\1", text)
    text = _SYMBOL.sub(lambda m: _SYMBOLS[m.group(1)], text)   # \pi → π, \cdot → · (до дробей: 3π/2, а не (3π)/2)
    for _ in range(10):                      # вложенные дроби, корни и степени: сначала самые внутренние
        before = text
        text = _FRAC.sub(lambda m: f"{_group(m.group(1))}/{_group(m.group(2))}", text)
        text = _SQRT.sub(lambda m: _ROOTS.get((m.group(1) or "2").strip(), f"{(m.group(1) or '').strip()}√")
                         + _group(m.group(2)), text)
        text = _POWER.sub(lambda m: "^" + _group(m.group(1)), text)   # x^{\frac{3}{2}} → x^(3/2)
        text = _INDEX.sub(lambda m: "_" + _group(m.group(1)), text)
        if text == before:
            break
    text = re.sub(r"\\(?:left|right)(?![A-Za-z])\s*", "", text)
    text = re.sub(r"\\[,;:! ]", " ", text)
    return text.replace("^°", "°")


def tidy_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """Вопрос или задание из банка: формулы в тексте, вариантах и ответе — в обычном виде (всё одинаково,
    чтобы ответ по-прежнему совпадал с вариантом)."""
    fixed = dict(item)
    for key in ("q", "text", "answer"):
        if isinstance(fixed.get(key), str):
            fixed[key] = tidy_math(fixed[key])
    if isinstance(fixed.get("options"), list):
        fixed["options"] = [tidy_math(o) if isinstance(o, str) else o for o in fixed["options"]]
    return fixed
