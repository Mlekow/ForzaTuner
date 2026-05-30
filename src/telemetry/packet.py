"""
Forza Horizon 6 UDP Data Out — Packet structure definition
324 Bytes, Little-Endian Format
Reference: https://forza.net & Community documentation
"""
from __future__ import annotations
import struct
import json
import os
from dataclasses import dataclass, field

CAR_DB_PATH = os.path.join(os.path.dirname(__file__), 'cars.json')
CAR_DB: dict[str, str] = {}
try:
    if os.path.exists(CAR_DB_PATH):
        with open(CAR_DB_PATH, 'r', encoding='utf-8') as f:
            CAR_DB = json.load(f)
except Exception:
    pass


# full struct format string
# FH5/FH6 "Car Dash" extended format, refer to official documentation and community verification
# i=int32(4), I=uint32(4), f=float32(4), B=uint8(1), b=int8(1), H=uint16(2)
#
# Total fields:
# Sled part: 1i+1I+55f+4i = 4+4+220+16 = 244 bytes (offset 0~243)
# Car Dash extension: 17f+1H+6B+3b = 68+2+6+3 = 79 bytes (offset 244~322)
# padding = 1B → total 324 bytes
#
# Note: FH5 is "Sled" before offset 232 bytes, and "Car Dash" after offset 232
PACKET_FORMAT = "<" + (
    # ── Sled format (0~231, 232 bytes in total)─────────────────────────────
    "i"   # [0]  IsRaceOn                       off=0
    "I"   # [1]  TimestampMS                    off=4
    "f"   # [2]  EngineMaxRpm                   off=8
    "f"   # [3]  EngineIdleRpm                  off=12
    "f"   # [4]  CurrentEngineRpm               off=16
    "f"   # [5]  AccelerationX (m/s²)           off=20
    "f"   # [6]  AccelerationY                  off=24
    "f"   # [7]  AccelerationZ                  off=28
    "f"   # [8]  VelocityX (m/s)                off=32
    "f"   # [9]  VelocityY                      off=36
    "f"   # [10] VelocityZ                      off=40
    "f"   # [11] AngularVelocityX (rad/s)       off=44
    "f"   # [12] AngularVelocityY               off=48
    "f"   # [13] AngularVelocityZ               off=52
    "f"   # [14] Yaw                            off=56
    "f"   # [15] Pitch                          off=60
    "f"   # [16] Roll                           off=64
    "f"   # [17] NormSuspTravelFL (0~1)         off=68
    "f"   # [18] NormSuspTravelFR               off=72
    "f"   # [19] NormSuspTravelRL               off=76
    "f"   # [20] NormSuspTravelRR               off=80
    "f"   # [21] TireSlipRatioFL                off=84
    "f"   # [22] TireSlipRatioFR                off=88
    "f"   # [23] TireSlipRatioRL                off=92
    "f"   # [24] TireSlipRatioRR                off=96
    "f"   # [25] WheelRotSpeedFL (rad/s)        off=100
    "f"   # [26] WheelRotSpeedFR                off=104
    "f"   # [27] WheelRotSpeedRL                off=108
    "f"   # [28] WheelRotSpeedRR                off=112
    "i"   # [29] WheelOnRumbleStripFL           off=116
    "i"   # [30] WheelOnRumbleStripFR           off=120
    "i"   # [31] WheelOnRumbleStripRL           off=124
    "i"   # [32] WheelOnRumbleStripRR           off=128
    "f"   # [33] WheelInPuddleDepthFL           off=132
    "f"   # [34] WheelInPuddleDepthFR           off=136
    "f"   # [35] WheelInPuddleDepthRL           off=140
    "f"   # [36] WheelInPuddleDepthRR           off=144
    "f"   # [37] SurfaceRumbleFL                off=148
    "f"   # [38] SurfaceRumbleFR                off=152
    "f"   # [39] SurfaceRumbleRL                off=156
    "f"   # [40] SurfaceRumbleRR                off=160
    "f"   # [41] TireSlipAngleFL (rad)          off=164
    "f"   # [42] TireSlipAngleFR                off=168
    "f"   # [43] TireSlipAngleRL                off=172
    "f"   # [44] TireSlipAngleRR                off=176
    "f"   # [45] TireCombinedSlipFL             off=180
    "f"   # [46] TireCombinedSlipFR             off=184
    "f"   # [47] TireCombinedSlipRL             off=188
    "f"   # [48] TireCombinedSlipRR             off=192
    "f"   # [49] SuspTravelMetersFL (m)         off=196
    "f"   # [50] SuspTravelMetersFR             off=200
    "f"   # [51] SuspTravelMetersRL             off=204
    "f"   # [52] SuspTravelMetersRR             off=208
    "i"   # [53] CarOrdinal                     off=212
    "i"   # [54] CarClass                       off=216
    "i"   # [55] CarPerformanceIndex            off=220
    "i"   # [56] DrivetrainType                 off=224
    "i"   # [57] NumCylinders                   off=228
    "12x" # [Padding] FH4/FH5 Unknown bytes     off=232
    # ── Car Dash extension (244~323, 79 bytes in total)─────────────────────────
    "f"   # [58] PositionX (m)                  off=244
    "f"   # [59] PositionY                      off=248
    "f"   # [60] PositionZ                      off=252
    "f"   # [61] Speed (m/s)                    off=244
    "f"   # [62] Power (watts)                  off=248
    "f"   # [63] Torque (Nm)                    off=252
    "f"   # [64] TireTempFL (°C)                off=256
    "f"   # [65] TireTempFR                     off=260
    "f"   # [66] TireTempRL                     off=264
    "f"   # [67] TireTempRR                     off=268
    "f"   # [68] Boost                          off=272
    "f"   # [69] Fuel                           off=276
    "f"   # [70] DistanceTraveled               off=280
    "f"   # [71] BestLap                        off=284
    "f"   # [72] LastLap                        off=288
    "f"   # [73] CurrentLap                     off=292
    "f"   # [74] CurrentRaceTime                off=296
    "H"   # [75] LapNumber (uint16)             off=300
    "B"   # [76] RacePosition (uint8)           off=302
    "B"   # [77] Accel (uint8, 0-255)           off=303
    "B"   # [78] Brake (uint8, 0-255)           off=304
    "B"   # [79] Clutch (uint8, 0-255)          off=305
    "B"   # [80] HandBrake (uint8, 0-255)       off=306
    "B"   # [81] Gear (uint8)                   off=307
    "b"   # [82] Steer (int8, -127~127)         off=308
    "b"   # [83] NormalizedDrivingLine          off=309
    "b"   # [84] NormalizedAIBrakeDifference    off=322
    "1x"  # [Padding] Align to 324 bytes        off=323
    # ──FH5/FH6 additional fields (324~343, 20 bytes in total)───────────────────────
    "f"   # [85] TireWearFL                     off=324
    "f"   # [86] TireWearFR
    "f"   # [87] TireWearRL
    "f"   # [88] TireWearRR
    "i"   # [89] TrackOrdinal
)

