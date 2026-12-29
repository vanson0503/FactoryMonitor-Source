import argparse
from datetime import timedelta
from sqlalchemy import delete
from .config import Settings
from .database import Metric, Session, database, now


def main():
    parser = argparse.ArgumentParser(description="Quản trị FactoryMonitor")
    sub = parser.add_subparsers(dest="command", required=True)
    prune = sub.add_parser("prune")
    prune.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    engine, sessions = database(Settings().database_url)
    try:
        with sessions() as d:
            if args.days < 1:
                parser.error("Số ngày phải lớn hơn 0")
            cutoff = now() - timedelta(days=args.days)
            result = d.execute(delete(Metric).where(Metric.created_at < cutoff))
            d.execute(delete(Session).where(Session.expires_at < now()))
            d.commit()
            print(f"Đã xóa {result.rowcount} mẫu metrics cũ")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
