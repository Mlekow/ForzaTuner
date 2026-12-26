"""One FH6 setup experiment at a time. All settings are applied manually."""

from __future__ import annotations

# Hypotheses and the first discriminating check. The next setup experiment
# is computed separately, only after two unchanged passes agree.
CHECKS = {
    "quality": (
        "路面干扰或片段不完整",
        "排除手刹、碰撞、路肩及断帧，录全这个弯。",
        "Disturbed or partial pass. Capture the complete bend on a clean line.",
    ),
    "unclear": (
        "缺少稳定的单轴异常",
        "保持设定，同速复跑并核对游戏内手感。",
        "No stable single-axle pattern. Repeat with the same setup and speed.",
    ),
    "mixed": (
        "前后轴在不同阶段滑动",
        "把带刹和给油阶段分开验证，先改变一个踏板动作。",
        "Alternating axle slip. Isolate braking from throttle on the next pass.",
    ),
    "both": (
        "两轴同时滑动",
        "只降低入弯速度约 5 km/h，检查两轴侧滑是否一起减少。",
        "Both axles sliding. Test a 5 km/h slower entry.",
    ),
    "extension": (
        "车轮接近完全伸展，可能卸载",
        "避开路肩和坡顶复跑，核对内侧轮是否反复失去接地。",
        "Near full extension. Recheck unloading away from kerbs and crests.",
    ),
    "compression": (
        "问题轴压缩余量偏小",
        "先在平整路面复跑，核对该轮是否反复接近压缩极限。",
        "Little compression travel left. Check the same wheel on smooth pavement.",
    ),
    "travel": (
        "悬架接近行程极限",
        "先核对行程极限与侧滑发生的轮位和先后，单靠一次压缩不能认定触底。",
        "Check wheel and timing of travel limits. Compression alone cannot establish bottoming.",
    ),
    "shift": (
        "换挡或离合动作重叠",
        "固定挡位复跑，先排除扭矩中断与恢复的影响。",
        "Gear or clutch transition. Repeat in one gear to isolate torque changes.",
    ),
    "brake_slip": (
        "带刹转向时同轴纵向滑移偏高",
        "先核对 ABS，保持入弯速度并更平缓地松刹。纵向滑移不能单独证明抱死。",
        "Braking and lateral demand overlap. Check ABS and ease off the brake at matched speed. Lockup is not established.",
    ),
    "braking": (
        "带刹时开始侧滑",
        "把刹车点提前约 5 m，保持入弯点不变，再核对操作差异。",
        "Slip starts under braking. Try braking 5 m earlier at the same turn-in point.",
    ),
    "release": (
        "松刹与车身姿态变化重叠",
        "保持入弯速度，试着更渐进地松刹。",
        "Slip close to brake release. Ease off more progressively at the same speed.",
    ),
    "lift": (
        "收油后平衡变化",
        "先用相同挡位缓收油门，检查侧滑能否消失。",
        "Slip near lift-off. Try a smoother lift in the same gear.",
    ),
    "throttle": (
        "侧滑始于给油阶段",
        "同挡晚 0.2 秒给油。当前证据无法定位到问题轴的驱动锁止。",
        "Slip on throttle. Try picking up 0.2 s later. Drive locking on this axle is not isolated.",
    ),
    "inside_spin": (
        "内侧驱动轮可能空转",
        "保持挡位，渐进给油。确认内轮持续比外轮转得快，且没有压路肩。",
        "Possible inside wheelspin. Feed in power gradually and confirm higher inside wheel speed on a clean line.",
    ),
    "axle_spin": (
        "两只驱动轮同时纵滑",
        "同挡减缓给油，核对牵引力控制。两轮一起滑不能判断锁止方向。",
        "Both driven tires slip together. Soften throttle pickup and check traction control. Lock direction is unresolved.",
    ),
    "traction": (
        "纵向抓地或轮速证据不清",
        "检查轮速、辅助和给油曲线，先区分单轮与整轴滑移。",
        "Check wheel speeds, assists and throttle to separate single-wheel from axle slip.",
    ),
    "power_balance": (
        "动力下的轴间平衡变化",
        "同挡晚 0.2 秒给油。若问题只在施加驱动力后复现，再查该轴差速器。",
        "Power-on balance. Try throttle 0.2 s later in the same gear and verify the symptom is power-specific.",
    ),
    "balance": (
        "轻油过弯时单轴先失去抓地",
        "保持原设定与相似走线复跑，核对方向输入与车身转动。",
        "One axle loses grip at light throttle. Repeat with the same setup, line and inputs.",
    ),
}

