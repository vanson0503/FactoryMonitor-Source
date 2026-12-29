_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
_RESERVED.update(prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³")


def valid_relative(path):
    if not path or len(path) > 512 or "\\" in path or ":" in path or any(ord(c) < 32 for c in path):
        return False
    return all(part not in ("", ".", "..") and not part.endswith((" ", "."))
               and part.split(".", 1)[0].rstrip(" ").upper() not in _RESERVED
               for part in path.split("/"))


def valid_machine_path(path):
    """Virtual absolute path: C:/folder on Windows or /folder on Linux."""
    if not isinstance(path, str) or len(path) > 512:
        return False
    if path == "/":
        return True
    if path.startswith("/"):
        return valid_relative(path[1:])
    if len(path) >= 3 and path[0] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz" and path[1:3] == ":/":
        return len(path) == 3 or valid_relative(path[3:])
    return False
