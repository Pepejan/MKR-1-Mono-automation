"""Mono AI Budget — категоризація витрат Monobank локальною LLM.

  python main.py fetch --days 90       завантажити виписку з Monobank API
  python main.py fetch --sample        завантажити демо-дані (без токена)
  python main.py categorize            категоризувати нові транзакції
  python main.py review                перевірити сумнівні (confidence < 0.6)
  python main.py report [--month 2026-11] [--public]
  python main.py label --n 150         створити вибірку для ручної розмітки
  python main.py eval                  порахувати accuracy (LLM vs MCC)
  python main.py stats                 статистика запусків
"""
import argparse
import csv
import json
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

import config
from storage import (CACHE_FILE, CORRECTIONS_FILE, RESULTS_FILE, RUNS_LOG, TX_FILE,
                     fmt_tx, load_json, log_run, merchant_key, save_json)


def cmd_fetch(args):
    t0 = time.time()
    if args.sample:
        src = config.BASE_DIR / "sample_data" / "transactions_sample.json"
        config.DATA_DIR.mkdir(exist_ok=True)
        shutil.copy(src, TX_FILE)
        print(f"Демо-дані скопійовано в {TX_FILE}")
        return
    import mono_api
    if not config.MONO_TOKEN:
        raise SystemExit("Немає MONO_TOKEN. Отримайте токен на https://api.monobank.ua/ "
                         "і впишіть у solution/.env (див. .env.example)")
    info = mono_api.client_info(config.MONO_TOKEN)
    accounts = [a for a in info["accounts"] if a["currencyCode"] == 980]
    if args.account:
        accounts = [a for a in info["accounts"] if a["id"] == args.account]
    # у деяких рахунків (ФОП, єПідтримка) maskedPan — порожній список
    print("Рахунки: " + ", ".join(f"{a['type']} {(a.get('maskedPan') or ['без картки'])[0]}"
                                  for a in accounts))
    txs = load_json(TX_FILE, {})
    before = len(txs)
    now = int(time.time())
    for acc in accounts:
        print(f"Рахунок {acc['type']}:")
        for tx in mono_api.statement(config.MONO_TOKEN, acc["id"], now - args.days * 86400, now):
            tx["account"] = acc["type"]
            txs[tx["id"]] = tx
    save_json(TX_FILE, txs)
    log_run(command="fetch", days=args.days, accounts=len(accounts),
            new=len(txs) - before, total=len(txs), seconds=round(time.time() - t0, 1))
    print(f"Нових транзакцій: {len(txs) - before}, усього: {len(txs)}")


