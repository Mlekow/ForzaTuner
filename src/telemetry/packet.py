"""FH6 Data Out. See https://support.forza.net/hc/en-us/articles/51744149102611"""

from __future__ import annotations

import json
import logging
import math
import os
import struct
from dataclasses import dataclass, field

CAR_DB_PATH = os.path.join(os.path.dirname(__file__), "cars.json")
CAR_DB: dict[str, str] = {}
try:
    if os.path.exists(CAR_DB_PATH):
        with open(CAR_DB_PATH, "r", encoding="utf-8") as f:
            CAR_DB = json.load(f)
except (OSError, ValueError) as exc:
    logging.getLogger(__name__).warning("Cannot load optional car names: %s", exc)


# Little-endian, fixed layout. Do not pad/truncate packets from other titles.
# All per-wheel groups use FL, FR, RL, RR order.
PACKET_FORMAT = (
    "<iI3f"  #   0  state, clock, engine
    "12f"  #  20  acceleration, velocity, angular velocity, orientation
    "12f"  #  68  compression, slip ratio, wheel speed
    "8i"  # 116  rumble strip and puddle flags
    "16f"  # 148  rumble, normalized slip angle, combined slip, travel (m)
    "5i"  # 212  car ordinal, class, PI, drivetrain, cylinders
    "I2f"  # 232  group, smashable velocity loss and mass
    "6f"  # 244  world position, speed, power, torque
    "4f"  # 268  tire temperatures
    "7f"  # 284  boost, fuel, distance, lap/race times
    "H6B3b1x"  # 312  lap, position, pedals, gear, steering, assists, padding
)
_PACKET = struct.Struct(PACKET_FORMAT)
PACKET_SIZE = _PACKET.size
assert PACKET_SIZE == 324


@dataclass
class WheelData:
    """Values in FL, FR, RL, RR order."""

    fl: float = 0.0
    fr: float = 0.0
    rl: float = 0.0
    rr: float = 0.0

    def to_dict(self) -> dict:
        return {"fl": self.fl, "fr": self.fr, "rl": self.rl, "rr": self.rr}

    def avg(self) -> float:
        return (self.fl + self.fr + self.rl + self.rr) / 4

    def front_avg(self) -> float:
        return (self.fl + self.fr) / 2

    def rear_avg(self) -> float:
        return (self.rl + self.rr) / 2


