"""Progress log: identifiers, stages and timings only. Never document text."""
import logging

from backend import config

log = logging.getLogger("homdociq")
if not log.handlers:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S")
    for handler in (logging.StreamHandler(), logging.FileHandler(config.DATA / "homdociq.log")):
        handler.setFormatter(fmt)
        log.addHandler(handler)
