---
type: concept
title: Koszty zakupu i podatki od najmu
updated: 2026-12-14
---

# Koszty zakupu i podatki

Wartości liczbowe są w konfiguracji ([config.md](../spec/config.md)); tu — znaczenie i założenia.

- **PCC 2 %** — podatek od czynności cywilnoprawnych przy zakupie na **rynku wtórnym**. Na rynku pierwotnym cena zawiera VAT, PCC nie występuje. (Istnieje zwolnienie z PCC dla pierwszego mieszkania — nie dotyczy zakupu inwestycyjnego, nie modelujemy.)
- **Notariusz i opłaty sądowe** — taksa notarialna + VAT, wpis do księgi wieczystej, wypisy; przybliżone jako 1,5 % ceny.
- **Pośrednik** — prowizja kupującego; domyślnie 1,5 % + 23 % VAT = 1,845 %, gdy ogłoszenie jest przez pośrednika, a prowizja nie jest podana. Oferta bezpośrednia = 0.
- **Remont** — stawka za m² wg stanu: pełny / częściowy / do zamieszkania / stan deweloperski (wykończenie). Wartości orientacyjne dla Warszawy, koniec 2026.
- **Umeblowanie** — tylko gdy mieszkanie nieumeblowane (ustala LLM).
- **Ryczałt od przychodów ewidencjonowanych z najmu** — 8,5 % do 100 000 zł przychodu rocznie, 12,5 % od nadwyżki. Model używa jednej stawki konfigurowalnej (dla jednego mieszkania próg nie jest osiągany). Ryczałt nie pozwala odliczać kosztów ani odsetek kredytu.
- **Czynsz administracyjny i media** — w Warszawie zwykle płaci najemca ponad cenę najmu; nie obniżają przychodu. Uproszczenie: w czasie pustostanu czynsz płaci właściciel — pomijamy.
- **Pustostan** — domyślnie 1 tydzień w roku.