@dataclass
class TelemetryData:
    """Parsed complete telemetry data"""

    # ---Basic status ---
    is_race_on: int = 0
    timestamp_ms: int = 0

    # ---Engine---
    engine_max_rpm: float = 0.0
    engine_idle_rpm: float = 0.0
    current_rpm: float = 0.0

    # ---Kinematics ---
    acceleration_x: float = 0.0
    acceleration_y: float = 0.0
    acceleration_z: float = 0.0
    velocity_x: float = 0.0
    velocity_y: float = 0.0
    velocity_z: float = 0.0
    angular_velocity_x: float = 0.0
    angular_velocity_y: float = 0.0
    angular_velocity_z: float = 0.0
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0

    # --- Suspension (normalized 0.0~1.0) ---
    suspension_travel: WheelData = field(default_factory=WheelData)

    # --- tire ---
    tire_slip_ratio: WheelData = field(default_factory=WheelData)
    tire_slip_angle: WheelData = field(default_factory=WheelData)
    tire_combined_slip: WheelData = field(default_factory=WheelData)
    tire_temp: WheelData = field(default_factory=WheelData)
    # FH6 has no wear or track ID. Do not manufacture zero readings.
    tire_wear: None = None
    wheel_rotation_speed: WheelData = field(default_factory=WheelData)
    suspension_travel_meters: WheelData = field(default_factory=WheelData)

    # --- Road surface ---
    wheel_on_rumble_strip: WheelData = field(default_factory=WheelData)
    wheel_in_puddle: WheelData = field(default_factory=WheelData)
    surface_rumble: WheelData = field(default_factory=WheelData)

    # --- Vehicle information ---
    car_ordinal: int = 0
    car_class: int = 0
    car_pi: int = 0
    drivetrain: int = 0  # 0=FWD, 1=RWD, 2=AWD
    num_cylinders: int = 0

    # --- Location ---
    position_x: float = 0.0
    position_y: float = 0.0
    position_z: float = 0.0

    # ---Performance ---
    speed_ms: float = 0.0
    power_watts: float = 0.0
    torque_nm: float = 0.0
    boost: float = 0.0
    fuel: float = 0.0

    # --- Lap time ---
    best_lap: float = 0.0
    last_lap: float = 0.0
    current_lap: float = 0.0
    current_race_time: float = 0.0
    lap_number: int = 0
    race_position: int = 0
    distance_traveled: float = 0.0

    # --- Driving input ---
    accel: int = 0  # 0-255
    brake: int = 0  # 0-255
    clutch: int = 0  # 0-255
    hand_brake: int = 0  # 0-255
    gear: int = 0
    steer: int = 0  # -127 to 127

    car_group: int = 0
    smashable_vel_diff: float = 0.0
    smashable_mass: float = 0.0

    @property
    def gear_state(self) -> str:
        """Keep the original U8. The protocol does not document an enum for code 11."""
        if self.gear == 11:
            return "possible_shift"
        if self.gear == 0:
            return "reverse"
        return "forward" if 1 <= self.gear <= 10 else "unknown"

    @property
    def speed_kmh(self) -> float:
        return self.speed_ms * 3.6

    @property
    def rpm_percent(self) -> float:
        if self.engine_max_rpm <= self.engine_idle_rpm:
            return 0.0
        return (self.current_rpm - self.engine_idle_rpm) / (self.engine_max_rpm - self.engine_idle_rpm)

    @property
    def drivetrain_name(self) -> str:
        return {0: "FWD", 1: "RWD", 2: "AWD"}.get(self.drivetrain, "unknown")

    @property
    def car_class_name(self) -> str:
        return {0: "D", 1: "C", 2: "B", 3: "A", 4: "S1", 5: "S2", 6: "R", 7: "X"}.get(
            self.car_class, "?"
        )

    @property
    def car_name(self) -> str:
        return CAR_DB.get(str(self.car_ordinal), f"未知车型 #{self.car_ordinal}")

    @property
    def g_force_lateral(self) -> float:
        """Local acceleration in g, positive to the right."""
        return self.acceleration_x / 9.81

    @property
    def g_force_longitudinal(self) -> float:
        """Longitudinal G force(positive=accelerate,Negative=brake)"""
        return self.acceleration_z / 9.81

    def to_dict(self) -> dict:
        return {
            "is_race_on": self.is_race_on,
            "timestamp_ms": self.timestamp_ms,
            "engine": {
                "max_rpm": self.engine_max_rpm,
                "idle_rpm": self.engine_idle_rpm,
                "current_rpm": self.current_rpm,
                "rpm_percent": round(self.rpm_percent, 3),
            },
            "motion": {
                "speed_kmh": round(self.speed_kmh, 1),
                "speed_ms": round(self.speed_ms, 2),
                "g_lateral": round(self.g_force_lateral, 3),
                "g_longitudinal": round(self.g_force_longitudinal, 3),
                "yaw": round(self.yaw, 4),
                "yaw_rate_rad_s": round(self.angular_velocity_y, 6),
                "velocity_x_ms": round(self.velocity_x, 4),
                "velocity_z_ms": round(self.velocity_z, 4),
                "pitch": round(self.pitch, 4),
                "roll": round(self.roll, 4),
            },
            "suspension": self.suspension_travel.to_dict(),
            "suspension_meters": self.suspension_travel_meters.to_dict(),
            "tire": {
                "slip_ratio": self.tire_slip_ratio.to_dict(),
                "wheel_speed_rad_s": self.wheel_rotation_speed.to_dict(),
                "slip_angle": self.tire_slip_angle.to_dict(),
                "combined_slip": self.tire_combined_slip.to_dict(),
                "temp": self.tire_temp.to_dict(),
                "wear": None,
                "temp_unit": "C",
                "slip_unit": "normalized",
            },
            "car": {
                "ordinal": self.car_ordinal,
                "name": self.car_name,
                "class": self.car_class_name,
                "pi": self.car_pi,
                "drivetrain": self.drivetrain_name,
                "cylinders": self.num_cylinders,
                "group": self.car_group,
            },
            "performance": {
                "power_kw": round(self.power_watts / 1000, 1),
                "power_hp": round(self.power_watts / 745.7, 1),
                "torque_nm": round(self.torque_nm, 1),
                "boost": round(self.boost, 2),
                "fuel": round(self.fuel, 2),
            },
            "lap": {
                "number": self.lap_number,
                "best": self.best_lap,
                "last": self.last_lap,
                "current": self.current_lap,
                "race_time": self.current_race_time,
                "position": self.race_position,
            },
            "input": {
                "accel": self.accel,
                "brake": self.brake,
                "clutch": self.clutch,
                "hand_brake": self.hand_brake,
                "gear": self.gear,
                "gear_state": self.gear_state,
                "steer": self.steer,
            },
        }


