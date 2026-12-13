"""
Kas 5 min. tikrina Rato padelio areną ir praneša apie naujai atsiradusį
bent 1 val. laiką (pradžia 17:00-18:30). Nieko nerezervuoja ir neperka.

Įdiegimas (vieną kartą):
    pip install playwright beautifulsoup4
    playwright install chromium
Paleidimas:
    python rato_tikrinimas.py
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

# --- NUSTATYMAI ---
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")      # GitHub Secrets
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")  # GitHub Secrets
STARTS = ["17:00", "17:30", "18:00", "18:30"]  # galimos 1 val. žaidimo pradžios
DAYS_AHEAD = 14         # kiek dienų į priekį tikrinti
INTERVAL = 300          # sekundės

URL = "https://savitarna.ratopadelioarena.lt/reservation/short"
STATE = Path(__file__).with_name("rato_matyti.json")
WEEKDAYS = ["Pr", "An", "Tr", "Kt", "Pn", "Št", "Sk"]


def plus30(t):
    return (datetime.strptime(t, "%H:%M") + timedelta(minutes=30)).strftime("%H:%M")


def parse(html):
    """Grąžina {kortas: {laisvų arba parduodamų pusvalandžių pradžios}}."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.rbt-table")
    if table is None:
        raise RuntimeError("nerasta užimtumo lentelė")
    courts = {}
    for row in table.select("tbody tr"):
        name = row.select_one("td.rbt-sticky-col").get_text(strip=True)
        free = courts.setdefault(name, set())
        for link in row.select("a[data-time]"):
            empty = "booking-slot-available" in link.parent.get("class", [])
            resale = link.get("data-perparduodamas", "") not in ("", "0")
            if empty or resale:
                free.add(link["data-time"])
    return courts


def windows(day, courts):
    now = datetime.now()
    for court, free in courts.items():
        for start in STARTS:
            if datetime.fromisoformat(f"{day}T{start}") <= now:
                continue
            if start in free and plus30(start) in free:
                yield f"{day}|{court}|{start}"


def message(keys):
    grouped = {}
    for key in sorted(keys):
        day, court, start = key.split("|")
        ranges = grouped.setdefault((day, court), [])
        end = plus30(plus30(start))
        if ranges and start <= ranges[-1][1]:
            ranges[-1][1] = end
        else:
            ranges.append([start, end])
    lines = ["Rato arenoje atsirado laikų:"]
    for (day, court), ranges in grouped.items():
        weekday = WEEKDAYS[date.fromisoformat(day).weekday()]
        times = ", ".join(f"{a}-{b}" for a, b in ranges)
        lines.append(f"{day} ({weekday}) {court}: {times}")
    lines.append(URL)
    return "\n".join(lines)


def notify(text):
    print(text)
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT_ID):
        return
    data = urllib.parse.urlencode({"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000]}).encode()
    urllib.request.urlopen(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", data, timeout=30
    )


def check(browser, seen):
    context = browser.new_context()  # kiekvieną kartą nauja svečio sesija
    try:
        page = context.new_page()
        page.goto(URL)
        page.get_by_text("Be registracijos", exact=True).first.click()
        page.wait_for_load_state("networkidle")

        current = set()
        for offset in range(DAYS_AHEAD):
            day = (date.today() + timedelta(days=offset)).isoformat()
            page.goto(f"{URL}?iPlaceId=1&sDate={day}")
            # jei sistema parodytų kitą datą, geriau klaida nei klaidingas pranešimas
            shown = page.locator("#datetimepicker12").get_attribute("data-date", timeout=15000)
            if shown != day:
                print(f"{day}: sistema šios dienos nerodo, praleidžiu")
                continue
            current.update(windows(day, parse(page.content())))
            time.sleep(1)
    finally:
        context.close()

    new = current - seen
    if new:
        notify(message(new))
    return current


def main():
    from playwright.sync_api import sync_playwright

    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        while True:
            try:
                seen = check(browser, seen)
                STATE.write_text(json.dumps(sorted(seen)))
                print(f"{datetime.now():%H:%M} patikrinta, tinkamų variantų: {len(seen)}")
            except Exception as error:
                print(f"{datetime.now():%H:%M} klaida: {error}")
                if os.environ.get("GITHUB_ACTIONS"):
                    raise  # GitHub pažymės paleidimą raudonai
            if os.environ.get("GITHUB_ACTIONS"):
                break  # GitHub pats paleis iš naujo
            time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
