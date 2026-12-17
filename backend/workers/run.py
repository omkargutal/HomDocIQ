"""Background worker: runs the flows started in the dashboard, one at a time, oldest first.

The database is the queue until a cloud queue is added. Run one worker at a time: a run left
"running" (for example after a restart) is picked up again and continues where it stopped.
"""
import argparse
import time

from sqlalchemy import select

from backend.database.models import Base, Run, make_session
from backend.workers.flow_runner import execute_run


def next_run(Session):
    with Session() as db:
        return db.scalars(select(Run.id).where(Run.status.in_(["queued", "running", "stopping"]))
                          .order_by(Run.id).limit(1)).first()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="stop when nothing is waiting")
    args = ap.parse_args()
    Session = make_session()
    Base.metadata.create_all(Session.kw["bind"])
    print("Worker ready: waiting for flow runs from the dashboard", flush=True)
    while True:
        run_id = next_run(Session)
        if run_id:
            print(f"Run {run_id}: started", flush=True)
            print(f"Run {run_id}: {execute_run(Session, run_id)}", flush=True)
        elif args.once:
            return
        else:
            time.sleep(2)


if __name__ == "__main__":
    main()
