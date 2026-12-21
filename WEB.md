# streamfix im Browser

**[▶ Jetzt im Browser hören](https://wee-zr.github.io/streamfix/)**

Tippe auf **Live hören**. Der Browser ruft den [Originalstream](https://stream-master.studio-link.de/metaebene.mp3) direkt bei Studio Link ab und repariert ihn auf der Hauptseite mit dem v3-Filter. GitHub Pages liefert die Player-Dateien. Der Webplayer zeichnet kein Audio auf und lädt keine externen Skripte.

## [Testseite für v4.1](https://wee-zr.github.io/streamfix/test/)

Im Modus **Schnell** sammelt der Player eine Sekunde abspielbaren Ton. Er blendet die ersten 60 ms sanft ein. Der Filter analysiert den Stream von Anfang an. Bis er das Störsignal erkennt, hörst du den Originalton. Die Startzeit umfasst auch den Verbindungsaufbau und den Vorlauf des Filters.

Bei einer Datenpause von mindestens 700 ms während des Füllens oder beim ersten Pufferleerlauf erhöht sich der Zielwert auf 3,2 Sekunden. Nach weiteren Aussetzern steigt er in Schritten von 1,6 Sekunden bis auf 6,4 Sekunden. Bei instabiler Verbindung kannst du vor dem Start unter **Wiedergabedaten → Beim Start → Stabil** direkt mit 3,2 Sekunden beginnen. Die v3-Hauptseite bleibt unverändert.

**Wiedergabedaten** zeigt die Zeit vom Tippen bis zum ersten geplanten Audioblock, den aktuellen Tonvorrat und die Zahl der Pufferleerläufe seit dem Start. Die längste Datenpause misst die Wartezeit auf den nächsten Datenblock im Browser. Die Rechenzeit umfasst die MP3-Decodierung und den Filter pro Sekunde Ton. Diese Werte werden lokal berechnet.

## Beim Hören

- Bei **Suche Störsignal** läuft der Originalton. Sobald das 20-ms-Raster auffällt, erscheint **Filter aktiv**. Der Schalter wechselt mit einigen Sekunden Puffer zwischen automatischer Reparatur und Original.
- Lass Safari im Vordergrund. Bei gesperrtem Display oder im Hintergrund kann iOS Web Audio anhalten. Falls nötig, tippe auf **Stopp** und erneut auf **Live hören**.
- Der Player ist für den MP3-Livestream mit 48 kHz und zwei Kanälen ausgelegt. Bei Verbindungsfehlern versucht er es nach drei Sekunden erneut. Die Sendung kann offline sein. Der Link **Originalstream öffnen** spielt ohne Filter und hilft bei der Fehlersuche.
- Die Quelle muss weiterhin Browserzugriffe per CORS erlauben. Beim Live-Test lieferte sie `Access-Control-Allow-Origin: *`. Eine lokale Dateivorschau des ZIPs oder der HTML-Datei reicht für die Webmodule nicht aus.

## Im eigenen WLAN ausprobieren

1. Verbinde Mac und iPhone mit demselben privaten WLAN. Auf dem Mac genügt Python 3.10 oder neuer.
2. Öffne [iPhone.command](iPhone.command) auf dem Mac oder starte im Projektordner `sh iPhone.command`. Der Starter gibt den Ordner [web](web/) über die private IPv4-Adresse des WLAN-Adapters frei. Andere Geräte im Netz können die Seite ebenfalls abrufen. Verwende ein vertrauenswürdiges Netz.
3. Öffne die angezeigte Adresse einschließlich Port in Safari. Für v4.1 öffne die zweite Adresse mit `/test/`. Tippe auf **Live hören**. Bei einer Firewall-Rückfrage benötigt der lokale Python-Webserver eingehende Verbindungen vom iPhone.
4. **Ctrl+C** beendet die Freigabe. Für einen Neustart des Players oder eine automatische Neuverbindung muss die Seite erreichbar sein. Gastnetze isolieren häufig die Geräte voneinander.

## Veröffentlichung

Der [Pages-Workflow](.github/workflows/pages.yml) veröffentlicht den Inhalt von [web/](web/) bei Änderungen in diesem Ordner auf `main`. Die Adresse bleibt gleich. Änderungen am Python-Filter müssen separat nach [web/filter.js](web/filter.js) für die Testseite übertragen und geprüft werden. Bei einem Versionswechsel auch die Beschriftung des jeweiligen Players und die Dokumentation aktualisieren.

## Entwicklung

Der Webplayer ist eigenständig. `web/decoder.wasm` ist bereits kompiliert. Der Quellcode des Decoders liegt unter [tools/web](tools/web/), einschließlich [minimp3](https://github.com/lieff/minimp3) unter CC0. Zum Neubauen mit Clang und wasm-ld im Suchpfad dient `sh tools/web/build.sh`.

Zum Filtervergleich mit Node.js 22.7+ und installierter Python-Umgebung dient `.venv/bin/python tools/web/check.py`. Als weitere Argumente sind lokale MP3-Dateien möglich. Der Test vergleicht die vollständige Ausgabe beider Filter auf identischen PCM-Eingangsdaten einschließlich der letzten gepufferten Samples. Zusätzlich prüft er die Dauer und die Anzahl der Reparaturen. Mit `node --test tools/web/*.test.mjs` lassen sich die Webtests ohne Python starten.
