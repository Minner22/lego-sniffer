# LEGO price sniffer

Co 5 minut sprawdza ceny **do 10 zestawów LEGO** w [api.promoklocki.pl](https://api.promoklocki.pl/docs)
i wysyła WhatsAppa, gdy któryś spadnie poniżej **swojego progu**. Domyślnie śledzi zestaw
**76454** z progiem **750 zł**. Działa na GitHub Actions.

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
   powiadomienie” i uruchom. Powinien przyjść WhatsApp z aktualnymi cenami.

Od tej chwili workflow uruchamia się sam co około 5 minut.

## Lista śledzonych zestawów i progi

Kodu nie trzeba ruszać.

1. W repo wejdź w *Settings → Secrets and variables → Actions* i przełącz na zakładkę **Variables**.
2. Kliknij **New repository variable** i dodaj zmienną `WATCHLIST`, np.:

   ```
   76454:750:Kamień Nieskończoności, 10316:1500, 42115:1899,99:Lamborghini Sián
   ```

   - każda pozycja to `numer:próg` (próg w zł, może być `649,99` albo `750 zł`),
   - opcjonalnie po drugim dwukropku nazwa zestawu, która pojawi się w powiadomieniach
     (`🧱 LEGO 76454 Kamień Nieskończoności za 709.00 zł!`); nazwa nie może zawierać dwukropka,
   - pozycje oddzielasz przecinkiem, średnikiem albo nową linią,
   - **maksymalnie 10 zestawów**, każdy numer tylko raz.
3. Żeby zmienić listę później, kliknij ołówek przy zmiennej.

Błędna lista (11+ pozycji, brak progu, próg ≤ 0, powtórzony numer) zatrzymuje workflow
z komunikatem wskazującym wadliwą pozycję.

Zmiana obowiązuje od najbliższego uruchomienia. Każdy zestaw ma własny stan alertu: zmiana
progu jednego zestawu „zapomina” tylko jego poprzednie alerty, a zestaw usunięty z listy
znika ze `state.json`. Żeby od razu sprawdzić nowe ustawienia, uruchom workflow ręcznie
z opcją testową (*Actions → Run workflow*). Przyjdzie jedna wiadomość z cenami wszystkich
zestawów.

Gdy w jednym sprawdzeniu kilka zestawów spadnie poniżej progu, dostaniesz **jedną zbiorczą
wiadomość** zamiast kilku.

### Jeden zestaw (stary sposób)

Gdy `WATCHLIST` jest puste albo nie istnieje, skrypt działa jak wcześniej i śledzi jeden
zestaw ze zmiennych `SET_NUMBER` (np. `10316`) i `THRESHOLD` (np. `700` albo `649,99`),
z opcjonalną nazwą w `SET_NAME`.
Bez nich wraca domyślny zestaw 76454 z progiem 750 zł. Stary `state.json` jest
automatycznie przenoszony do nowego formatu.

## Powiadomienia push przez ntfy (zamiast albo obok WhatsAppa)

[ntfy](https://ntfy.sh) to darmowe powiadomienia push na telefon, bez konta i klucza API.
Zwykle dochodzą w kilka sekund (CallMeBot potrafi się opóźniać).

1. Zainstaluj aplikację **ntfy** (Android / iOS) i zasubskrybuj temat o **długiej, losowej
   nazwie**, np. `lego-x7k2p9q4m1`. Nazwa działa jak hasło: kto ją zna, może czytać
   i wysyłać powiadomienia. Zasady ntfy: maksymalnie 64 znaki, tylko litery bez polskich
   znaków, cyfry, `-` i `_`. Losową nazwę wygenerujesz np. tak:
   `python -c "import secrets; print('lego-' + secrets.token_urlsafe(15))"`
2. Dodaj secret `NTFY_TOPIC` z tą nazwą.
3. Ustaw zmienną `NOTIFY_METHOD`:
   - `ntfy` – tylko ntfy,
   - `whatsapp,ntfy` – oba kanały naraz,
   - `whatsapp` (albo brak zmiennej) – tylko WhatsApp, jak dotąd.

Ten sam temat może subskrybować kilka osób na swoich telefonach – każda dostanie każde
powiadomienie. Żeby kogoś odciąć, zmień nazwę tematu w `NTFY_TOPIC`.

Przy kilku kanałach awaria jednego nie blokuje pozostałych. Jeśli choć jeden zadziała,
alert uznaje się za wysłany (bez duplikatów w kolejnych runach), ale workflow oznaczy się
na czerwono, żeby było widać, że któryś kanał wymaga uwagi.

## Warto wiedzieć

- **Repo musi być publiczne.** W prywatnym uruchomienia co 5 minut zużyją darmowy limit
  minut w kilka dni. Publiczny jest tylko kod i `state.json` (ostatnia cena, o której
  dostałeś powiadomienie). Numeru telefonu tam nie ma.
- GitHub uruchamia zaplanowane workflow z opóźnieniem, często kilkunastominutowym.
- **GitHub wyłącza harmonogram po 60 dniach bez aktywności w repo** i wcześniej wysyła o tym
  maila. Wtedy wystarczy kliknąć „Enable workflow” w zakładce Actions.
- Chwilowa awaria API promoklocki kończy się tylko ostrzeżeniem w logu, a problem z jednym
  zestawem nie blokuje sprawdzenia pozostałych. Workflow oznaczy się na czerwono (i dostaniesz
  maila) dopiero wtedy, gdy nie da się wysłać powiadomienia albo lista `WATCHLIST` jest błędna.
- Wyłączenie: *Actions → LEGO price sniffer → ⋯ → Disable workflow*.
