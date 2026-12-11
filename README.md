# LEGO price sniffer

Co 5 minut sprawdza cenę zestawu LEGO **76454** w [api.promoklocki.pl](https://api.promoklocki.pl/docs)
i wysyła WhatsAppa, gdy spadnie poniżej **750 zł**. Działa na GitHub Actions.

Numer telefonu i klucz API są przechowywane w **GitHub Secrets**: nie ma ich w kodzie,
a GitHub maskuje je w logach (`***`).

## Konfiguracja

1. **Klucz CallMeBot:** dodaj do kontaktów numer bota ze strony
   [callmebot.com](https://www.callmebot.com) (sekcja WhatsApp), wyślij mu na WhatsAppie
   `I allow callmebot to send me messages` i zaczekaj na wiadomość z APIKEY.
2. **Repozytorium:** utwórz na GitHubie **publiczne** repo i wrzuć do niego te pliki
   (razem z folderem `.github`).
3. **Secrets:** w repo wejdź w *Settings → Secrets and variables → Actions → New repository secret*
   i dodaj:
   - `WHATSAPP_PHONE`, np. `+48123456789`
   - `CALLMEBOT_APIKEY`, klucz od bota
4. **Test:** w zakładce *Actions → LEGO price sniffer → Run workflow* zaznacz „Wyślij testowe
   powiadomienie” i uruchom. Powinien przyjść WhatsApp z aktualną ceną.

Od tej chwili workflow uruchamia się sam co około 5 minut.

## Zmiana progu ceny lub numeru zestawu

Kodu nie trzeba ruszać.

1. W repo wejdź w *Settings → Secrets and variables → Actions* i przełącz na zakładkę **Variables**.
2. Kliknij **New repository variable** i dodaj:
   - `THRESHOLD`, czyli próg w zł, np. `700` albo `649,99`
   - `SET_NUMBER`, czyli numer zestawu, np. `10316`
3. Żeby zmienić wartość później, kliknij ołówek przy zmiennej. Jeśli ją usuniesz, wróci
   domyślna wartość (750 zł, zestaw 76454).

Zmiana obowiązuje od najbliższego uruchomienia. Po zmianie progu lub zestawu skrypt
„zapomina” poprzednie alerty, więc nie przegapisz powiadomienia. Żeby od razu sprawdzić
nowe ustawienia, uruchom workflow ręcznie z opcją testową (*Actions → Run workflow*).
Wiadomość pokaże cenę nowego zestawu.

Jeśli wolisz powiadomienia push zamiast WhatsAppa, zainstaluj aplikację ntfy, zasubskrybuj
w niej temat o unikalnej nazwie, dodaj secret `NTFY_TOPIC` z tą nazwą i zmienną
`NOTIFY_METHOD` = `ntfy`.

## Warto wiedzieć

- **Repo musi być publiczne.** W prywatnym uruchomienia co 5 minut zużyją darmowy limit
  minut w kilka dni. Publiczny jest tylko kod i `state.json` (ostatnia cena, o której
  dostałeś powiadomienie). Numeru telefonu tam nie ma.
- GitHub uruchamia zaplanowane workflow z opóźnieniem, często kilkunastominutowym.
- **GitHub wyłącza harmonogram po 60 dniach bez aktywności w repo** i wcześniej wysyła o tym
  maila. Wtedy wystarczy kliknąć „Enable workflow” w zakładce Actions.
- Chwilowa awaria API promoklocki kończy się tylko ostrzeżeniem w logu. Workflow oznaczy
  się na czerwono (i dostaniesz maila) dopiero wtedy, gdy nie da się wysłać powiadomienia.
- Wyłączenie: *Actions → LEGO price sniffer → ⋯ → Disable workflow*.
