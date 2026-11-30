"""Клієнт Monobank personal API (https://api.monobank.ua/docs/).

Обмеження API: 1 запит на 60 секунд для statement/client-info,
інтервал виписки — не більше 31 доби + 1 година, до 500 транзакцій у відповіді.
"""
import time

import requests

API = "https://api.monobank.ua"
MAX_RANGE = 31 * 24 * 3600
RATE_LIMIT_SEC = 61

_last_call = 0.0


def _get(path, token):
    global _last_call
    wait = RATE_LIMIT_SEC - (time.time() - _last_call)
    if _last_call and wait > 0:
        print(f"  … чекаю {int(wait)} с (ліміт Monobank API: 1 запит/хв)")
        time.sleep(wait)
    for attempt in range(3):
        _last_call = time.time()
        r = requests.get(API + path, headers={"X-Token": token}, timeout=30)
        if r.status_code == 429:
            print("  429 Too Many Requests — чекаю 60 с")
            time.sleep(RATE_LIMIT_SEC)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Monobank API {r.status_code}: {r.text[:200]}")
        return r.json()
    raise RuntimeError("Monobank API: перевищено ліміт запитів")


def client_info(token):
    return _get("/personal/client-info", token)


def statement(token, account, date_from, date_to):
    """Транзакції рахунку за [date_from, date_to] (unix-секунди), з розбиттям
    на інтервали по 31 добі та пагінацією, якщо прийшло 500 записів."""
    result = []
    chunk_start = date_from
    while chunk_start < date_to:
        chunk_end = min(chunk_start + MAX_RANGE, date_to)
        to = chunk_end
        while True:
            items = _get(f"/personal/statement/{account}/{chunk_start}/{to}", token)
            result.extend(items)
            print(f"  отримано {len(items)} транзакцій "
                  f"({time.strftime('%d.%m', time.localtime(chunk_start))}–"
                  f"{time.strftime('%d.%m', time.localtime(to))})")
            if len(items) < 500:
                break
            to = min(t["time"] for t in items) - 1   # пагінація назад у часі
        chunk_start = chunk_end
    return result
