import csv
import json
import re
import time

from config import DATA_DIR, EVIDENCE_DIR

TX_FILE = DATA_DIR / "transactions.json"        # id -> транзакція з API
RESULTS_FILE = DATA_DIR / "categorized.json"    # id -> {category, confidence, source}
CACHE_FILE = DATA_DIR / "llm_cache.json"        # ключ мерчанта -> {category, confidence}
CORRECTIONS_FILE = DATA_DIR / "corrections.csv" # ваші ручні виправлення
LABELS_FILE = DATA_DIR / "labels.csv"           # ручна розмітка для оцінки точності
RUNS_LOG = EVIDENCE_DIR / "runs.jsonl"          # історія запусків (доказ використання)


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def merchant_key(tx):
    """Нормалізований ключ: «SILPO 1234 Kyiv» і «SILPO 5678 Kyiv» — один мерчант."""
    desc = re.sub(r"\d+", "#", tx.get("description", "").lower())
    desc = re.sub(r"\s+", " ", desc).strip()
    sign = "+" if tx["amount"] > 0 else "-"
    return f"{sign}|{tx.get('mcc', 0)}|{desc}"


def load_corrections():
    """corrections.csv: description;category — точний збіг опису має пріоритет над AI."""
    out = {}
    if CORRECTIONS_FILE.exists():
        with CORRECTIONS_FILE.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row.get("description") and row.get("category"):
                    out[row["description"].strip().lower()] = row["category"].strip()
    return out


def log_run(**fields):
    RUNS_LOG.parent.mkdir(parents=True, exist_ok=True)
    fields = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **fields}
    with RUNS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(fields, ensure_ascii=False) + "\n")


def fmt_tx(tx):
    when = time.strftime("%d.%m.%Y %H:%M", time.localtime(tx["time"]))
    return f"{when}  {tx['amount'] / 100:>10.2f} ₴  {tx.get('description', '')}"
