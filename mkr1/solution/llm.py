"""Категоризація пачки транзакцій локальною моделлю через Ollama.

Використовуються structured outputs (JSON Schema з enum категорій), тож модель
фізично не може повернути категорію поза списком.
"""
import json
import time

import requests

from config import (EXPENSE_CATEGORIES, INCOME_CATEGORIES, OLLAMA_MODEL,
                    OLLAMA_URL, USER_CONTEXT)

ALL_CATEGORIES = list(dict.fromkeys(EXPENSE_CATEGORIES + INCOME_CATEGORIES))

SYSTEM_PROMPT = f"""Ти категоризуєш банківські транзакції Monobank користувача з України.
Для кожної транзакції обери рівно одну категорію.

Витрати (сума < 0) — тільки з цього списку:
{chr(10).join('- ' + c for c in EXPENSE_CATEGORIES)}

Надходження (сума > 0) — тільки з цього списку:
{chr(10).join('- ' + c for c in INCOME_CATEGORIES)}

Підказки:
- MCC-код і «категорія за MCC» — лише підказка, вона часто помилкова для переказів (MCC 4829),
  маркетплейсів і супермаркетів, що продають усе підряд. Орієнтуйся передусім на опис і коментар.
- confidence — число від 0 до 1: наскільки ти впевнений. Якщо опис нічого не говорить
  (ім'я людини без коментаря, незрозуміла абревіатура) — став confidence нижче 0.6.

Особисті правила користувача (мають найвищий пріоритет):
{USER_CONTEXT}
"""

def make_schema(categories):
    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "i": {"type": "integer"},
                        "category": {"type": "string", "enum": categories},
                        "confidence": {"type": "number"},
                    },
                    "required": ["i", "category", "confidence"],
                },
            }
        },
        "required": ["items"],
    }


def _schema_for(txs):
    """Якщо всі транзакції одного знаку — дозволяємо лише відповідні категорії.
    Без цього 4B-модель на «Від: Ім'я» (+) відповідала «Перекази людям» (витрата)."""
    if all(t["amount"] > 0 for t in txs):
        return make_schema(INCOME_CATEGORIES)
    if all(t["amount"] < 0 for t in txs):
        return make_schema(EXPENSE_CATEGORIES)
    return make_schema(ALL_CATEGORIES)


def _describe(i, tx, mcc_hint):
    parts = [f"#{i}", f"сума {tx['amount'] / 100:.2f} UAH", f"опис: «{tx.get('description', '')}»",
             f"MCC {tx.get('mcc', 0)} (категорія за MCC: {mcc_hint})"]
    if tx.get("comment"):
        parts.append(f"коментар: «{tx['comment']}»")
    if tx.get("counterName"):
        parts.append(f"отримувач: «{tx['counterName']}»")
    return "; ".join(parts)


def categorize_batch(txs, mcc_hints, examples):
    """txs: список транзакцій; examples: [(description, category)] з виправлень.
    Повертає (dict index -> (category, confidence), stats)."""
    user = ""
    if examples:
        user += "Приклади правильної категоризації від користувача:\n"
        user += "\n".join(f"- «{d}» → {c}" for d, c in examples) + "\n\n"
    user += "Транзакції:\n" + "\n".join(
        _describe(i, tx, h) for i, (tx, h) in enumerate(zip(txs, mcc_hints), 1))

    t0 = time.time()
    r = requests.post(f"{OLLAMA_URL}/api/chat", timeout=600, json={
        "model": OLLAMA_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": user}],
        "format": _schema_for(txs),
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_ctx": 8192},
    })
    r.raise_for_status()
    body = r.json()
    data = json.loads(body["message"]["content"])
    out = {}
    for it in data.get("items", []):
        idx = it.get("i")
        if isinstance(idx, int) and 1 <= idx <= len(txs):
            conf = max(0.0, min(1.0, float(it.get("confidence", 0.5))))
            out[idx - 1] = (it["category"], conf)
    stats = {"seconds": round(time.time() - t0, 2),
             "prompt_tokens": body.get("prompt_eval_count", 0),
             "output_tokens": body.get("eval_count", 0)}
    return out, stats


def check_ollama():
    try:
        tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5).json()
    except requests.RequestException:
        raise SystemExit(f"Ollama не відповідає на {OLLAMA_URL}. Запустіть Ollama і повторіть.")
    names = [m["name"] for m in tags.get("models", [])]
    if OLLAMA_MODEL not in names:
        raise SystemExit(f"Модель {OLLAMA_MODEL} не знайдена. Виконайте: ollama pull {OLLAMA_MODEL}")
