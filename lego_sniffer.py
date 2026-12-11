#!/usr/bin/env python3
"""
Sniffer cen zestawów LEGO z api.promoklocki.pl.

Śledzi do 10 zestawów, każdy z własnym progiem cenowym, i wysyła
powiadomienie (WhatsApp przez CallMeBot albo ntfy), gdy cena spadnie poniżej
progu. Nie spamuje: kolejne powiadomienie dla danego zestawu wyśle dopiero,
gdy jego cena spadnie jeszcze niżej albo najpierw wróci powyżej progu i znów
spadnie. Kilka alertów w jednym sprawdzeniu = jedna zbiorcza wiadomość.

Dane wrażliwe (numer telefonu, apikey) czytane są WYŁĄCZNIE ze zmiennych
środowiskowych - nigdy nie wpisuj ich do tego pliku.

Użycie:
    python3 lego_sniffer.py          # pętla co 5 minut (własny serwer)
    python3 lego_sniffer.py --once   # jedno sprawdzenie (GitHub Actions / cron)
    python3 lego_sniffer.py --test   # testowe powiadomienie z aktualnymi cenami
"""

import base64
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import NamedTuple

MAX_SETS = 10


class Watched(NamedTuple):
    number: int
    threshold: float
    name: str = ""

    @property
    def label(self):
        """'76454 Kamień Nieskończoności' albo samo '76454', gdy brak nazwy."""
        return f"{self.number} {self.name}" if self.name else str(self.number)


def _parse_number(raw, cast):
    """Zamienia tekst na liczbę; toleruje '749,99', '750 zł', spacje.
    Zwraca None, gdy się nie da."""
    cleaned = raw.lower().replace("zł", "").replace("zl", "").replace(" ", "").replace(",", ".")
    try:
        return cast(float(cleaned)) if cast is int else cast(cleaned)
    except ValueError:
        return None


def _env_number(name, default, cast):
    """Czyta liczbę ze zmiennej środowiskowej (pusta = wartość domyślna)."""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return cast(default)
    value = _parse_number(raw, cast)
    if value is None:
        sys.exit(f"Nieprawidłowa wartość {name}={raw!r} - wpisz samą liczbę, np. {default}.")
    return value


# Pozycje oddziela przecinek, średnik lub nowa linia, ale tylko wtedy, gdy za
# separatorem zaczyna się kolejne "numer:próg" (po dwukropku cyfra). Dzięki temu
# "42115:1899,99" to jedna pozycja z progiem 1899,99, a nie dwie, a w
# "42115:1899,99:Lamborghini" fragment "99:" nie udaje nowego zestawu.
# Opcjonalna nazwa to trzecie pole: "76454:750:Kamień Nieskończoności"
# (nazwa nie może zawierać dwukropka).
_ENTRY_SPLIT = re.compile(r"[,;\n]\s*(?=[^\s,;:]+\s*:\s*\d)")


def parse_watchlist(raw):
    """Parsuje WATCHLIST w formacie 'numer:próg[:nazwa], ...'.
    Zwraca listę Watched albo kończy program czytelnym błędem."""
    chunks = [c.strip().strip(",;").strip() for c in _ENTRY_SPLIT.split(raw.strip())]
    chunks = [c for c in chunks if c]
    errors = []
    watchlist = []
    seen = set()

    for chunk in chunks:
        number_raw, sep, rest = chunk.partition(":")
        threshold_raw, _, name = rest.partition(":")
        number_raw, threshold_raw, name = number_raw.strip(), threshold_raw.strip(), name.strip()
        if not number_raw.isdigit():
            errors.append(f"'{chunk}': numer zestawu musi być liczbą")
            continue
        number = int(number_raw)
        if not sep or not threshold_raw:
            errors.append(f"'{chunk}': brak progu (format numer:próg[:nazwa], np. {number}:750)")
            continue
        threshold = _parse_number(threshold_raw, float)
        if threshold is None:
            errors.append(f"'{chunk}': nieprawidłowy próg {threshold_raw!r}")
            continue
        if threshold <= 0:
            errors.append(f"'{chunk}': próg musi być większy od zera")
            continue
        if ":" in name:
            errors.append(f"'{chunk}': nazwa nie może zawierać dwukropka")
            continue
        if number in seen:
            errors.append(f"'{chunk}': zestaw {number} występuje więcej niż raz")
            continue
        seen.add(number)
        watchlist.append(Watched(number, threshold, name))

    if not errors and not watchlist:
        errors.append("lista jest pusta")
    if len(chunks) > MAX_SETS:
        errors.append(f"za dużo zestawów ({len(chunks)}), maksimum to {MAX_SETS}")
    if errors:
        sys.exit("Nieprawidłowa zmienna WATCHLIST:\n  - " + "\n  - ".join(errors))
    return watchlist


