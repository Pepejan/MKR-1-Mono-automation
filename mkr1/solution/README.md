# Mono AI Budget

Категоризує транзакції Monobank локальною LLM (Ollama) і будує місячний звіт витрат.
Банківські дані не залишають комп'ютер.

## Встановлення

1. Python 3.10+, потім `pip install -r requirements.txt`
2. [Ollama](https://ollama.com), потім `ollama pull qwen3:4b`
3. (для реальних даних) токен з https://api.monobank.ua/: `copy .env.example .env` і впишіть `MONO_TOKEN`

## Швидкий запуск без токена (демо-дані)

```
python main.py fetch --sample
python main.py categorize
python main.py report
```

Звіт з'явиться в `data/reports/report_YYYY-MM.md` разом із графіком.

## Робочий цикл з реальними даними

| Команда | Що робить |
|---|---|
| `python main.py fetch --days 90` | завантажує виписку (API дозволяє 1 запит/хв, тому повільно) |
| `python main.py categorize` | категоризує нові транзакції: виправлення → кеш → LLM |
| `python main.py review` | інтерактивна перевірка сумнівних; виправлення запам'ятовуються |
| `python main.py report --month 2026-11` | звіт за місяць (`--public` пише в `../evidence/` і ховає імена) |
| `python main.py label --n 150` | вибірка для ручної розмітки → `data/labels.csv` |
| `python main.py eval` | accuracy LLM проти baseline за MCC → `../evidence/eval_*.md` |
| `python main.py stats` | статистика запусків з `../evidence/runs.jsonl` |

## Короткі команди (Windows)

`mono.bat` запускає `main.py` з віртуального середовища `.venv`: `mono categorize`, `mono report --public`, `mono stats`.
`demo.bat` проганяє сценарій демонстрації: `categorize` → `report --public` з відкриттям графіка → `stats`.
У PowerShell пишіть `.\mono stats`, `.\demo`.

Інша модель: `set OLLAMA_MODEL=qwen2.5:7b` (точніше, але повільніше на 4 ГБ VRAM).
Свої правила для моделі задаються в `USER_CONTEXT` у `config.py`.
