"""Domyślne parametry kredytu zmieniane z WWW (WEB-22, CALC-04).

Zapis do bloku `loan:` pliku konfiguracji — tekstowo, żeby zachować komentarze i układ
pliku; po zapisie plik jest wczytywany kontrolnie (błąd → przywrócenie poprzedniej treści).
Przeliczenie wszystkich ofert uruchamia wywołujący (zadanie `recalc --all`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from realestate.config import AppConfig, ConfigError, Loan, load_config

KEYS = ("down_payment_pct", "interest_pct", "years", "commission_pct")


class LoanSettingsError(ValueError):
    pass


def _fmt(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def set_loan_block(text: str, values: dict[str, Any]) -> str:
    """Treść pliku z ustawionymi kluczami bloku `loan:` (brakujące klucze i blok — dopisane)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    start = next((i for i, x in enumerate(lines) if re.match(r"loan:\s*(#.*)?$", x.rstrip())), None)
    if start is None:
        body = "".join(f"  {k}: {_fmt(v)}{nl}" for k, v in values.items())
        sep = "" if not text or text.endswith(("\n", "\r")) else nl
        return f"{text}{sep}{nl}loan:{nl}{body}"
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][:1] in (" ", "\t")):
        end += 1
    block = lines[start + 1 : end]
    indent = "  "
    todo = dict(values)
    for i, line in enumerate(block):
        m = re.match(r"^(\s+)([A-Za-z_]+):([ \t]*)([^#\r\n]*?)([ \t]*#[^\r\n]*)?(\r?\n)?$", line)
        if not m:
            continue
        indent = m.group(1)
        key = m.group(2)
        if key in todo:
            comment = m.group(5) or ""
            block[i] = f"{m.group(1)}{key}:{m.group(3) or ' '}{_fmt(todo.pop(key))}{comment}"
            block[i] += m.group(6) or ""
    last = max((i for i, x in enumerate(block) if x.strip()), default=-1)
    extra = [f"{indent}{k}: {_fmt(v)}{nl}" for k, v in todo.items()]
    if extra and last >= 0 and not block[last].endswith(("\n", "\r")):
        block[last] += nl
    block[last + 1 : last + 1] = extra
    return "".join(lines[: start + 1] + block + lines[end:])


def save_loan_defaults(cfg: AppConfig, values: dict[str, Any]) -> Loan:
    """Zapisz domyślne `loan.*` (tylko klucze z `values`) i ustaw je w `cfg` w pamięci."""
    unknown = set(values) - set(KEYS)
    if unknown:
        raise LoanSettingsError(f"Nieznane parametry kredytu: {', '.join(sorted(unknown))}")
    try:
        new = Loan.model_validate(cfg.loan.model_dump() | values)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        raise LoanSettingsError(f"Niepoprawne parametry kredytu: {msg}") from e
    path: Path | None = cfg.config_file
    if path is None:
        raise LoanSettingsError("Brak pliku konfiguracji do zapisu")
    with path.open(encoding="utf-8", newline="") as f:
        old = f.read()
    new_values = {k: getattr(new, k) for k in KEYS if k in values}
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(set_loan_block(old, new_values))
    try:
        check = load_config(path)
    except ConfigError as e:
        with path.open("w", encoding="utf-8", newline="") as f:
            f.write(old)
        raise LoanSettingsError(f"Zapis przywrócony — konfiguracja niepoprawna: {e}") from e
    cfg.loan = check.loan
    return check.loan