def load_watchlist():
    """WATCHLIST, a gdy jest pusta - pojedynczy zestaw z SET_NUMBER + THRESHOLD
    (+ opcjonalnie SET_NAME)."""
    raw = (os.getenv("WATCHLIST") or "").strip()
    if raw:
        return parse_watchlist(raw)
    return [Watched(
        _env_number("SET_NUMBER", 76454, int),
        _env_number("THRESHOLD", 750, float),
        (os.getenv("SET_NAME") or "").strip(),
    )]


KNOWN_METHODS = ("whatsapp", "ntfy")


def load_notify_methods():
    """NOTIFY_METHOD: jedna metoda albo kilka, oddzielonych przecinkiem/spacją."""
    raw = (os.getenv("NOTIFY_METHOD") or "whatsapp").lower()
    methods = list(dict.fromkeys(m for m in re.split(r"[\s,;+]+", raw) if m))
    unknown = [m for m in methods if m not in KNOWN_METHODS]
    if unknown or not methods:
        sys.exit(
            f"Nieprawidłowa wartość NOTIFY_METHOD={raw!r}: dozwolone {', '.join(KNOWN_METHODS)}"
            " (można kilka, np. whatsapp,ntfy)."
        )
    return methods


# ====== KONFIGURACJA ======
# Na GitHubie zmieniasz ją w Settings → Secrets and variables → Actions →
# Variables (WATCHLIST albo SET_NUMBER + THRESHOLD + SET_NAME), bez ruszania kodu.
WATCHLIST = load_watchlist()
INTERVAL_SECONDS = 5 * 60                              # tylko dla trybu pętli
REQUEST_DELAY_SECONDS = 1                              # przerwa między zapytaniami do API
NOTIFY_METHODS = load_notify_methods()                  # np. "whatsapp", "ntfy", "whatsapp,ntfy"
STATE_FILE = os.getenv(
    "STATE_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json"),
)
# ====================================================================

API_URL = "https://api.promoklocki.pl/price/{}"
HEADERS = {"User-Agent": "lego-price-sniffer/1.2"}


class NotifyError(Exception):
    def __init__(self, msg, delivered=False):
        super().__init__(msg)
        self.delivered = delivered  # czy wiadomość poszła choć jednym kanałem


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def warn(msg):
    if os.getenv("GITHUB_ACTIONS"):
        print(f"::warning::{msg}", flush=True)
    else:
        log(f"UWAGA: {msg}")


def fmt_zl(value):
    """750.0 -> '750', 1899.99 -> '1899.99'."""
    return f"{value:.0f}" if float(value).is_integer() else f"{value:.2f}"


def zestawy(n):
    if n == 1:
        return "zestaw"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "zestawy"
    return "zestawów"


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def get_price(set_number):
    """Zwraca cenę jako float. API odpowiada np. {"price": 809.9}."""
    data = json.loads(http_get(API_URL.format(set_number)))
    price = data.get("price")
    if price is None:
        raise ValueError(f"Brak pola 'price' w odpowiedzi API: {data}")
    return float(price)


def require_env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise NotifyError(f"Brak zmiennej środowiskowej {name} (ustaw ją w GitHub Secrets).")
    return value


def _callmebot_summary(resp, phone, apikey, head=100, tail=250):
    """Skrót odpowiedzi CallMeBot do logu: bez HTML-a, numeru telefonu i apikey.
    CallMeBot powtarza w odpowiedzi całą treść wiadomości, a status (np.
    "Message queued") jest na końcu - dlatego zostawiamy początek i koniec."""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", resp, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    for secret in sorted({phone, phone.lstrip("+"), apikey}, key=len, reverse=True):
        if secret:
            text = text.replace(secret, "***")
    text = re.sub(r"\+?\d(?:[\s.-]?\d){5,}", "***", text)  # numer w innym zapisie, np. ze spacjami
    text = " ".join(text.split())
    if len(text) <= head + tail:
        return text
    return f"{text[:head]} … {text[-tail:]}"


