"""Synthetic same-route controls for A/B/A tests only, with no simulated setup physics."""

import struct

from tests.test_replay import lap_packet


def aba_packet(ms: int, variant: str = "a") -> bytes:
    """Keep the original 15 s lap and clock. A single right turn is the test target."""
    if variant not in ("a", "b", "worse", "cost", "silent", "shifted", "noisy_a", "marginal"):
        raise ValueError("Unknown synthetic A/B/A variant")
    t = ms % 15000
    packet = bytearray(lap_packet(ms))
    if variant in ("worse", "noisy_a") and 4900 <= t < (5350 if variant == "worse" else 5025):
        struct.pack_into("<2f", packet, 164, 1.3, 1.3)
    elif variant in ("b", "cost", "silent", "shifted", "marginal"):
        # Limit front-axle slip without changing the fixed-gate time or yaw response.
        start = {"silent": 3150, "marginal": 4700}.get(variant, 3650)
        if start <= t < 4900:
            struct.pack_into("<2f", packet, 164, 0.7, 0.7)
        if variant == "cost" and 4100 <= t < 4500:
            struct.pack_into("<2f", packet, 172, 1.4, 1.4)
        if variant == "shifted" and 4150 <= t < 4950:
            packet[320] += 40
    return bytes(packet)
