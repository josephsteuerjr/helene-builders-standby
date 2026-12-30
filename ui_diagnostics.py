"""Keep counts, never raw channel output, values, URLs or traces."""
import collections
import threading


class WindowDiagnostics:
    def __init__(self, stream, stage):
        self.stage = stage
        self.counts = collections.defaultdict(collections.Counter)
        self.done = False
        self.thread = threading.Thread(target=self._drain, args=(stream,), daemon=True)
        self.thread.start()

    def _drain(self, stream):
        with stream:
            for line in stream:
                for label, marker in (("cors", b"CORS policy"),
                                      ("gtk", b"GTK cannot be loaded"),
                                      ("retired_bridge", b"pywebview is not defined"),
                                      ("fetch", b"Failed to fetch"),
                                      ("trace", b"Traceback (most recent call last)"),
                                      ("pipe", b"BrokenPipeError"),
                                      ("aborted", b"ConnectionAbortedError"),
                                      ("reset", b"ConnectionResetError")):
                    if marker in line:
                        self.counts[self.stage][label] += 1
        self.done = True

    def join(self):
        self.thread.join(timeout=5)
        assert self.done, "Incomplete native diagnostics"

    @property
    def active_cors(self):
        return sum(row["cors"] for stage,row in self.counts.items() if stage not in {"owner-stop","quit"})

    def result(self):
        return {"active_cors": self.active_cors, "observations": dict(self.counts)}
