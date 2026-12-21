# streamfix

streamfix ist ein unabhängiger Player für den **Freak-Show-Livestream der Metaebene**. Er reduziert das regelmäßige Knarzen auf den Stimmen direkt beim Hören. Sobald er das typische 20-ms-Raster erkennt, schaltet sich der Filter automatisch zu. Die Verarbeitung läuft lokal auf deinem Rechner.

**[streamfix 3.0.1 herunterladen (ZIP)](https://github.com/wee-zr/streamfix/releases/download/v3.0.1/streamfix-3.0.1.zip)** · [Alle Downloads und Prüfsummen](https://github.com/wee-zr/streamfix/releases/tag/v3.0.1)

## Schnellstart auf dem Mac

1. Installiere [Python 3.10 oder neuer](https://www.python.org/downloads/macos/), falls noch nicht vorhanden.
2. Entpacke die ZIP-Datei in einen beschreibbaren Ordner. Lass die Dateien zusammen.
3. Öffne **Start.command**. Beim ersten Start richtet das Skript im Ordner eine eigene Python-Umgebung ein und lädt die benötigten Pakete über pip. Danach startet die Wiedergabe.

Falls du das Terminal bevorzugst, öffne es im entpackten Ordner und starte dort `sh Start.command`. Den Ordner kannst du zusammen mit der darin angelegten Umgebung wieder löschen.

**Ctrl+C** beendet den Player und schließt laufende Aufnahmen ab. Auf dem Mac ist das die Taste **control** zusammen mit **C**. **Enter** schaltet zwischen Filter und Original um. Wegen des Wiedergabepuffers hörst du den Wechsel einige Sekunden später.

## AirPods und andere Audioausgänge auf dem Mac

Starte streamfix **ohne `--device`**, damit der Ton dem macOS-Standardausgang folgt. Wähle im Kontrollzentrum unter „Ton“ die AirPods, die Mac-Lautsprecher oder einen anderen Ausgang. Der Player zeigt das aktive Gerät im Terminal an. Beim Wechsel kann es eine kurze Pause geben. Wechselt macOS beim Trennen der AirPods zurück auf die Lautsprecher, hörst du den Stream dort weiter.

Mit `streamfix --device AirPods` legst du die Ausgabe auf die verbundenen AirPods fest. Bei mehreren Treffern verwende die Gerätenummer aus `streamfix --list-devices`. Bei fester Auswahl musst du den Player nach dem Trennen und erneuten Verbinden gegebenenfalls neu starten.

## Als Terminalbefehl installieren

Mit [pipx](https://pipx.pypa.io/) kannst du streamfix direkt von GitHub installieren.

```sh
pipx install https://github.com/wee-zr/streamfix/releases/download/v3.0.1/streamfix-3.0.1-py3-none-any.whl
streamfix
```

Alternativ kannst du im entpackten Ordner eine virtuelle Umgebung einrichten. Unter macOS oder Linux brauchst du dafür Python ab 3.10.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/streamfix
```

Unter Windows verwendest du PowerShell.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\streamfix.exe
```

Getestet auf macOS mit Apple Silicon. Unter Linux kann zusätzlich PortAudio nötig sein, unter Debian und Ubuntu etwa das Paket `libportaudio2`. Die Tests für den Terminalabbruch nutzen ein POSIX-Terminal.

## Hören und aufnehmen

Die Beispiele verwenden den Befehl `streamfix` aus der pipx-Installation. Wenn du eine virtuelle Umgebung eingerichtet hast, nutze stattdessen `.venv/bin/streamfix` oder unter Windows `.\.venv\Scripts\streamfix.exe`. Auf dem Mac kannst du die Optionen auch mit `sh Start.command` verwenden.

Ohne Argumente öffnet streamfix den [Metaebene-Livestream](https://stream-master.studio-link.de/metaebene.mp3). Wenn die Sendung offline ist oder abbricht, versucht der Player alle drei Sekunden, die Verbindung wiederherzustellen. Ctrl+C funktioniert auch währenddessen.

| Was du tun möchtest | Befehl |
| --- | --- |
| Live hören | `streamfix` |
| Mit dem Originalton beginnen | `streamfix --off` |
| Stereo-Ausgänge auflisten | `streamfix --list-devices` |
| Ausgabegerät auswählen | `streamfix --device 2` |
| Beim Hören aufnehmen | `streamfix --record sendung.wav` |
| Nur aufnehmen | `streamfix --no-playback --record sendung.wav` |
| Einen Mitschnitt reparieren | `streamfix original.mp3 --no-playback --record repariert.wav` |
| Puffer und Aussetzer prüfen | `streamfix --verbose` |
| Alle Optionen anzeigen | `streamfix --help` |

Aufnahmen sind Stereo-WAV-Dateien mit 48 kHz und 16 Bit. Aufgezeichnet wird der jeweils gewählte Ton einschließlich der Umschaltungen. Wähle einen neuen Dateinamen. Vorhandene Dateien bleiben erhalten. Lokale Dateien enden nach einem Durchlauf. Eine URL als Quelle wird als Livestream behandelt.

## Wenn etwas nicht funktioniert

- **Kein Ton** – Prüfe mit `--list-devices`, ob ein Stereo-Ausgang vorhanden ist. Wähle ihn über `--device`. Die Ausgabe benötigt 48 kHz.
- **„Suche Störsignal“** – Bis der Filter das Raster erkennt, hörst du den unveränderten Ton. Bei Stille kann die Erkennung länger dauern.
- **Abgehackter Ton** – Mit `--verbose` siehst du die Aussetzer im Wiedergabepuffer und am Gerät. Probiere einen anderen Ausgang oder prüfe die Verbindung.

## Wie die Reparatur funktioniert

Das Verfahren ist auf einen speziellen Fehler im Stream zugeschnitten. An den Grenzen von 960-Sample-Blöcken fehlen oft etwa 64 Samples oder Teile des vorherigen Blocks wiederholen sich. Der Standardfilter v3 rekonstruiert kurze Lücken aus beiden Nachbarstücken und überblendet erkannte Wiederholungen. Die älteren Verfahren stehen mit `--v2` und `--simple` zum Vergleich bereit.

Wenn du einen Fehler melden möchtest, öffne ein [Issue](https://github.com/wee-zr/streamfix/issues) mit Betriebssystem, Python-Version, Ausgabe von `streamfix --version` und einer kurzen Beschreibung. Entferne persönliche Pfade und private Stream-URLs aus Protokollen.

## Entwicklung

Nach Installation in der virtuellen Umgebung führt `.venv/bin/python -m unittest discover -s tests -v` die Tests mit synthetischen Audiodaten und lokalem Testserver aus. Für den zusätzlichen stummen Test über das Standardgerät setze `STREAMFIX_DEVICE_TEST=1`. Mit `uv build` lassen sich Wheel und Quellarchiv neu erstellen.

## Lizenz

[MIT-0](https://spdx.org/licenses/MIT-0.html) erlaubt auch kommerzielle Nutzung, Änderungen und Weitergabe ohne Pflicht zur Namensnennung. Gewährleistung und Haftung sind im gesetzlich zulässigen Umfang ausgeschlossen. Der vollständige Text liegt in [LICENSE](LICENSE). Die Lizenz bezieht sich auf den Programmcode. Die verwendeten Bibliotheken und Audioinhalte haben eigene Rechte und Bedingungen.
