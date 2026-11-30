"""Конвеєр категоризації: виправлення користувача → кеш мерчантів → LLM."""
import time

from config import BATCH_SIZE, LOW_CONFIDENCE, OLLAMA_MODEL, EXPENSE_CATEGORIES, INCOME_CATEGORIES
from llm import categorize_batch, check_ollama
from mcc_rules import mcc_category
from storage import (CACHE_FILE, RESULTS_FILE, TX_FILE, load_corrections, load_json,
                     log_run, merchant_key, save_json)


VAGUE_MCC = {"Інше", "Перекази людям", "Перекази від людей", "Інше надходження"}


def _allowed(tx, cat):
    return cat in (INCOME_CATEGORIES if tx["amount"] > 0 else EXPENSE_CATEGORIES)


def run(recategorize=False, use_cache=True, retry_fallback=False):
    txs = load_json(TX_FILE, {})
    results = {} if recategorize else load_json(RESULTS_FILE, {})
    cache = load_json(CACHE_FILE, {}) if use_cache else {}
    if retry_fallback:   # повторити лише ті, де LLM не дала валідної відповіді
        bad = [tid for tid, r in results.items() if r["source"] == "mcc-fallback"]
        for tid in bad:
            results.pop(tid)
            cache.pop(merchant_key(txs[tid]), None)
        print(f"Повторна категоризація {len(bad)} транзакцій з fallback")
    corrections = load_corrections()
    t0 = time.time()
    counts = {"correction": 0, "cache": 0, "llm": 0, "fallback": 0}

    todo = []
    for tid, tx in txs.items():
        desc = tx.get("description", "").strip().lower()
        if desc in corrections and _allowed(tx, corrections[desc]):
            results[tid] = {"category": corrections[desc], "confidence": 1.0, "source": "correction"}
            counts["correction"] += 1
        elif tid in results:
            continue
        elif merchant_key(tx) in cache:
            c = cache[merchant_key(tx)]
            results[tid] = {**c, "source": "cache"}
            counts["cache"] += 1
        else:
            todo.append(tid)

    # Унікальні мерчанти — щоб не питати модель про 30 однакових «Сільпо»
    groups = {}
    for tid in todo:
        groups.setdefault(merchant_key(txs[tid]), []).append(tid)
    reps = [ids[0] for ids in groups.values()]

    llm_stats = {"calls": 0, "seconds": 0.0, "prompt_tokens": 0, "output_tokens": 0}
    if reps:
        check_ollama()
        examples = list(corrections.items())[:15]
        print(f"LLM ({OLLAMA_MODEL}): {len(todo)} нових транзакцій, "
              f"{len(reps)} унікальних мерчантів, пачками по {BATCH_SIZE}")
        for start in range(0, len(reps), BATCH_SIZE):
            batch_ids = reps[start:start + BATCH_SIZE]
            batch = [txs[t] for t in batch_ids]
            hints = [mcc_category(t) for t in batch]
            try:
                answers, st = categorize_batch(batch, hints, examples)
            except Exception as e:  # мережа / невалідний JSON — не валимо весь прогін
                print(f"  ! помилка LLM: {e}; використовую MCC-категорію")
                answers, st = {}, {"seconds": 0, "prompt_tokens": 0, "output_tokens": 0}
            llm_stats["calls"] += 1
            for k in ("seconds", "prompt_tokens", "output_tokens"):
                llm_stats[k] += st[k]
            for j, tid in enumerate(batch_ids):
                tx = txs[tid]
                cat, conf = answers.get(j, (None, 0.0))
                if cat and _allowed(tx, cat):
                    # Самооцінка маленької моделі майже завжди 0.9+, тому додатковий сигнал:
                    # LLM не згодна з конкретною MCC-категорією → на ручну перевірку.
                    if cat != hints[j] and hints[j] not in VAGUE_MCC:
                        conf = min(conf, 0.5)
                    res = {"category": cat, "confidence": round(conf, 2), "source": "llm"}
                    counts["llm"] += 1
                else:   # модель пропустила рядок або сплутала витрату з доходом
                    res = {"category": hints[j], "confidence": 0.3, "source": "mcc-fallback"}
                    counts["fallback"] += 1
                cache[merchant_key(tx)] = {"category": res["category"], "confidence": res["confidence"]}
                for same in groups[merchant_key(tx)]:
                    results[same] = res
            done = min(start + BATCH_SIZE, len(reps))
            if done % 10 == 0 or done == len(reps):
                print(f"  {done}/{len(reps)} мерчантів ({llm_stats['seconds']:.0f} с LLM)")

    save_json(RESULTS_FILE, results)
    save_json(CACHE_FILE, cache)
    low = sum(1 for r in results.values() if r["confidence"] < LOW_CONFIDENCE)
    elapsed = round(time.time() - t0, 1)
    log_run(command="categorize", model=OLLAMA_MODEL, transactions=len(txs), new=len(todo),
            unique_merchants=len(reps), **counts, low_confidence=low, seconds=elapsed,
            llm_calls=llm_stats["calls"], llm_seconds=round(llm_stats["seconds"], 1),
            prompt_tokens=llm_stats["prompt_tokens"], output_tokens=llm_stats["output_tokens"])
    print(f"Готово за {elapsed} с: {counts}. Потребують перевірки (confidence < {LOW_CONFIDENCE}): {low}")
    return results