PACKET_SIZE = struct.calcsize(PACKET_FORMAT)  # Should be 324 bytes


@dataclass
class WheelData:
    """Four rounds of data collection"""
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
    tire_wear: WheelData = field(default_factory=WheelData)
    wheel_rotation_speed: WheelData = field(default_factory=WheelData)
    suspension_travel_meters: WheelData = field(default_factory=WheelData)

    # --- Road surface ---
    wheel_on_rumble_strip: WheelData = field(default_factory=WheelData)
    wheel_in_puddle_depth: WheelData = field(default_factory=WheelData)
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
    accel: int = 0      # 0-255
    brake: int = 0      # 0-255
    clutch: int = 0     # 0-255
    hand_brake: int = 0 # 0-255
    gear: int = 0
    steer: int = 0      # -127 to 127

    track_ordinal: int = 0

    @property
    def speed_kmh(self) -> float:
        return self.speed_ms * 3.6

    @property
    def rpm_percent(self) -> float:
        if self.engine_max_rpm <= 0:
            return 0.0
        return (self.current_rpm - self.engine_idle_rpm) / (self.engine_max_rpm - self.engine_idle_rpm)

    @property
    def drivetrain_name(self) -> str:
        return {0: "FWD", 1: "RWD", 2: "AWD"}.get(self.drivetrain, "unknown")

    @property
    def car_class_name(self) -> str:
        return {0: "D", 1: "C", 2: "B", 3: "A", 4: "S1", 5: "S2", 6: "X"}.get(self.car_class, "?")

    @property
    def car_name(self) -> str:
        return CAR_DB.get(str(self.car_ordinal), f"未知车型 #{self.car_ordinal}")

    @property
    def g_force_lateral(self) -> float:
        """Lateral G force(positive=Turn left,Negative=Turn right)"""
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
                "pitch": round(self.pitch, 4),
                "roll": round(self.roll, 4),
            },
            "suspension": self.suspension_travel.to_dict(),
            "suspension_meters": self.suspension_travel_meters.to_dict(),
            "tire": {
                "slip_ratio": self.tire_slip_ratio.to_dict(),
                "slip_angle": self.tire_slip_angle.to_dict(),
                "combined_slip": self.tire_combined_slip.to_dict(),
                "temp": self.tire_temp.to_dict(),
                "wear": self.tire_wear.to_dict(),
            },
            "car": {
                "ordinal": self.car_ordinal,
                "name": self.car_name,
                "class": self.car_class_name,
                "pi": self.car_pi,
                "drivetrain": self.drivetrain_name,
                "cylinders": self.num_cylinders,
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
                "steer": self.steer,
            },
        }


