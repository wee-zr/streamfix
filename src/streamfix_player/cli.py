"""Terminal controls stay in the main process, including during network stalls."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import select
import signal
import sys
import time
from urllib.parse import urlsplit
import wave

from . import __version__
from .decoder import SR, source
from .routing import OutputRoute

DEFAULT_URL = "https://stream-master.studio-link.de/metaebene.mp3"


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="streamfix",
        description="Live-Player für den Metaebene-Stream. Erkennt und repariert das periodische Knarzen automatisch.",
        epilog="Ctrl+C beendet die Wiedergabe. Enter schaltet den Filter ein oder aus.",
        add_help=False,
    )
    parser._positionals.title = "Quelle"
    parser._optionals.title = "Optionen"
    parser.add_argument("-h", "--help", action="help", help="Diese Hilfe anzeigen")
    parser.add_argument(
        "--version",
        action="version",
        version=f"streamfix {__version__}",
        help="Version anzeigen",
    )
    parser.add_argument(
        "url",
        nargs="?",
        default=DEFAULT_URL,
        metavar="QUELLE",
        help="Stream-URL oder lokale Datei (Standard: Metaebene live)",
    )
    parser.add_argument(
        "--off", action="store_true", help="Mit ausgeschaltetem Filter starten"
    )
    parser.add_argument(
        "--record",
        metavar="DATEI.wav",
        type=Path,
        help="Ausgabe als neue WAV-Datei speichern",
    )
    parser.add_argument(
        "--no-playback",
        action="store_true",
        help="Mit --record ohne Tonausgabe aufnehmen",
    )
    parser.add_argument(
        "--device",
        metavar="GERÄT",
        help="Ausgabe fest an ein Gerät binden (Nummer oder Name, z. B. AirPods)",
    )
    parser.add_argument(
        "--list-devices", action="store_true", help="Verfügbare Ausgabegeräte anzeigen"
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Puffer, Rasterphase und Aussetzer anzeigen",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--v4",
        action="store_true",
        help="Filter v4 ohne zusätzliche Dämpfung verwenden",
    )
    mode.add_argument(
        "--v3", action="store_true", help="Bisherigen Filter aus 3.0.1 verwenden"
    )
    mode.add_argument(
        "--v2", action="store_true", help="Älteren tonhöhensynchronen Filter verwenden"
    )
    mode.add_argument("--simple", action="store_true", help="Nur Klicks entfernen (v1)")
    parser.add_argument("--lo", type=int, default=-6, help=argparse.SUPPRESS)
    parser.add_argument("--hi", type=int, default=10, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.no_playback and (not args.record or args.device or args.list_devices):
        parser.error(
            "--no-playback benötigt --record und lässt sich nicht mit --device kombinieren."
        )
    if args.simple and not (-384 <= args.lo < args.hi <= 384):
        parser.error("Für --simple muss −384 ≤ --lo < --hi ≤ 384 gelten.")
    return args


def info(message):
    print(message, file=sys.stderr, flush=True)


class Controls:
    def __init__(self):
        self.stopped = False
        self.recorded = False
        self.interactive = bool(sys.stdin and sys.stdin.isatty())

    def stop(self, *_):
        self.stopped = True

    def toggle(self):
        # No blocking readline thread and no modifications to terminal settings.
        if not self.interactive:
            return False
        if os.name == "nt":
            import msvcrt

            return msvcrt.kbhit() and msvcrt.getwch() in ("\r", "\n")
        if not select.select([sys.stdin], [], [], 0)[0]:
            return False
        data = os.read(sys.stdin.fileno(), 1024)
        if not data:
            self.interactive = False
        return data in (b"\r", b"\n")


def open_output(args, stack):
    from .engine import Player

    if args.no_playback:
        return None
    try:
        import sounddevice as sd
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            f"Audioausgabe nicht verfügbar. Bitte PortAudio prüfen. ({exc})"
        ) from exc
    try:
        if args.list_devices:
            devices = [
                (i, d)
                for i, d in enumerate(sd.query_devices())
                if d["max_output_channels"] >= 2
            ]
            if not devices:
                raise RuntimeError("Kein Stereo-Ausgabegerät gefunden.")
            for i, d in devices:
                suffix = " (Standard)" if i == sd.default.device[1] else ""
                print(f"{i:3}  {d['name']}{suffix}")
            return None
        device = (
            int(args.device) if args.device and args.device.isdigit() else args.device
        )
        player = Player(device)
        stack.callback(player.close)
        return OutputRoute(player, device, info)
    except (sd.PortAudioError, ValueError, OSError) as exc:
        raise RuntimeError(
            f"Audioausgabe nicht möglich. Geräte mit --list-devices prüfen. ({exc})"
        ) from exc


def recording(path, stack):
    if path is None:
        return None
    try:
        file = stack.enter_context(path.open("xb"))
    except FileExistsError:
        raise RuntimeError(
            f"{path} existiert bereits. Bitte einen anderen Dateinamen wählen."
        ) from None
    rec = stack.enter_context(wave.open(file, "wb"))
    rec.setparams((2, 2, SR, 0, "NONE", "not compressed"))
    info(f"Aufnahme: {path}")
    return rec


def run(args, controls, stack):
    import numpy as np
    from .engine import (
        CycleProcessor,
        RestoreProcessor,
        SpliceProcessor,
        SimpleProcessor,
        PREFILL_S,
    )

    if controls.stopped:
        return 0
    remote = "://" in args.url
    if not remote and not args.list_devices and not Path(args.url).is_file():
        raise RuntimeError(f"Datei nicht gefunden: {args.url}")
    route = open_output(args, stack)
    player = route.player if route else None
    if args.list_devices or controls.stopped:
        return 0
    rec = recording(args.record, stack)
    controls.recorded = rec is not None
    if args.simple:
        proc, mode = SimpleProcessor(args.lo, args.hi), "v1"
    elif args.v2:
        proc, mode = SpliceProcessor(), "v2"
    elif args.v3:
        proc, mode = RestoreProcessor(), "v3"
    elif args.v4:
        proc, mode = CycleProcessor(refine=False), "v4"
    else:
        proc, mode = CycleProcessor(), "v4.1"
    proc.enabled = not args.off
    name = (
        "Metaebene live"
        if args.url == DEFAULT_URL
        else (urlsplit(args.url).hostname if remote else Path(args.url).name)
    )
    info(f"streamfix · {name} · Filter {mode}")
    info(
        "Ctrl+C zum Beenden"
        + (" · Enter für Filter an/aus" if controls.interactive else "")
    )

    def emit(y):
        if not len(y):
            return
        if player:
            player.write(y)
        if rec:
            rec.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())

    def poll():
        if route and not controls.stopped:
            route.poll()
        if not controls.stopped and controls.toggle():
            proc.enabled = not proc.enabled
            info("Filter eingeschaltet." if proc.enabled else "Filter ausgeschaltet.")
        return controls.stopped

    while not poll():
        proc.reset()
        state = None
        last = 0
        received = False
        reason = None
        if remote:
            info("Verbinde …")
        with source(args.url) as pipe:
            while not poll():
                if player and player.buffered() > PREFILL_S + 2:
                    time.sleep(0.04)
                    continue
                if not pipe.poll(0.05):
                    continue
                try:
                    x, error = pipe.recv()
                except EOFError:
                    break
                if error:
                    reason = error
                    break
                received = True
                emit(proc.push(x))
                phase, conf, active = proc.status
                status = (
                    "aus"
                    if not proc.enabled
                    else ("aktiv" if active else "suche Störsignal")
                )
                if player and not player.playing:
                    status = "Puffer wird gefüllt"
                else:
                    status = (
                        "Wiedergabe" if player else "Aufnahme"
                    ) + f" · Filter: {status}"
                if status != state:
                    info(status)
                    state = status
                if args.verbose and time.monotonic() - last >= 1:
                    last = time.monotonic()
                    line = (
                        f"Phase {phase} · Stärke {conf:.1f}× · Reparaturen {proc.fixed}"
                    )
                    if player:
                        line += f" · Puffer {player.buffered():.1f} s · Aussetzer {player.under}/{player.hardware_under}"
                    info(line)
        if controls.stopped:
            break
        if received:
            # Release the pending lookahead before a reset or finite EOF.
            emit(proc.finish())
        if not remote:
            if not received or reason:
                raise RuntimeError(
                    f"Datei konnte nicht vollständig gelesen werden. ({reason or 'Keine Audiodaten'})"
                )
            if player:
                player.drain(poll)
            break
        info(f"{reason or 'Stream beendet'}. Neuer Versuch in 3 s …")
        until = time.monotonic() + 3
        while not poll() and time.monotonic() < until:
            time.sleep(0.05)
    return 0


def main(argv=None):
    args = parse_args(argv)
    controls = Controls()
    previous = signal.signal(signal.SIGINT, controls.stop)
    try:
        with ExitStack() as stack:
            result = run(args, controls, stack)
        if not args.list_devices:
            if controls.stopped and controls.interactive:
                info("")
            info(
                f"Beendet. Aufnahme gespeichert: {args.record}"
                if controls.recorded
                else "Beendet."
            )
        return result
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError, wave.Error, ImportError) as exc:
        info(f"streamfix: {exc}")
        return 1
    finally:
        signal.signal(signal.SIGINT, previous)
