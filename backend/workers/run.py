"""Background worker. The database is the queue until Azure Service Bus is added.

Run one worker at a time: an archive left 'running' is picked up again.
"""
import argparse
import time

from sqlalchemy import select

from backend.database.models import Archive, make_session
from backend.workers.pipeline import process_archive, run_ai


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="stop when nothing is waiting")
    args = ap.parse_args()
    Session = make_session()
    while True:
        with Session() as db:
            nxt = db.scalars(select(Archive).where(Archive.status.in_(["pending", "running"]))
                             .order_by(Archive.id).limit(1)).first()
        if nxt:
            print(f"Processing archive {nxt.id}", flush=True)
            process_archive(Session, nxt.id)
            with Session() as db:
                a = db.get(Archive, nxt.id)
                print(f"Archive {a.id}: {a.status} {a.error or ''}", flush=True)
        elif run_ai(Session, limit=1):
            continue
        elif args.once:
            return
        else:
            time.sleep(5)


if __name__ == "__main__":
    main()
