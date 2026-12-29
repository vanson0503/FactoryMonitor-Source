"""Select an IPv4 address for a LAN server. An explicit SERVER_HOST takes precedence."""
import ipaddress
import socket

PRIVATE_LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def choose_address(route, addresses):
    candidates = []
    for value in [route, *addresses]:
        try:
            address = ipaddress.IPv4Address(value)
        except (ValueError, TypeError):
            continue
        if not (address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified):
            if address not in candidates:
                candidates.append(address)
    for address in candidates:
        if any(address in network for network in PRIVATE_LAN):
            return str(address)
    return str(candidates[0]) if candidates else None


def detect_address():
    route = None
    addresses = []
    try:
        # UDP connect selects a local route without sending a packet.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            route = sock.getsockname()[0]
    except OSError:
        pass
    try:
        import fcntl
        import struct
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for _, name in socket.if_nameindex():
                try:
                    request = struct.pack("256s", name.encode()[:15])
                    addresses.append(socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, request)[20:24]))
                except OSError:
                    continue
    except (ImportError, OSError, AttributeError):
        pass
    try:
        addresses.extend(item[4][0] for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    return choose_address(route, addresses)


if __name__ == "__main__":
    address = detect_address()
    if not address:
        raise SystemExit("No non-loopback IPv4 address found")
    print(address)