def parse_packet(data: bytes) -> TelemetryData | None:
    """Parse UDP The data packet is TelemetryData Object """
    # Allows 324 (standard Dash) and 331 (some FH5 extensions)
    if len(data) not in (PACKET_SIZE, 324, 331):
        return None

    # If the received data packet is less than the length required by the format string, it will be automatically padded with 0s.
    if len(data) < PACKET_SIZE:
        data = data + b'\x00' * (PACKET_SIZE - len(data))
    elif len(data) > PACKET_SIZE:
        data = data[:PACKET_SIZE]

    try:
        # Unpack data
        v = struct.unpack(PACKET_FORMAT, data)
    except struct.error:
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
    t.wheel_in_puddle_depth = WheelData(v[33], v[34], v[35], v[36])
    t.surface_rumble = WheelData(v[37], v[38], v[39], v[40])

    t.tire_slip_angle = WheelData(v[41], v[42], v[43], v[44])
    t.tire_combined_slip = WheelData(v[45], v[46], v[47], v[48])
    t.suspension_travel_meters = WheelData(v[49], v[50], v[51], v[52])

    t.car_ordinal = v[53]
    t.car_class = v[54]
    t.car_pi = v[55]
    t.drivetrain = v[56]
    t.num_cylinders = v[57]

    t.position_x = v[58]
    t.position_y = v[59]
    t.position_z = v[60]
    t.speed_ms = v[61]
    t.power_watts = v[62]
    t.torque_nm = v[63]

    t.tire_temp = WheelData(v[64], v[65], v[66], v[67])
    t.boost = v[68]
    t.fuel = v[69]
    t.distance_traveled = v[70]
    t.best_lap = v[71]
    t.last_lap = v[72]
    t.current_lap = v[73]
    t.current_race_time = v[74]
    t.lap_number = v[75]
    t.race_position = v[76]
    t.accel = v[77]
    t.brake = v[78]
    t.clutch = v[79]
    t.hand_brake = v[80]
    t.gear = v[81]
    t.steer = v[82]
    # v[83] NormalizedDrivingLine
    # v[84] NormalizedAIBrakeDifference
    t.tire_wear = WheelData(v[85], v[86], v[87], v[88])
    t.track_ordinal = v[89]

    return t
