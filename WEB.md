# streamfix im Browser

**[▶ Jetzt im Browser hören](https://wee-zr.github.io/streamfix/)**

Tippe auf **Live hören**. Der Browser ruft den [Originalstream](https://stream-master.studio-link.de/metaebene.mp3) direkt bei Studio Link ab und repariert ihn mit dem v4.1-Filter aus streamfix 4.1.0. GitHub Pages liefert die Player-Dateien. Der Webplayer zeichnet kein Audio auf und lädt keine externen Skripte.

## Beim Hören

- Bei **Suche Störsignal** läuft der Originalton. Sobald das 20-ms-Raster auffällt, erscheint **Filter aktiv**. Der Schalter wechselt mit einigen Sekunden Puffer zwischen automatischer Reparatur und Original.
- Lass Safari im Vordergrund. Bei gesperrtem Display oder im Hintergrund kann iOS Web Audio anhalten. Falls nötig, tippe auf **Stopp** und erneut auf **Live hören**.
- Der Player ist für den MP3-Livestream mit 48 kHz und zwei Kanälen ausgelegt. Bei Verbindungsfehlern versucht er es nach drei Sekunden erneut. Die Sendung kann offline sein. Der Link **Originalstream öffnen** spielt ohne Filter und hilft bei der Fehlersuche.
- Die Quelle muss weiterhin Browserzugriffe per CORS erlauben. Beim Live-Test lieferte sie `Access-Control-Allow-Origin: *`. Eine lokale Dateivorschau des ZIPs oder der HTML-Datei reicht für die Webmodule nicht aus.

## Im eigenen WLAN ausprobieren

1. Verbinde Mac und iPhone mit demselben privaten WLAN. Auf dem Mac genügt Python 3.10 oder neuer.
2. Öffne [iPhone.command](iPhone.command) auf dem Mac oder starte im Projektordner `sh iPhone.command`. Der Starter gibt den Ordner [web](web/) über die private IPv4-Adresse des WLAN-Adapters frei. Andere Geräte im Netz können die Seite ebenfalls abrufen. Verwende ein vertrauenswürdiges Netz.
3. Öffne die angezeigte Adresse einschließlich Port in Safari. Tippe auf **Live hören**. Bei einer Firewall-Rückfrage benötigt der lokale Python-Webserver eingehende Verbindungen vom iPhone.
4. **Ctrl+C** beendet die Freigabe. Für einen Neustart des Players oder eine automatische Neuverbindung muss die Seite erreichbar sein. Gastnetze isolieren häufig die Geräte voneinander.

## Veröffentlichung

Der [Pages-Workflow](.github/workflows/pages.yml) veröffentlicht den Inhalt von [web/](web/) bei Änderungen in diesem Ordner auf `main`. Die Adresse bleibt gleich. Änderungen am Python-Filter müssen separat nach [web/filter.js](web/filter.js) übertragen und geprüft werden. Bei einem Versionswechsel auch die Beschriftung in [web/index.html](web/index.html) und die Dokumentation aktualisieren.

## Entwicklung

Der Webplayer ist eigenständig. `web/decoder.wasm` ist bereits kompiliert. Der Quellcode des Decoders liegt unter [tools/web](tools/web/), einschließlich [minimp3](https://github.com/lieff/minimp3) unter CC0. Zum Neubauen mit Clang und wasm-ld im Suchpfad dient `sh tools/web/build.sh`.

Zum Filtervergleich mit Node.js 22.7+ und installierter Python-Umgebung dient `.venv/bin/python tools/web/check.py`. Als weitere Argumente sind lokale MP3-Dateien möglich. Der Test vergleicht die vollständige Ausgabe beider Filter auf identischen PCM-Eingangsdaten einschließlich der letzten gepufferten Samples. Zusätzlich prüft er die Dauer und die Anzahl der Reparaturen. Mit `node --test tools/web/filter.test.mjs` lassen sich die Webtests ohne Python starten.
