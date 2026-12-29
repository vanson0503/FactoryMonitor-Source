"""Create the offline metadata bridge used by PyAutoGUI on Linux.

The bundled python-xlib wheel supplies the Xlib module. PyAutoGUI's
Linux metadata requests the distribution name python3-Xlib instead.
"""
import argparse
import base64
import csv
import hashlib
import io
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    dist = "python3_xlib-0.0.0+factorymonitor.dist-info"
    files = {
        f"{dist}/METADATA": (
            "Metadata-Version: 2.1\nName: python3-xlib\n"
            "Version: 0.0.0+factorymonitor\n"
            "Summary: Offline dependency bridge for PyAutoGUI\n"
            "Requires-Dist: python-xlib==0.33\n\n"
        ).encode(),
        f"{dist}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: factorymonitor\n"
            "Root-Is-Purelib: true\nTag: py3-none-any\n"
        ).encode(),
    }
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        writer.writerow([name, f"sha256={digest}", len(data)])
    writer.writerow([f"{dist}/RECORD", "", ""])
    files[f"{dist}/RECORD"] = record.getvalue().encode()
    output = args.output / "python3_xlib-0.0.0+factorymonitor-py3-none-any.whl"
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            entry = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, data)
    print(output)


if __name__ == "__main__":
    main()
