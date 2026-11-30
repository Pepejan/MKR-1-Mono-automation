"""Оцінка якості: ручна розмітка → accuracy LLM vs baseline за MCC."""
import csv
import random
import time
from collections import Counter

from config import EVIDENCE_DIR, EXPENSE_CATEGORIES, INCOME_CATEGORIES, LOW_CONFIDENCE, OLLAMA_MODEL
from mcc_rules import mcc_category
from report import mask
from storage import LABELS_FILE, RESULTS_FILE, TX_FILE, load_json, log_run

ALL = list(dict.fromkeys(EXPENSE_CATEGORIES + INCOME_CATEGORIES))


def make_labels(n=150, seed=42):
    """Створює labels.csv з випадковою вибіркою. Колонку true_category заповнюєте ВИ
    (назвою або номером категорії) — AI-відповідь навмисно не показується, щоб не впливати."""
    txs = load_json(TX_FILE, {})
    if LABELS_FILE.exists():
        raise SystemExit(f"{LABELS_FILE} вже існує — видаліть його, якщо хочете нову вибірку.")
    ids = sorted(txs)
    random.Random(seed).shuffle(ids)
    with LABELS_FILE.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["id", "date", "amount", "description", "comment", "mcc", "true_category"])
        for tid in ids[:n]:
            tx = txs[tid]
            w.writerow([tid, time.strftime("%d.%m.%Y", time.localtime(tx["time"])),
                        f"{tx['amount'] / 100:.2f}", tx.get("description", ""),
                        tx.get("comment", ""), tx.get("mcc", 0), ""])
    legend = LABELS_FILE.with_name("categories_legend.txt")
    legend.write_text("\n".join(f"{i}. {c}" for i, c in enumerate(ALL, 1)), encoding="utf-8")
    print(f"Створено {LABELS_FILE} ({min(n, len(ids))} рядків).\n"
          f"Відкрийте в Excel і заповніть true_category (можна номером з {legend.name}).")


def _parse(label):
    label = label.strip()
    if label.isdigit() and 1 <= int(label) <= len(ALL):
        return ALL[int(label) - 1]
    return label if label in ALL else None


def evaluate():
    txs, results = load_json(TX_FILE, {}), load_json(RESULTS_FILE, {})
    rows = []
    with LABELS_FILE.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            true = _parse(r.get("true_category", ""))
            if true and r["id"] in txs and r["id"] in results:
                tx = txs[r["id"]]
                rows.append((tx, true, results[r["id"]], mcc_category(tx)))
    if not rows:
        raise SystemExit("У labels.csv немає заповнених true_category.")

    n = len(rows)
    ai_ok = sum(res["category"] == t for _, t, res, _ in rows)
    mcc_ok = sum(m == t for _, t, _, m in rows)
    hi = [(t, res) for _, t, res, _ in rows if res["confidence"] >= LOW_CONFIDENCE]
    lo = [(t, res) for _, t, res, _ in rows if res["confidence"] < LOW_CONFIDENCE]
    acc = lambda xs: sum(r["category"] == t for t, r in xs) / len(xs) * 100 if xs else 0
    errors = Counter((t, res["category"]) for _, t, res, _ in rows if res["category"] != t)

    L = [f"# Оцінка якості категоризації ({time.strftime('%Y-%m-%d')})", "",
         f"Модель: `{OLLAMA_MODEL}` · розмічено вручну: **{n}** транзакцій", "",
         "| Метод | Правильно | Accuracy |", "|---|---:|---:|",
         f"| Baseline: лише MCC-код | {mcc_ok}/{n} | {mcc_ok / n * 100:.1f}% |",
         f"| LLM + кеш + виправлення | {ai_ok}/{n} | **{ai_ok / n * 100:.1f}%** |", "",
         f"Впевнені відповіді (confidence ≥ {LOW_CONFIDENCE}): {len(hi)} шт, accuracy {acc(hi):.1f}%  ",
         f"Позначені «перевір» (< {LOW_CONFIDENCE}): {len(lo)} шт, accuracy {acc(lo):.1f}%", "",
         "## Найчастіші помилки", "", "| Правильно | AI відповів | Разів |", "|---|---|---:|"]
    L += [f"| {t} | {p} | {c} |" for (t, p), c in errors.most_common(10)]
    L += ["", "## Приклади помилок", ""]
    shown = 0
    for tx, t, res, m in rows:
        if res["category"] != t and shown < 15:
            L.append(f"- «{mask(tx, t)}» ({tx['amount'] / 100:.2f} ₴, MCC {tx.get('mcc')}): "
                     f"AI → {res['category']} ({res['confidence']:.2f}), правильно → {t}, MCC → {m}")
            shown += 1

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    path = EVIDENCE_DIR / f"eval_{time.strftime('%Y-%m-%d')}.md"
    path.write_text("\n".join(L), encoding="utf-8")
    log_run(command="eval", model=OLLAMA_MODEL, labeled=n,
            accuracy_llm=round(ai_ok / n * 100, 1), accuracy_mcc=round(mcc_ok / n * 100, 1))
    print("\n".join(L[:10]))
    print(f"\nПовний звіт: {path}")
