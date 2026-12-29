"""Build independent, validated constituent snapshots."""
import csv
import json
import re
import time
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from urllib.parse import quote
from itertools import combinations

import pandas as pd

OUT = Path("docs")
NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")
BASE = "https://en.wikipedia.org/wiki/"
FIELDS = ["observed_at", "effective_date", "event", "symbol", "name"]


def clean(value):
    return re.sub(r"\[[^\]]*\]", "", str(value)).strip()


def extract(table, low, high, market):
    headers = [clean(c[-1] if isinstance(c, tuple) else c).lower() for c in table]
    def column(pattern):
        return next(i for i, h in enumerate(headers) if re.search(pattern, h))
    ticker = column(r"ticker|symbol|^code$|stock code|^epic$|^ric$|^mnemo")
    company = column(r"company|security$|^name$|^constituent|^corporation|^stock name")
    if ticker == company:
        raise ValueError("ambiguous columns")
    rows = []
    for row in table.itertuples(index=False, name=None):
        s = clean(row[ticker]).upper().split(":")[-1].strip()
        n = clean(row[company])
        if not s and not n:
            continue
        if market in ("HK", "KR") and s.isdigit():
            s = s.zfill(5 if market == "HK" else 6)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.&_-]{0,23}", s) or not n or n[0] in "=+-@":
            raise ValueError(f"invalid symbol or name: {s!r}, {n!r}")
        rows.append(dict(symbol=s, name=n))
    if not low <= len(rows) <= high or len({x["symbol"] for x in rows}) != len(rows):
        raise ValueError("unexpected size or duplicate symbols")
    return sorted(rows, key=lambda x: x["symbol"])


def download(url, spec):
    import requests
    r = requests.get(url, timeout=30, headers={"User-Agent":
        "GlobalStockIndices/1.0 (https://github.com/bernhardbrugger/global-stock-indices/issues)"})
    r.raise_for_status()
    if spec["id"] == "nikkei225":
        from lxml import html
        items = []
        for li in html.fromstring(r.content.decode("utf8")).xpath("//li[not(.//li)]"):
            match = re.search(r"^(.+?)\s*\(TYO\s*:\s*([0-9]{3}[A-Z0-9])\)", clean(li.text_content()))
            if match:
                items.append(match.groups())
        return extract(pd.DataFrame(items, columns=["Company", "Symbol"]), 225, 225, "JP")
    tables = pd.read_html(StringIO(r.content.decode("utf-8")), flavor="lxml", displayed_only=False, keep_default_na=False)
    problems = []
    for table in tables:
        try:
            return extract(table, int(spec["min"]), int(spec["max"]), spec["market"])
        except (ValueError, StopIteration) as error:
            if len(table) >= 15 or "ticker" in str(table.columns).lower():
                problems.append((len(table), list(table)[:5], str(error)))
    raise ValueError(f"no valid table: {sorted(problems, key=lambda x: -x[0])[:5]}")


def changes(old, new):
    if not old:
        return []
    a, b = [{x["symbol"]: x["name"] for x in rows} for rows in (old, new)]
    if len(a.keys() ^ b.keys()) > max(4, len(a) * .30):
        raise ValueError("unusually large change; inspect source manually")
    return [dict(observed_at=NOW, effective_date="", event=event, symbol=s, name=source[s])
            for event, source, other in [("removed", a, b), ("added", b, a)]
            for s in sorted(source.keys() - other.keys())]


def read(path, default):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def export(folder, rows, events):
    folder.mkdir(exist_ok=True, parents=True)
    data = pd.DataFrame(rows)
    data.to_parquet(folder / "members.parquet", index=False)
    data.to_csv(folder / "members.csv", index=False)
    save(folder / "members.json", rows)
    (folder / "members.txt").write_text("".join(x["symbol"] + "\n" for x in rows), encoding="utf8")
    save(folder / "changes.json", events)
    pd.DataFrame(events, columns=FIELDS).to_csv(folder / "changes.csv", index=False)


def main():
    OUT.mkdir(exist_ok=True)
    status = read(OUT / "status.json", {})
    universe = {}
    failed = []
    with open("indices.csv", encoding="utf8") as file:
        specs = list(csv.DictReader(file))
    for spec in specs:
        key = spec["id"]
        folder = OUT / key
        old = read(folder / "members.json", [])
        url = BASE + quote(spec["page"], safe="%/")
        info = status.setdefault(key, {})
        info.update(source=url, checked=NOW, market=spec["market"])
        time.sleep(2)
        try:
            rows = download(url, spec)
            delta = changes(old, rows)
        except Exception as error:
            print(key, repr(error), flush=True)
            failed.append(key)
            rows = old
            info["state"] = "stale" if old else "unavailable"
        else:
            events = read(folder / "changes.json", []) + delta
            export(folder, rows, events)
            info.setdefault("since", NOW)
            info.update(state="ok", last_success=NOW)
        info["count"] = len(rows)
        for row in rows:
            identity = spec["market"] + ":" + row["symbol"]
            universe.setdefault(identity, dict(**row, market=spec["market"], indices=[]))["indices"].append(key)
    save(OUT / "status.json", status)
    save(OUT / "all-stocks.json", list(universe.values()))
    overlap = {}
    for stock in universe.values():
        for pair in combinations(sorted(stock["indices"]), 2):
            overlap.setdefault("/".join(pair), []).append(stock["symbol"])
    save(OUT / "index-overlap.json", overlap)
    (OUT / "catalog.js").write_text("const catalog=" + json.dumps(status) + ";\n", encoding="utf8")
    if failed:
        print("::warning::Review sources: " + ", ".join(failed))
    if not universe:
        raise SystemExit("No usable data")


if __name__ == "__main__":
    main()
