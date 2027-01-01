"""Check a proposed workstation name before creating the local registration."""
import argparse
import os
import secrets
import sys
from uuid import uuid4
import httpx
from shared.protocol import normalize_name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name', required=True)
    parser.add_argument('--server', required=True)
    parser.add_argument('--ca', required=True)
    args = parser.parse_args()
    try:
        name = normalize_name(args.name)
        with httpx.Client(base_url=args.server, verify=args.ca, timeout=20) as client:
            response = client.post('/api/v1/agents/name-check',
                headers={'X-Enrollment-Token': os.environ['FM_ENROLLMENT_TOKEN']},
                json={'device_uuid': str(uuid4()), 'device_name': name, 'credential': secrets.token_urlsafe(32)})
            response.raise_for_status()
            return 0 if response.json()['available'] else 3
    except (ValueError, KeyError, httpx.HTTPError) as exc:
        print(f'Không kiểm tra được tên máy: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
