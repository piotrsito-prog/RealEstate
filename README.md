# RealEstate

Cykliczne wyszukiwanie ofert sprzedaży mieszkań (Warszawa), analiza opłacalności zakupu pod wynajem i raport najlepszych okazji.

Dokumentacja: [docs/index.md](docs/index.md) (specyfikacja w `docs/spec/`, wiki w `docs/knowledge/`).

## Szybki start

Wymagania: Python 3.14, [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run playwright install chromium       # przeglądarka (używana tylko przy blokadzie)
copy config.example.yaml config.yaml      # Linux: cp
copy .env.example .env                    # uzupełnij sekrety
uv run realestate config check
uv run realestate db upgrade
uv run realestate scan                    # skan sprzedaży wg profili
uv run realestate browser-login           # ręczne przejście testu portalu, gdy skan zgłosi blokadę
uv run realestate --help
```

Testy i lint:

```
uv run pytest
uv run ruff check .
uv run ruff format --check .
```