def _send_whatsapp(text, title):
    phone = require_env("WHATSAPP_PHONE")
    apikey = require_env("CALLMEBOT_APIKEY")
    params = urllib.parse.urlencode({"phone": phone, "text": text, "apikey": apikey})
    resp = http_get(f"https://api.callmebot.com/whatsapp.php?{params}", timeout=30)
    log(f"Odpowiedź CallMeBot: {_callmebot_summary(resp, phone, apikey)}")
    low = resp.lower()
    if "error" in low and "queued" not in low:
        raise NotifyError("CallMeBot odrzucił wiadomość (sprawdź numer i apikey w Secrets).")
    if "queued" not in low:
        warn("CallMeBot nie potwierdził przyjęcia wiadomości (brak 'queued') - może nie dotrzeć.")


_NTFY_TOPIC_RE = re.compile(r"[-_A-Za-z0-9]{1,64}")


def ntfy_topic():
    """NTFY_TOPIC zgodny z zasadami ntfy: 1-64 znaki, tylko litery (bez
    polskich), cyfry, '-' i '_'. Komunikaty nie zawierają samej nazwy, bo
    temat działa jak hasło."""
    topic = require_env("NTFY_TOPIC")
    if not _NTFY_TOPIC_RE.fullmatch(topic):
        problems = []
        if len(topic) > 64:
            problems.append(f"ma {len(topic)} znaków, maksimum to 64")
        if re.search(r"[^-_A-Za-z0-9]", topic):
            problems.append("zawiera niedozwolone znaki (dozwolone: litery bez polskich znaków, cyfry, - i _)")
        raise NotifyError(f"Nieprawidłowy NTFY_TOPIC: {'; '.join(problems)}.")
    return topic


def _header_utf8(value):
    """Nagłówki HTTP idą w latin-1, a ntfy oczekuje UTF-8. Tekst spoza ASCII
    (np. polskie litery) kodujemy wg RFC 2047, co ntfy rozumie."""
    if value.isascii():
        return value
    return f"=?UTF-8?B?{base64.b64encode(value.encode('utf-8')).decode('ascii')}?="


def _send_ntfy(text, title):
    topic = ntfy_topic()
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=text.encode("utf-8"),
        headers={**HEADERS, "Title": _header_utf8(title), "Priority": "high", "Tags": "moneybag"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=20).read()


SENDERS = {"whatsapp": _send_whatsapp, "ntfy": _send_ntfy}


def notify(text, title="LEGO"):
    """Wysyła wiadomość każdym kanałem z NOTIFY_METHODS. Awaria jednego kanału
    nie blokuje pozostałych. Gdy coś się nie uda, rzuca NotifyError z
    delivered=True, jeśli przynajmniej jeden kanał zadziałał."""
    # Uwaga: komunikaty błędów celowo NIE zawierają URL-a ani odpowiedzi
    # serwera, bo mogłyby ujawnić numer telefonu, apikey albo temat ntfy.
    errors = []
    delivered = False
    for method in NOTIFY_METHODS:
        try:
            SENDERS[method](text, title)
        except NotifyError as e:
            errors.append(f"{method}: {e}")
        except Exception as e:
            errors.append(f"{method}: nie udało się wysłać powiadomienia ({type(e).__name__}).")
        else:
            delivered = True
            log(f"Wysłano powiadomienie ({method}).")
    if errors:
        raise NotifyError("; ".join(errors), delivered=delivered)


# ---------- stan ----------
# state.json: {"76454": {"threshold": 750.0, "last_notified_price": null}, ...}

def _read_state_file():
    """Zwraca (stan, czy_zmigrowano)."""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}, False
    if not isinstance(state, dict):
        return {}, False
    if "set_number" in state:
        # Stary format (jeden zestaw): {"set_number", "threshold", "last_notified_price"}.
        log("Migruję state.json do formatu z wieloma zestawami.")
        return {
            str(state.get("set_number")): {
                "threshold": state.get("threshold"),
                "last_notified_price": state.get("last_notified_price"),
            }
        }, True
    return state, False


def load_state(watchlist=None):
    """Zwraca stan zgodny z aktualną listą zestawów. Zestaw ze zmienionym
    progiem dostaje czysty stan, zestaw usunięty z listy znika."""
    watchlist = WATCHLIST if watchlist is None else watchlist
    stored, migrated = _read_state_file()
    state = {}
    for number, threshold, _ in watchlist:
        key = str(number)
        old = stored.get(key)
        if isinstance(old, dict) and old.get("threshold") == threshold:
            state[key] = {"threshold": threshold, "last_notified_price": old.get("last_notified_price")}
        else:
            if old is not None:
                log(f"Nowy próg dla zestawu {number} ({threshold:.2f} zł) - zaczynam od zera.")
            state[key] = {"threshold": threshold, "last_notified_price": None}
    for key in stored.keys() - state.keys():
        log(f"Zestaw {key} usunięty z listy - usuwam jego stan.")
    if migrated or state != stored:
        save_state(state)
    return state


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")


