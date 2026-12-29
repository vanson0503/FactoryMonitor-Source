"""Prepare the pinned, offline Remote repository for the Server."""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.client_runtime import repository_files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    files = repository_files(args.source)
    target = args.target.resolve()
    target.mkdir(parents=True, exist_ok=False)
    try:
        for name in files:
            output = target / name
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.source / name, output)
        repository_files(target)
    except BaseException:
        shutil.rmtree(target)
        raise
    print("Prepared verified Remote dependencies:", target)


if __name__ == "__main__":
    main()
