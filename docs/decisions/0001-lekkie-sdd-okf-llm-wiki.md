---
type: decision
id: "0001"
title: Lekkie SDD, dokumentacja w układzie OKF prowadzona jako LLM wiki
date: 2026-12-14
status: accepted
---

# 0001 — Lekkie SDD + OKF + LLM wiki

**Kontekst.** Jedna osoba buduje aplikację z Claude Code, etapami. Wiedza ustalana w trakcie (zachowanie portali, RCN, decyzje) ginie między sesjami.

**Decyzja.**
- Specyfikacja z ID wymagań w `docs/spec/` jako jedyne źródło prawdy; plan każdego kroku z trybu planowania w `docs/plans/`; bez frameworków SDD (Spec Kit itp.).
- `docs/` w układzie Open Knowledge Format (Markdown + YAML `type`), bez zależności od narzędzi Google.
- Proces LLM wiki: Claude Code na koniec każdego kroku aktualizuje `knowledge/` (w tym architekturę i stos technologiczny), `sources/`, `decisions/`, `log.md`.

**Alternatywy.** Jeden plik `SPEC.md` (pierwotny pomysł) — odrzucony: zbyt duży dla kontekstu LLM. Pełny framework SDD — nadmiarowy dla jednej osoby.

**Konsekwencje.** Każdy krok kończy się aktualizacją dokumentacji (DEV-03).