# ---------- logika ----------

def fetch_prices(watchlist):
    """Zwraca listę (Watched, cena albo None). Błąd jednego zestawu nie
    przerywa sprawdzania pozostałych."""
    results = []
    for i, item in enumerate(watchlist):
        if i:
            time.sleep(REQUEST_DELAY_SECONDS)
        try:
            price = get_price(item.number)
        except Exception as e:
            warn(f"Nie udało się pobrać ceny {item.label}: {type(e).__name__}: {e}")
            price = None
        else:
            log(f"Cena {item.label}: {price:.2f} zł (próg {item.threshold:.2f} zł)")
        results.append((item, price))
    return results


def alert_message(alerts):
    if len(alerts) == 1:
        item, price = alerts[0]
        return (
            f"🧱 LEGO {item.label} za {price:.2f} zł! "
            f"(poniżej progu {fmt_zl(item.threshold)} zł)\nSprawdź na promoklocki.pl"
        )
    lines = [f"🧱 LEGO: {len(alerts)} {zestawy(len(alerts))} poniżej progu!"]
    lines += [f"• {i.label} za {p:.2f} zł (próg {fmt_zl(i.threshold)} zł)" for i, p in alerts]
    lines.append("Sprawdź na promoklocki.pl")
    return "\n".join(lines)


def check(state, watchlist=None):
    watchlist = WATCHLIST if watchlist is None else watchlist
    changed = False
    alerts = []

    for item, price in fetch_prices(watchlist):
        if price is None:
            continue
        entry = state[str(item.number)]
        last = entry.get("last_notified_price")
        if price < item.threshold:
            if last is None or price < last:
                alerts.append((item, price))
        elif last is not None:
            log(f"Cena {item.label} wróciła powyżej progu - alert uzbrojony ponownie.")
            entry["last_notified_price"] = None
            changed = True

    try:
        if alerts:
            n = len(alerts)
            title = f"LEGO {alerts[0][0].label}" if n == 1 else f"LEGO: {n} {zestawy(n)}"
            delivered = False
            try:
                notify(alert_message(alerts), title=title)
                delivered = True
            except NotifyError as e:
                # Gdy choć jeden kanał zadziałał, alert liczy się jako wysłany -
                # inaczej działający kanał dostawałby duplikaty przy każdym runie.
                delivered = e.delivered
                raise
            finally:
                if delivered:
                    for item, price in alerts:
                        state[str(item.number)]["last_notified_price"] = price
                    changed = True
    finally:
        # Zapisz to, co już wiadomo (np. ponowne uzbrojenie alertów), nawet gdy
        # wysyłka się nie udała. Niewysłane alerty zostaną ponowione.
        if changed:
            save_state(state)


def send_test(watchlist=None):
    watchlist = WATCHLIST if watchlist is None else watchlist
    lines = [f"Test sniffera LEGO ✅ ({len(watchlist)} {zestawy(len(watchlist))})"]
    for item, price in fetch_prices(watchlist):
        price_txt = f"{price:.2f} zł" if price is not None else "brak ceny"
        lines.append(f"• {item.label}: {price_txt} (próg {fmt_zl(item.threshold)} zł)")
    notify("\n".join(lines), title="LEGO test")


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
        warn(f"Nieoczekiwany błąd: {type(e).__name__}: {e}")


def main():
    if "ntfy" in NOTIFY_METHODS:
        # Tylko ostrzeżenie: zły temat ntfy nie powinien blokować sprawdzania
        # cen ani pozostałych kanałów (przy wysyłce i tak będzie błąd).
        try:
            ntfy_topic()
        except NotifyError as e:
            warn(str(e))

    if "--test" in sys.argv:
        try:
            send_test()
        except NotifyError as e:
            log(f"BŁĄD powiadomienia: {e}")
            sys.exit(1)
        return

    if "--once" in sys.argv:
        run_once()
        return

    numbers = ", ".join(item.label for item in WATCHLIST)
    log(f"Start: sprawdzam {len(WATCHLIST)} {zestawy(len(WATCHLIST))} ({numbers}) co {INTERVAL_SECONDS // 60} min.")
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
