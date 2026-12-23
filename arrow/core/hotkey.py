from collections.abc import Callable


def capture_listener(toggle: Callable[[], None]):
    """Toggle on release of standalone Ctrl+Alt, leaving longer shortcuts alone."""
    held: dict[int, str] = {}
    cancelled = False

    def handle(event):
        nonlocal cancelled
        if event.event_type == "down":
            name = (event.name or "").removeprefix("left ").removeprefix("right ")
            held[event.scan_code] = name
            if name not in ("ctrl", "alt") or len(held) > 2:
                cancelled = True
        elif event.event_type == "up" and event.scan_code in held:
            fire = not cancelled and set(held.values()) == {"ctrl", "alt"}
            del held[event.scan_code]
            if not held:
                cancelled = False
            if fire:
                cancelled = True
                toggle()

    return handle
