"""Copy an inner ZIP to a temporary file, walk it, then delete it."""
import shutil
import tempfile

from backend import config


def walk_nested(zf, info, entry, depth, done):
    from backend.archive.zip_extractor import walk

    if depth >= config.MAX_NESTING:
        entry.error = "ZIPs nested too deeply"
    elif info.file_size > min(config.MAX_NESTED_ZIP_BYTES, shutil.disk_usage(config.DATA).free // 2):
        entry.error = "Inner ZIP too large to unpack here"
    else:
        with tempfile.TemporaryFile(dir=config.DATA / "temp") as tmp:
            try:
                with zf.open(info) as src:
                    shutil.copyfileobj(src, tmp)
                tmp.seek(0)
                yield from walk(tmp, entry.path + "!/", depth + 1, done)
                return
            except Exception as exc:
                entry.error = f"Could not open inner ZIP: {type(exc).__name__}"
    if entry.path not in done:
        yield entry
