"""Isolate blocking network and codec calls from the terminal and WAV writer."""

import multiprocessing
import signal
from contextlib import contextmanager

SR = 48000


def decode(url):
    import av

    with av.open(url, timeout=(10, 10), options={"icy": "0"}) as container:
        rs = av.AudioResampler(format="flt", layout="stereo", rate=SR)
        for frame in container.decode(audio=0):
            for f in rs.resample(frame):
                yield f.to_ndarray().reshape(-1, 2)  # packed float32, interleaved


def _produce(send, url):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    import av

    with send:
        try:
            for samples in decode(url):
                send.send((samples, None))
        except (av.error.FFmpegError, OSError, ValueError, RuntimeError) as exc:
            # URLs can contain credentials. Only pass on the error category.
            send.send((None, getattr(exc, "strerror", None) or type(exc).__name__))


@contextmanager
def source(url):
    """The OS pipe limits read-ahead. No thread is left blocked in av.open on exit."""
    ctx = multiprocessing.get_context("spawn")
    read, write = ctx.Pipe(duplex=False)
    worker = ctx.Process(target=_produce, args=(write, url), daemon=True)
    with read, write:
        worker.start()
        write.close()
        try:
            yield read
        finally:
            if worker.is_alive():
                worker.terminate()
            worker.join(0.25)
            if worker.is_alive():
                worker.kill()
                worker.join()
            worker.close()
