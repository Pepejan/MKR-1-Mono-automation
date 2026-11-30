"""Місячний звіт: витрати за категоріями, топ мерчантів, порівняння з минулим місяцем."""
import time
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from config import DATA_DIR, EVIDENCE_DIR, LOW_CONFIDENCE, NOT_SPENDING
from storage import RESULTS_FILE, TX_FILE, fmt_tx, load_json, log_run

PRIVATE_CATS = {"Перекази людям", "Перекази від людей"}


def mask(tx, category):
    """Для публічних доказів: не показуємо імена людей у переказах і ФОП-мерчантах."""
    desc = tx.get("description", "")
    if category in PRIVATE_CATS or tx.get("mcc") in (4829, 6012):
        return f"[переказ: {category}]"
    if desc.upper().startswith(("FOP", "ФОП")):
        return f"[ФОП: {category}]"
    return desc


def _month(tx):
    return time.strftime("%Y-%m", time.localtime(tx["time"]))


def _prev(month):
    y, m = map(int, month.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def _totals(txs, results, month):
    spend, income = defaultdict(int), defaultdict(int)
    for tid, tx in txs.items():
        if _month(tx) != month or tid not in results:
            continue
        cat = results[tid]["category"]
        if cat in NOT_SPENDING:
            continue
        (spend if tx["amount"] < 0 else income)[cat] += abs(tx["amount"])
    return spend, income


def build(month=None, public=False):
    t0 = time.time()
    txs = load_json(TX_FILE, {})
    results = load_json(RESULTS_FILE, {})
    if not txs:
        raise SystemExit("Немає транзакцій. Спершу: python main.py fetch")
    month = month or max(_month(t) for t in txs.values())
    spend, income = _totals(txs, results, month)
    prev_spend, _ = _totals(txs, results, _prev(month))
    total, prev_total = sum(spend.values()), sum(prev_spend.values())

    out_dir = (EVIDENCE_DIR / "reports") if public else (DATA_DIR / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    chart = out_dir / f"chart_{month}.png"
    _chart(spend, month, chart)

    L = [f"# Витрати за {month}", "",
         f"**Витрачено:** {total / 100:,.0f} ₴ · **Надійшло:** {sum(income.values()) / 100:,.0f} ₴"]
    if prev_total:
        diff = (total - prev_total) / prev_total * 100
        L.append(f"**Порівняно з {_prev(month)}:** {diff:+.0f}% ({prev_total / 100:,.0f} ₴)")
    L += ["", f"![chart]({chart.name})", "",
          "| Категорія | Сума, ₴ | Частка | Мин. місяць, ₴ | Зміна |", "|---|---:|---:|---:|---:|"]
    for cat, amt in sorted(spend.items(), key=lambda x: -x[1]):
        p = prev_spend.get(cat, 0)
        ch = f"{(amt - p) / p * 100:+.0f}%" if p else "нове"
        L.append(f"| {cat} | {amt / 100:,.0f} | {amt / total * 100:.1f}% | {p / 100:,.0f} | {ch} |")

    merchants = defaultdict(int)
    for tid, tx in txs.items():
        cat = results.get(tid, {}).get("category")
        if _month(tx) == month and tx["amount"] < 0 and cat not in PRIVATE_CATS | NOT_SPENDING:
            name = mask(tx, cat) if public else tx.get("description", "?")
            merchants[name] += -tx["amount"]
    L += ["", "## Топ-10 мерчантів", "", "| Мерчант | Сума, ₴ |", "|---|---:|"]
    L += [f"| {m} | {a / 100:,.0f} |" for m, a in sorted(merchants.items(), key=lambda x: -x[1])[:10]]

    low = [(tid, tx) for tid, tx in txs.items()
           if _month(tx) == month and results.get(tid, {}).get("confidence", 0) < LOW_CONFIDENCE]
    L += ["", f"## Потребують перевірки ({len(low)})", ""]
    for tid, tx in sorted(low, key=lambda x: x[1]["time"]):
        r = results.get(tid, {})
        desc = mask(tx, r.get("category")) if public else tx.get("description", "")
        L.append(f"- `{fmt_tx({**tx, 'description': desc})}` → {r.get('category')} "
                 f"({r.get('confidence', 0):.2f})")
    if low:
        L.append("\nВиправити: `python main.py review`")

    path = out_dir / f"report_{month}.md"
    path.write_text("\n".join(L), encoding="utf-8")
    log_run(command="report", month=month, total_uah=round(total / 100), public=public,
            seconds=round(time.time() - t0, 2))
    print(f"Звіт: {path}")
    return path


def _chart(spend, month, path: Path):
    items = sorted(spend.items(), key=lambda x: x[1])
    if not items:
        return
    fig, ax = plt.subplots(figsize=(8, 0.4 * len(items) + 1))
    ax.barh([c for c, _ in items], [a / 100 for _, a in items], color="#4C72B0")
    for i, (_, a) in enumerate(items):
        ax.text(a / 100, i, f" {a / 100:,.0f}", va="center", fontsize=8)
    ax.set_title(f"Витрати за категоріями, {month} (₴)")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