# Each alternative explains what the observed pattern can and cannot isolate.
MECHANISMS = {
    "balance": (
        "轻油时纵向需求较低。该轴侧倾刚度偏高可能让左右轮负荷差增大，轮胎和走线也会影响结果。",
        "At light throttle, excess axle roll stiffness may increase left–right load transfer. Tires and line can look similar.",
    ),
    "inside_spin": (
        "内轮转得更快且单独打滑，可能是内轮减载，也可能是锁止不足。提高锁止会把更多驱动力交给另一轮，需防止整轴一起滑。",
        "Inside overspeed can reflect unloading or too little lock. More lock can also push the outer tire past its limit.",
    ),
    "axle_spin": (
        "左右轮都在高纵滑区，优先排查这一挡的驱动力需求。仅靠锁止重新分配扭矩，未必还有抓地余量。",
        "Both tires face high longitudinal demand. Redistributing drive torque may not restore lateral grip.",
    ),
    "power_balance": (
        "未见明显纵滑。加速时左右轮需要不同转速，锁止过强可能影响转弯，给油引起的载荷转移也能产生相似表现。",
        "No high longitudinal slip. Locking may restrict speed differentiation. Acceleration load transfer is an alternative.",
    ),
    "throttle": (
        "加速会改变前后轴负荷。若问题出在非驱动轴，直接改该轴的加速锁止没有依据。",
        "Acceleration changes axle loads. A non-driven axle has no power-lock setting to diagnose.",
    ),
    "lift": (
        "收油会改变前后轴负荷，驱动轴还可能受到发动机制动。先把收油动作与减速锁止的影响分开。",
        "Lift-off changes axle load and may introduce engine braking. Separate the input transient from coast locking.",
    ),
    "release": (
        "松刹会改变前后轴负荷。只有时间上的重合，无法单独定位到阻尼或刹车平衡。",
        "Brake release changes axle loading. Timing alone cannot isolate damping or brake bias.",
    ),
    "brake_slip": (
        "制动与转弯同时消耗抓地余量，当前轴的纵向滑移也偏高。先排查带刹幅度，再考虑制动力分配。",
        "Longitudinal and lateral demands overlap on the same axle. Check brake demand before bias.",
    ),
    "braking": (
        "制动时前轴要同时承担减速和转向，后轴负荷也会减少。没有单轴持续纵滑证据，暂不能定位刹车分配。",
        "Braking asks the front tires to decelerate and steer while unloading the rear. Bias is not isolated.",
    ),
    "compression": (
        "压缩行程接近用尽，颠簸可能造成轮胎负荷突变。也可能只是路面起伏，尚不能认定触底。",
        "Low travel reserve can produce abrupt tire load changes over bumps. This does not establish bottoming.",
    ),
    "extension": (
        "悬架接近完全伸展时，轮胎可能减载。此时单轮打滑也可能来自路面起伏。",
        "Near-full extension can indicate unloading. Road shape may explain an isolated wheel slipping.",
    ),
}
# The sign of a brake bias change is expressed as the share sent to the
# named axle, independent of the game's slider direction.
SETTINGS = {
    "arb": (
        "防倾杆",
        "anti-roll bar",
        "只试横向平衡，先保持弹簧和阻尼。",
        "Isolate roll balance. Hold springs and dampers.",
    ),
    "accel_up": (
        "差速器加速锁止",
        "acceleration lock",
        "只在内驱动轮单独空转时考虑增加锁止。若两轮一起滑，立即还原。",
        "More locking may curb isolated inside spin. Revert if both tires start slipping.",
    ),
    "accel_down": (
        "差速器加速锁止",
        "acceleration lock",
        "试着放松该轴左右轮的转速约束。若开始单轮空转，立即还原。",
        "Allow more wheel speed difference. Revert if inside spin emerges.",
    ),
    "coast": (
        "差速器减速锁止",
        "deceleration lock",
        "仅针对收油阶段，保持加速锁止与中央分配。",
        "Target lift-off only. Hold power lock and center split.",
    ),
    "brakes": (
        "制动力占比",
        "brake force share",
        "确认过载轴及游戏滑块方向后，减少该轴制动力占比。",
        "Verify the loaded axle and slider direction before reducing its share.",
    ),
    "height": (
        "车高",
        "ride height",
        "先确认实际行程不足。优先留出压缩空间，再评估弹簧。",
        "Verify a real travel constraint. Restore clearance before considering spring changes.",
    ),
}