def parse_packet(data: bytes) -> TelemetryData | None:
    """Decode an FH6 packet. Temperatures are °C throughout the application."""
    if len(data) != PACKET_SIZE:
        return None
    v = _PACKET.unpack(data)
    if v[0] not in (0, 1) or not all(map(math.isfinite, v)):
        return None

    t = TelemetryData()
    t.is_race_on = v[0]
    t.timestamp_ms = v[1]
    t.engine_max_rpm = v[2]
    t.engine_idle_rpm = v[3]
    t.current_rpm = v[4]
    t.acceleration_x = v[5]
    t.acceleration_y = v[6]
    t.acceleration_z = v[7]
    t.velocity_x = v[8]
    t.velocity_y = v[9]
    t.velocity_z = v[10]
    t.angular_velocity_x = v[11]
    t.angular_velocity_y = v[12]
    t.angular_velocity_z = v[13]
    t.yaw = v[14]
    t.pitch = v[15]
    t.roll = v[16]

    t.suspension_travel = WheelData(v[17], v[18], v[19], v[20])
    t.tire_slip_ratio = WheelData(v[21], v[22], v[23], v[24])
    t.wheel_rotation_speed = WheelData(v[25], v[26], v[27], v[28])

    t.wheel_on_rumble_strip = WheelData(v[29], v[30], v[31], v[32])
    t.wheel_in_puddle = WheelData(v[33], v[34], v[35], v[36])
    t.surface_rumble = WheelData(v[37], v[38], v[39], v[40])

    t.tire_slip_angle = WheelData(v[41], v[42], v[43], v[44])
    t.tire_combined_slip = WheelData(v[45], v[46], v[47], v[48])
    t.suspension_travel_meters = WheelData(v[49], v[50], v[51], v[52])

    t.car_ordinal = v[53]
    t.car_class = v[54]
    t.car_pi = v[55]
    t.drivetrain = v[56]
    t.num_cylinders = v[57]

    t.car_group, t.smashable_vel_diff, t.smashable_mass = v[58:61]
    t.position_x, t.position_y, t.position_z = v[61:64]
    t.speed_ms, t.power_watts, t.torque_nm = v[64:67]
    # The support page omits the temperature unit. Community FH6 captures
    # report Fahrenheit (references and calibration procedure in QUICKSTART).
    t.tire_temp = WheelData(*((f - 32) / 1.8 if f else 0.0 for f in v[67:71]))
    t.boost, t.fuel, t.distance_traveled = v[71:74]
    t.best_lap, t.last_lap, t.current_lap, t.current_race_time = v[74:78]
    t.lap_number, t.race_position = v[78:80]
    t.accel, t.brake, t.clutch, t.hand_brake, t.gear, t.steer = v[80:86]
    return t
