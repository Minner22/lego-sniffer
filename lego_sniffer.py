#!/usr/bin/env python3
"""
Sniffer ceny zestawu LEGO z api.promoklocki.pl.

Pobiera minimalną cenę zestawu i wysyła powiadomienie (WhatsApp przez
CallMeBot albo ntfy), gdy spadnie poniżej progu. Nie spamuje: kolejne
powiadomienie wyśle dopiero, gdy cena spadnie jeszcze niżej albo najpierw
wróci powyżej progu i znów spadnie.

Dane wrażliwe (numer telefonu, apikey) czytane są WYŁĄCZNIE ze zmiennych
środowiskowych - nigdy nie wpisuj ich do tego pliku.

Użycie:
    python3 lego_sniffer.py          # pętla co 5 minut (własny serwer)
    python3 lego_sniffer.py --once   # jedno sprawdzenie (GitHub Actions / cron)
    python3 lego_sniffer.py --test   # testowe powiadomienie z aktualną ceną
"""

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

def _env_number(name, default, cast):
    """Czyta liczbę ze zmiennej środowiskowej; toleruje '749,99', '750 zł', spacje."""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return cast(default)
    cleaned = raw.lower().replace("zł", "").replace("zl", "").replace(" ", "").replace(",", ".")
    try:
        return cast(float(cleaned)) if cast is int else cast(cleaned)
    except ValueError:
        sys.exit(f"Nieprawidłowa wartość {name}={raw!r} - wpisz samą liczbę, np. {default}.")


# ====== KONFIGURACJA ======
# Domyślne wartości. Na GitHubie zmieniasz je w Settings → Secrets and
# variables → Actions → Variables (SET_NUMBER, THRESHOLD), bez ruszania kodu.
SET_NUMBER = _env_number("SET_NUMBER", 76454, int)
THRESHOLD = _env_number("THRESHOLD", 750, float)      # zł
INTERVAL_SECONDS = 5 * 60                              # tylko dla trybu pętli
NOTIFY_METHOD = os.getenv("NOTIFY_METHOD", "whatsapp")  # "whatsapp" albo "ntfy"
STATE_FILE = os.getenv(
    "STATE_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json"),
)
# ====================================================================

API_URL = f"https://api.promoklocki.pl/price/{SET_NUMBER}"
HEADERS = {"User-Agent": "lego-price-sniffer/1.1"}


class NotifyError(Exception):
    pass


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def get_price():
    """Zwraca cenę jako float. API odpowiada np. {"price": 809.9}."""
    data = json.loads(http_get(API_URL))
    price = data.get("price")
    if price is None:
        raise ValueError(f"Brak pola 'price' w odpowiedzi API: {data}")
    return float(price)


def require_env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise NotifyError(f"Brak zmiennej środowiskowej {name} (ustaw ją w GitHub Secrets).")
    return value


def notify(text):
    # Uwaga: komunikaty błędów celowo NIE zawierają URL-a ani odpowiedzi
    # serwera, bo mogłyby ujawnić numer telefonu lub apikey w logach.
    try:
        if NOTIFY_METHOD == "whatsapp":
            params = urllib.parse.urlencode({
                "phone": require_env("WHATSAPP_PHONE"),
                "text": text,
                "apikey": require_env("CALLMEBOT_APIKEY"),
            })
            resp = http_get(f"https://api.callmebot.com/whatsapp.php?{params}", timeout=30)
            low = resp.lower()
            if "error" in low and "queued" not in low:
                raise NotifyError("CallMeBot odrzucił wiadomość (sprawdź numer i apikey w Secrets).")
        elif NOTIFY_METHOD == "ntfy":
            topic = require_env("NTFY_TOPIC")
            req = urllib.request.Request(
                f"https://ntfy.sh/{topic}",
                data=text.encode("utf-8"),
                headers={**HEADERS, "Title": f"LEGO {SET_NUMBER}", "Priority": "high", "Tags": "moneybag"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=20).read()
        else:
            raise NotifyError(f"Nieznana metoda powiadomień: {NOTIFY_METHOD}")
    except NotifyError:
        raise
    except Exception as e:
        raise NotifyError(f"Nie udało się wysłać powiadomienia ({type(e).__name__}).") from None
    log(f"Wysłano powiadomienie ({NOTIFY_METHOD}).")


def load_state():
    """Stan dotyczy konkretnego zestawu i progu. Po zmianie SET_NUMBER lub
    THRESHOLD stary stan jest odrzucany, żeby nie blokował nowych alertów."""
    fresh = {"set_number": SET_NUMBER, "threshold": THRESHOLD, "last_notified_price": None}
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return fresh
    if state.get("set_number") != SET_NUMBER or state.get("threshold") != THRESHOLD:
        log(f"Nowa konfiguracja (zestaw {SET_NUMBER}, próg {THRESHOLD:.2f} zł) - zaczynam od zera.")
        save_state(fresh)
        return fresh
    return state


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)
        f.write("\n")


def check(state):
    price = get_price()
    last = state.get("last_notified_price")
    log(f"Cena {SET_NUMBER}: {price:.2f} zł (próg {THRESHOLD:.2f} zł)")

    if price < THRESHOLD:
        if last is None or price < last:
            notify(
                f"🧱 LEGO {SET_NUMBER} za {price:.2f} zł! "
                f"(poniżej progu {THRESHOLD:.0f} zł)\nSprawdź na promoklocki.pl"
            )
            state["last_notified_price"] = price
            save_state(state)
    elif last is not None:
        log("Cena wróciła powyżej progu - alert uzbrojony ponownie.")
        state["last_notified_price"] = None
        save_state(state)


def run_once():
    """Jedno sprawdzenie. Błąd API = ostrzeżenie (exit 0), żeby chwilowa
    awaria promoklocki nie zasypała Cię mailami o nieudanych workflow.
    Błąd wysyłki powiadomienia = exit 1, bo wtedy coś trzeba poprawić."""
    try:
        check(load_state())
    except NotifyError as e:
        log(f"BŁĄD powiadomienia: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"::warning::Nie udało się pobrać ceny: {type(e).__name__}: {e}")


def main():
    if "--test" in sys.argv:
        try:
            notify(f"Test sniffera LEGO {SET_NUMBER} ✅ Aktualna cena: {get_price():.2f} zł")
        except NotifyError as e:
            log(f"BŁĄD powiadomienia: {e}")
            sys.exit(1)
        return

    if "--once" in sys.argv:
        run_once()
        return

    log(f"Start: sprawdzam zestaw {SET_NUMBER} co {INTERVAL_SECONDS // 60} min.")
    while True:
        try:
            check(load_state())
        except Exception as e:
            log(f"Błąd: {e}")
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Zatrzymano.")