def setting_for(cause, axis, driven):
    if cause == "balance":
        return "arb", -1
    if cause == "compression":
        return "height", 1
    if cause == "brake_slip":
        return "brakes", -1
    if driven and cause in ("inside_spin", "power_balance"):
        return ("accel_up", 2) if cause == "inside_spin" else ("accel_down", -2)
    if driven and cause == "lift":
        return "coast", 2 if axis == "rear" else -1
    return None


def priorities(dynamics):
    """Named hypotheses and checks only. Do not publish a slider change for one pass."""
    m = dynamics["motion"]
    cause = dynamics["cause"]
    title, action, english = CHECKS[cause]
    candidate = setting_for(cause, m["axis"], (dynamics.get("wheels") or {}).get("driven"))
    if m["state"] == "conflict":
        next_zh, next_en = (
            "轮胎和车身信号相反，先检查转向修正和走线。",
            "Conflicting motion. Inspect line and steering corrections first.",
        )
    elif m["state"] == "unavailable":
        next_zh, next_en = (
            "补齐可信的车身响应和持续侧滑记录，再判断调校。",
            "Capture reliable motion and sustained slip before testing settings.",
        )
    elif m["state"] != "supported":
        next_zh, next_en = (
            "车身响应尚未印证侧滑，先保留设定。",
            "Motion is inconclusive. Keep the current setup.",
        )
    elif cause == "lift" and not dynamics.get("entry_lift"):
        next_zh, next_en = (
            "收油位置较晚或伴随制动，先不按入弯问题调减速锁止。",
            "Late lift or overlapping brakes. Hold coast lock.",
        )
    elif candidate:
        name, en, note, note_en = SETTINGS[candidate[0]]
        axle = "前轴" if m["axis"] == "front" else "后轴"
        next_zh = f"原设定复跑仍一致，再查{axle}{name}。{note}"
        next_en = f"If repeated unchanged, inspect {m['axis']} {en}. {note_en}"
    else:
        next_zh, next_en = (
            "当前无法隔离到单个部件，先不改差速器、防倾杆或悬架。",
            "No component isolated. Hold differential, bars and suspension.",
        )
    heading, _, check = english.partition(". ")
    why_zh, why = MECHANISMS.get(cause, ("", ""))
    return {
        "title_zh": title,
        "title": heading,
        "why_zh": why_zh,
        "why": why,
        "first_zh": action,
        "first": check or english,
        "next_zh": next_zh,
        "next": next_en,
    }


def repeated_pattern(x, y, delta):
    """Stable symptom and context can repeat without isolating a component."""
    a, b = x.get("dynamics"), y.get("dynamics")
    if not a or not b or a["cause"] != b["cause"] or x.get("test") != y.get("test"):
        return False
    first, second = x.get("event"), y.get("event")
    if not first or not second or first["axis"] != second["axis"]:
        return False
    axis = first["axis"]
    if (
        axis not in ("front", "rear")
        or abs(first["distance_pct"] - second["distance_pct"]) > 10
        or abs(delta[axis + "_pp"]) > 10
        or abs(delta["exit_kmh"]) > 2
        or first["gear"] != second["gear"]
    ):
        return False
    return all(
        d["motion"]["state"] == "supported"
        and d["motion"]["axis"] == axis
        and d.get("wheels")
        and c["loss_ms"][axis] >= max(200, 0.2 * c["duration_ms"])
        and not c["event"]["preexisting"]
        for c, d in ((x, a), (y, b))
    )


def repeat_setting(x, y, drivetrain):
    """Only matched, unchanged, repeated patterns reach this gate."""
    if drivetrain not in ("FWD", "RWD", "AWD"):
        return None
    axis = x["event"]["axis"]
    driven = drivetrain in (("FWD", "AWD") if axis == "front" else ("RWD", "AWD"))
    candidate = setting_for(x["dynamics"]["cause"], axis, driven)
    if not candidate:
        return None
    key, step = candidate
    if key == "arb" and x.get("test") != "baseline":
        return None
    if key == "coast" and not all(c["dynamics"].get("entry_lift") for c in (x, y)):
        return None
    if key == "height":
        wheels = ("fl", "fr") if axis == "front" else ("rl", "rr")
        if not any(
            all(c["dynamics"]["wheels"]["durations_ms"][w + "_compressed"] >= 120 for c in (x, y))
            for w in wheels
        ):
            return None
    name, en, note, note_en = SETTINGS[key]
    return {
        "key": key,
        "axis": axis,
        "step": step,
        "unit": "click" if key == "height" else "game" if key == "arb" else "pp",
        "name_zh": name,
        "name": en,
        "note_zh": note,
        "note": note_en,
    }