def cmd_review(args):
    from llm import ALL_CATEGORIES
    txs, results = load_json(TX_FILE, {}), load_json(RESULTS_FILE, {})
    cache = load_json(CACHE_FILE, {})
    queue = [tid for tid, r in results.items()
             if r["confidence"] < config.LOW_CONFIDENCE or args.all]
    queue.sort(key=lambda t: txs[t]["time"], reverse=True)
    if not queue:
        print("Немає транзакцій для перевірки 🎉")
        return
    print("\n".join(f"{i:>2}. {c}" for i, c in enumerate(ALL_CATEGORIES, 1)))
    print(f"\n{len(queue)} транзакцій. Enter — погодитись, номер — змінити, s — пропустити, q — вийти\n")
    t0, accepted, changed = time.time(), 0, 0
    new_corr = []
    for tid in queue:
        tx, r = txs[tid], results[tid]
        extra = f"  [{tx['comment']}]" if tx.get("comment") else ""
        prompt = f"{fmt_tx(tx)}{extra}\n   AI: {r['category']} ({r['confidence']:.2f}) > "
        while True:
            ans = input(prompt).strip().lower()
            if ans in ("", "q", "s"):
                break
            if ans.isdigit() and 1 <= int(ans) <= len(ALL_CATEGORIES):
                allowed = config.INCOME_CATEGORIES if tx["amount"] > 0 else config.EXPENSE_CATEGORIES
                if ALL_CATEGORIES[int(ans) - 1] in allowed:
                    break
                prompt = "   Ця категорія не підходить (витрата ≠ надходження). Інший номер > "
                continue
            prompt = f"   Невірно. Enter, s, q або номер 1–{len(ALL_CATEGORIES)} > "
        if ans == "q":
            break
        if ans == "s":
            continue
        if ans.isdigit() and 1 <= int(ans) <= len(ALL_CATEGORIES):
            cat = ALL_CATEGORIES[int(ans) - 1]
            changed += 1
            new_corr.append((tx.get("description", ""), cat))
        else:
            cat = r["category"]
            accepted += 1
        results[tid] = {"category": cat, "confidence": 1.0, "source": "manual"}
        cache[merchant_key(tx)] = {"category": cat, "confidence": 1.0}
    if new_corr:
        exists = CORRECTIONS_FILE.exists()
        with CORRECTIONS_FILE.open("a", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            if not exists:
                w.writerow(["description", "category"])
            w.writerows(new_corr)
    save_json(RESULTS_FILE, results)
    save_json(CACHE_FILE, cache)
    log_run(command="review", reviewed=accepted + changed, accepted=accepted,
            changed=changed, seconds=round(time.time() - t0, 1))
    print(f"Погоджено: {accepted}, виправлено: {changed}. Виправлення збережено в {CORRECTIONS_FILE.name}")


def cmd_stats(args):
    if not RUNS_LOG.exists():
        raise SystemExit("Ще немає запусків.")
    runs = [json.loads(line) for line in RUNS_LOG.read_text(encoding="utf-8").splitlines() if line]
    by_cmd = {}
    for r in runs:
        by_cmd.setdefault(r["command"], []).append(r)
    print(f"Усього запусків: {len(runs)} ({runs[0]['ts']} — {runs[-1]['ts']})")
    for c, rs in by_cmd.items():
        secs = [r.get("seconds", 0) for r in rs]
        print(f"  {c:<11} {len(rs):>3} раз, середньо {sum(secs) / len(secs):.1f} с")
    cat = by_cmd.get("categorize", [])
    if cat:
        tot = {k: sum(r.get(k, 0) for r in cat) for k in ("llm", "cache", "correction", "fallback")}
        print(f"  Категоризовано: {tot} (llm — запит до моделі, cache — без моделі)")


def main():
    p = argparse.ArgumentParser(description="Mono AI Budget")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--days", type=int, default=31)
    f.add_argument("--account", help="id конкретного рахунку (за замовчуванням усі гривневі)")
    f.add_argument("--sample", action="store_true", help="демо-дані без токена")
    c = sub.add_parser("categorize")
    c.add_argument("--all", action="store_true", help="перекатегоризувати все наново")
    c.add_argument("--no-cache", action="store_true", help="не використовувати кеш мерчантів")
    c.add_argument("--retry-fallback", action="store_true", help="повторити транзакції з mcc-fallback")
    r = sub.add_parser("review")
    r.add_argument("--all", action="store_true", help="переглянути всі, а не лише сумнівні")
    rep = sub.add_parser("report")
    rep.add_argument("--month", help="YYYY-MM, за замовчуванням останній")
    rep.add_argument("--public", action="store_true", help="у evidence/, імена в переказах приховані")
    lb = sub.add_parser("label")
    lb.add_argument("--n", type=int, default=150)
    sub.add_parser("eval")
    sub.add_parser("stats")
    a = p.parse_args()

    if a.cmd == "fetch":
        cmd_fetch(a)
    elif a.cmd == "categorize":
        from categorize import run
        run(recategorize=a.all, use_cache=not a.no_cache, retry_fallback=a.retry_fallback)
    elif a.cmd == "review":
        cmd_review(a)
    elif a.cmd == "report":
        from report import build
        build(a.month, public=a.public)
    elif a.cmd == "label":
        from evaluate import make_labels
        make_labels(a.n)
    elif a.cmd == "eval":
        from evaluate import evaluate
        evaluate()
    elif a.cmd == "stats":
        cmd_stats(a)


if __name__ == "__main__":
    main()
