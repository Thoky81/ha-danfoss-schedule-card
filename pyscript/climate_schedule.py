"""
Climate week schedule backend for `custom:danfoss-schedule-card`
Danfoss Ally (eTRV0100 / 014G2461) via ZHA and/or Zigbee2MQTT.

- Master copy of every schedule lives in /config/climate_schedules.json
  and is mirrored to `pyscript.climate_schedule_<id>` for the card.
- mode "native": schedule is written INTO the valves (ZCL Thermostat
  SetWeeklySchedule) -> valves run on their own, even without HA/Zigbee.
  Each valve is detected as ZHA (zha.issue_zigbee_cluster_command) or
  Zigbee2MQTT (mqtt.publish to <base_topic>/<ieee>/set), so one schedule
  can mix both.
  Re-pushed automatically when a valve comes back from `unavailable`
  (the Ally loses its schedule after a battery change / OTA), and every
  night at 03:15 only if the schedule has nightly_resync enabled.
- mode "ha": HA sets climate.set_temperature at each block change
  (fallback if the on-valve schedule misbehaves).
- clock: ZHA does not set the Danfoss clock, so the valves can run in UTC or
  without daylight saving time and switch blocks hours late. Before every
  programming (if not done in the last 20 h) and once a day (one valve at a
  time) the backend writes the valve's Time cluster like Zigbee2MQTT does.
  ZHA writes one attribute per Zigbee message, so only what the valve doesn't
  have yet is sent: normally just the time (zone/DST rules change ~once a
  year; a battery change resets them). Best effort: a failed clock write
  never fails or retries the schedule programming.
  A valve can also restart without going `unavailable` (brown-out, a knock)
  and come back without a clock. When its ZHA software error sensor reports
  "invalid clock information", the clock is written again (full, with zone and
  DST rules) and the mode is checked - after a 2 min pause, then at most 4
  retries 10/30/60/180 min apart while the error stays, and no new attempt
  for 6 h after that, so a valve that keeps reporting it isn't flooded.
- mode check: after a firmware update, a reset or a change in the valve's
  menu the Ally can be back in setpoint mode. It still has the schedule in
  memory but ignores it and holds the last setpoint for days. Once a day
  (after the clock sync, one valve at a time) every native valve is asked
  for programming_operation_mode; a valve with the schedule bit off is
  re-programmed (ZHA: attribute read, Zigbee2MQTT: its mode entity).
- presence: while one of the chosen persons is home (after a delay, default
  30 min both ways, so short flips of the tracking don't move the valves;
  or immediately with "Home today"),
  blocks of the chosen presets (e.g. Away) are raised to another preset
  (e.g. Comfort) - only ever raised, a boost has priority.
- boost: all valves of a schedule get a temporary setpoint for N minutes
  (or until the next block change, or until it is cancelled), then go back
  to the schedule.

pyscript config (configuration.yaml):
  pyscript:
    allow_all_imports: true
    hass_is_global: true
"""
import json
import os
import re
from datetime import datetime, timedelta

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

STORE = "/config/climate_schedules.json"
ENTITY_PREFIX = "pyscript.climate_schedule_"
ENDPOINT = 1                 # Danfoss Ally thermostat endpoint
THERMOSTAT = 513             # 0x0201
TIME_CLUSTER = 10            # 0x000A, the valve's own clock
# write order: zone and DST rules first, the time itself last
TIME_ATTRS = [("time_zone", 2), ("dst_start", 3), ("dst_end", 4), ("dst_shift", 5), ("time_status", 1), ("time", 0)]
TIME_SYNC = "cron(5 3 * * *)"   # daily clock sync for ZHA valves (Z2M does its own)
TIME_SYNC_GAP = 15             # s between valves in the daily sync: one at a time, not a burst
CLOCK_RESYNC_H = 20            # before programming, a valve's clock is set only if it wasn't in this many hours
CMD_SET_WEEKLY = 1           # SetWeeklySchedule
CMD_CLEAR_WEEKLY = 3         # ClearWeeklySchedule
ATTR_PROG_MODE = 0x0025      # programming_operation_mode, bit0 = schedule
SLOTS = 48                   # 30-minute cells
SLOT_MIN = 30
MAX_BLOCKS = 6               # Danfoss: 6 transitions per day
DAY_BITS = [2, 4, 8, 16, 32, 64, 1]  # Mon..Sun -> ZCL SeqDayOfWeek (Sun = bit0)
RETRIES = 2                  # quick attempts per valve (30 s apart) before the later retries take over
STARTUP_GRACE = 600         # s after start in which "valve came back" is a restart, not a battery change
BULK_WINDOW = 180            # s: valves coming back this close together = the Zigbee network reconnected
BULK_MIN = 3                 # this many valves back at once is a network event, not a battery change
RETRY_LATER = [15, 60, 180]  # min: a valve that failed all attempts is tried again later (sleepy valves on weak links)
RETRY_WAIT = 30              # s between attempts, gives the mesh time to find a route again
CLOCK_FIX_DELAY = 120        # s after "invalid clock information" before the first write: a restarted valve settles first
CLOCK_FIX_VERIFY = 300       # s after a write to wait for the valve to report the error cleared
CLOCK_FIX_RETRY = [10, 30, 60, 180]  # min between further writes while the error stays (5 writes at most)
CLOCK_FIX_COOLDOWN_H = 6     # h after a fix run (cleared or given up) in which the same valve is left alone
DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Z2M_DEFAULT_BASE = "zigbee2mqtt"
Z2M_OPER_MODES = {0: "setpoint", 1: "schedule", 3: "schedule_with_preheat", 4: "eco"}
Z2M_GAP = 12                 # s per message: longer than Z2M's 10 s command timeout, so a failure is reported before the next one
Z2M_CONFIRM_TRIES = 8        # x 5 s waiting for the valve to report the new programming_operation_mode
NIGHTLY_RESYNC = "cron(15 3 * * *)"

SCHEDULES = {}
STARTED_AT = None
AVAIL_TRIGGERS = {}
LOG_TRIGGERS = {}
PERSON_TRIGGERS = {}
COMEBACKS = {}               # eid -> when it last came back from unavailable
CLOCK_TRIGGERS = {}
CLOCK_FIXED = {}             # eid -> when its last clock fix run ended
Z2M_ERRORS = {}              # ieee / friendly name -> last failure Z2M reported on <base>/bridge/logging
HA_LAST = {}


# ---------------------------------------------------------------- storage
@pyscript_compile
def _read_store(path):
    import json, os
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pyscript_compile
def _write_store(path, text):
    # Own temp file per save: two saves running at the same moment used to share
    # "<path>.tmp", so the second os.replace() found it already moved (FileNotFoundError).
    # os.replace() is atomic, so the last save wins and the file is never half-written.
    import os, tempfile
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@pyscript_compile
def _zigbee_time(tzname):
    """ZCL Time cluster values for the local zone, like zigbee-herdsman's getTimeClusterAttributes."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tzname)
    epoch = datetime(2000, 1, 1, tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)

    def off(dt):
        return dt.astimezone(tz).utcoffset()

    def change(a, b):  # first second in (a, b] with a different offset than a
        oa = off(a)
        while b - a > timedelta(seconds=1):
            m = a + (b - a) / 2
            if off(m) == oa:
                a = m
            else:
                b = m
        return b

    def zsec(dt):
        return int((dt - epoch).total_seconds())

    y = now.year
    jan, jul, dec = (datetime(y, 1, 1, tzinfo=timezone.utc), datetime(y, 7, 1, tzinfo=timezone.utc),
                     datetime(y, 12, 31, 23, 59, tzinfo=timezone.utc))
    std, dst = min(off(jan), off(jul)), max(off(jan), off(jul))
    out = {"time": zsec(now), "time_status": 0x02, "time_zone": int(std.total_seconds()),
           "dst_start": 0xFFFFFFFF, "dst_end": 0xFFFFFFFF, "dst_shift": 0}
    if std != dst:
        if off(jan) == std:  # northern hemisphere: summer time inside the year
            start, end = change(jan, jul), change(jul, dec)
        elif now < change(jan, jul):  # southern, still in the summer that began last year
            start, end = change(datetime(y - 1, 7, 1, tzinfo=timezone.utc), datetime(y - 1, 12, 31, 23, 59, tzinfo=timezone.utc)), change(jan, jul)
        else:
            start, end = change(jul, dec), change(datetime(y + 1, 1, 1, tzinfo=timezone.utc), datetime(y + 1, 7, 1, tzinfo=timezone.utc))
        out.update(dst_start=zsec(start), dst_end=zsec(end) - 1, dst_shift=int((dst - std).total_seconds()))
    return out


def save_store():
    # Serialize here, on the event loop: dumping SCHEDULES in the executor thread could
    # race with a schedule being changed at the same time.
    task.executor(_write_store, STORE, json.dumps(SCHEDULES, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------- helpers
def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def ent_id(c):
    return c["entity"] if isinstance(c, dict) else c


def day_blocks(day, presets, lo=None, hi=None):
    """'000022..' (48 chars) -> [(start_minute, temp), ...] merged by temperature.
    lo/hi: the valve's own setpoint limits; blocks that become equal after limiting merge."""
    out = []
    for i in range(SLOTS):
        t = float(presets[int(day[i])]["temp"])
        if hi is not None:
            t = min(t, hi)
        if lo is not None:
            t = max(t, lo)
        if not out or out[-1][1] != t:
            out.append((i * SLOT_MIN, t))
    return out


def validate(presets, days):
    if not isinstance(presets, list) or not presets:
        return "presets must be a non-empty list"
    if not isinstance(days, list) or len(days) != 7:
        return "days must be a list of 7 strings (Mon..Sun)"
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for d in range(7):
        day = days[d]
        if not isinstance(day, str) or len(day) != SLOTS:
            return f"{names[d]}: expected {SLOTS} slots"
        for ch in day:
            if not ch.isdigit() or int(ch) >= len(presets):
                return f"{names[d]}: unknown preset '{ch}'"
        n = len(day_blocks(day, presets))
        if n > MAX_BLOCKS:
            return f"{names[d]} has {n} blocks, Danfoss allows max {MAX_BLOCKS}"
    return None


def resolve_target(c):
    """-> ("zha", ieee) | ("z2m", ieee or friendly name) | (None, reason)"""
    if isinstance(c, dict) and c.get("ieee"):
        return "zha", c["ieee"]
    if isinstance(c, dict) and c.get("z2m"):
        return "z2m", c["z2m"]
    ent = er.async_get(hass).async_get(ent_id(c))
    if ent is None or ent.device_id is None:
        return None, "entity has no device"
    dev = dr.async_get(hass).async_get(ent.device_id)
    if dev is None:
        return None, "device not found"
    for ident in dev.identifiers:
        if ident[0] == "zha":
            return "zha", ident[1]
        if ident[0] == "mqtt" and str(ident[1]).startswith("zigbee2mqtt_0x"):
            return "z2m", ident[1][len("zigbee2mqtt_"):]  # Z2M accepts the IEEE address as topic name
    return None, "not a ZHA or Zigbee2MQTT device"


def day_groups(s, lo=None, hi=None):
    """identical days -> one command: {json(blocks): [day indexes]}"""
    groups = {}
    for d in range(7):
        key = json.dumps(day_blocks(s["days"][d], s["presets"], lo, hi))
        groups.setdefault(key, []).append(d)
    return groups


def publish(sid):
    s = SCHEDULES[sid]
    status = s.get("status", {})
    if s.get("mode") == "ha":
        overall = "ha"
    elif any([v.get("state") == "error" for v in status.values()]):
        overall = "error"
    elif any([v.get("state") == "pending" for v in status.values()]):
        overall = "pending"
    elif status:
        overall = "ok"
    else:
        overall = "unknown"
    # deep copy: SCHEDULES is mutated in place later, and HA diffs new vs old attributes
    # before pushing them to the frontend; a shared dict would make every update look unchanged
    attrs = json.loads(json.dumps({
        "friendly_name": f"Climate schedule {s.get('title', sid)}",
        "icon": "mdi:calendar-clock",
        "title": s.get("title", sid),
        "climates": s["climates"],
        "presets": s["presets"],
        "days": s["days"],
        "mode": s.get("mode", "native"),
        "oper_mode": s.get("oper_mode", 1),
        "z2m_base_topic": s.get("z2m_base_topic", Z2M_DEFAULT_BASE),
        "nightly_resync": bool(s.get("nightly_resync")),
        "status": status,
        "updated": s.get("updated"),
        "boost": s.get("boost"),
        "presence": s.get("presence") or {},
        "presence_state": s.get("presence_state") or {},
        "home_today": s.get("home_today") == datetime.now().date().isoformat(),
    }))
    state.set(ENTITY_PREFIX + sid, overall, new_attributes=attrs)


def set_status(sid, eid, st, msg="", nxt=None):
    entry = {"state": st, "at": now_iso(), "msg": msg}
    if nxt:
        entry["next"] = nxt  # kept out of msg so alerts don't treat every retry as a new problem
    SCHEDULES[sid].setdefault("status", {})[eid] = entry
    publish(sid)


def is_unavailable(eid):
    try:
        return state.get(eid) == "unavailable"
    except NameError:
        return True


# ---------------------------------------------------------------- ZHA
def zha_cmd(ieee, command, params=None):
    # ZHA requires `params` (or `args`) even for commands without fields, e.g. ClearWeeklySchedule
    service.call(
        "zha", "issue_zigbee_cluster_command", blocking=True,
        ieee=ieee, endpoint_id=ENDPOINT, cluster_id=THERMOSTAT, cluster_type="in",
        command=command, command_type="server", params=params or {},
    )


CLOCK_RULES = ("time_zone", "dst_start", "dst_end", "dst_shift")


COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
DEFAULT_COLOR = "#888888"


def safe_color(c):
    """Preset colours end up in the card's style attributes: store only #hex colours."""
    c = str(c or "").strip()
    return c if COLOR_RE.match(c) else DEFAULT_COLOR


def clock_rec(sid, eid):
    return (SCHEDULES.get(sid, {}).get("clock") or {}).get(eid) or {}


def clock_due(sid, eid):
    at = clock_rec(sid, eid).get("at")
    return not at or (datetime.now() - datetime.fromisoformat(at)).total_seconds() > CLOCK_RESYNC_H * 3600


def sync_time_zha(sid, eid, ieee):
    """Each attribute is one Zigbee message with ZHA: write the zone/DST rules only when the valve
    doesn't have them yet (first time, after a battery change, a new year's DST dates), then the time."""
    # ZoneInfo may read the zone file from disk: off the event loop, like the store reads/writes
    vals = task.executor(_zigbee_time, str(hass.config.time_zone))
    rec = clock_rec(sid, eid)
    todo = [(n, a) for n, a in TIME_ATTRS if n in CLOCK_RULES and rec.get(n) != vals[n]]
    if todo or not rec.get("status"):
        todo.append(("time_status", 1))
    todo.append(("time", 0))
    for name, attr in todo:
        value = task.executor(_zigbee_time, str(hass.config.time_zone))["time"] if name == "time" else vals[name]  # time: fresh
        service.call(
            "zha", "set_zigbee_cluster_attribute", blocking=True,
            ieee=ieee, endpoint_id=ENDPOINT, cluster_id=TIME_CLUSTER,
            cluster_type="in", attribute=attr, value=value,
        )
    new = {n: vals[n] for n in CLOCK_RULES}
    new.update(status=True, at=now_iso(), writes=len(todo))
    SCHEDULES[sid].setdefault("clock", {})[eid] = new


def program_zha(sid, s, eid, ieee, groups):
    # a wrong valve clock makes a correct schedule switch at the wrong hour - but the clock is best
    # effort: a timeout here must not fail (and retry) the programming, which is what matters
    if clock_due(sid, eid):
        try:
            sync_time_zha(sid, eid, ieee)
        except Exception as e:
            log.warning(f"climate_schedule {sid}: clock sync failed on {eid}, schedule sent anyway: {type(e).__name__} {e}")
    zha_cmd(ieee, CMD_CLEAR_WEEKLY)
    task.sleep(1)
    for key, days in groups.items():
        blocks = json.loads(key)
        values = []
        for b in blocks:
            values.append(int(b[0]))                 # minutes after midnight
            values.append(int(round(b[1] * 100)))    # setpoint, 0.01 °C
        bits = 0
        for d in days:
            bits |= DAY_BITS[d]
        zha_cmd(ieee, CMD_SET_WEEKLY, {
            "num_transitions_for_sequence": len(blocks),
            "day_of_week_for_sequence": bits,
            "mode_for_sequence": 1,                  # heat
            "values": values,
        })
        task.sleep(1)
    service.call(
        "zha", "set_zigbee_cluster_attribute", blocking=True,
        ieee=ieee, endpoint_id=ENDPOINT, cluster_id=THERMOSTAT,
        cluster_type="in", attribute=ATTR_PROG_MODE,
        value=int(s.get("oper_mode", 1)),
    )


# ---------------------------------------------------------------- Zigbee2MQTT
def z2m_set(s, device, payload):
    base = s.get("z2m_base_topic") or Z2M_DEFAULT_BASE
    service.call("mqtt", "publish", blocking=True, topic=f"{base}/{device}/set", payload=json.dumps(payload))


def z2m_oper_mode(value):
    return Z2M_OPER_MODES.get(int(value), "schedule")


def z2m_get(s, device, key):
    base = s.get("z2m_base_topic") or Z2M_DEFAULT_BASE
    service.call("mqtt", "publish", blocking=True, topic=f"{base}/{device}/get", payload=json.dumps({key: ""}))


def mode_entity(eid):
    """The select/sensor Z2M creates for programming_operation_mode on the same device."""
    reg = er.async_get(hass)
    ent = reg.async_get(eid)
    if ent is None or ent.device_id is None:
        return None
    for e in er.async_entries_for_device(reg, ent.device_id):
        if "programming_operation_mode" in e.entity_id or str(e.unique_id).endswith("_programming_operation_mode_zigbee2mqtt"):
            return e.entity_id
    return None


def z2m_confirm(s, device, eid, want):
    """True = valve reports `want`, None = nothing to check against. Raises if the valve stays in another mode."""
    me = mode_entity(eid)
    if me is None:
        return None
    got = None
    for i in range(Z2M_CONFIRM_TRIES):
        task.sleep(5)
        if i == 2:
            z2m_get(s, device, "programming_operation_mode")  # ask the valve in case Z2M did not publish it
        try:
            got = state.get(me)
        except NameError:
            return None
        if got == want:
            return True
    raise RuntimeError(f"valve stayed in '{got}' mode (expected '{want}'), see the Zigbee2MQTT log")


def make_log_trigger(base):
    """Z2M reports failed commands only in its log, which it also publishes on <base>/bridge/logging."""
    @mqtt_trigger(f"{base}/bridge/logging")
    def _z2m_log(payload_obj=None, **kwargs):
        if not isinstance(payload_obj, dict) or payload_obj.get("level") != "error":
            return
        msg = str(payload_obj.get("message", ""))
        if "failed" not in msg:
            return
        m = re.search(r"(0x[0-9a-fA-F]{16})", msg)
        if m:
            Z2M_ERRORS[m.group(1).lower()] = msg
        m = re.search(r"to '([^']+)' failed", msg)
        if m:
            Z2M_ERRORS[m.group(1).lower()] = msg
    return _z2m_log


def z2m_error_cause(msg):
    m = re.search(r"failed \((.+)\)'?\s*$", msg)
    return (m.group(1) if m else msg)[-160:]


def z2m_step(s, device, payload):
    """Send one set message and wait out Z2M's command timeout; raise if Z2M logged a failure."""
    key = str(device).lower()
    Z2M_ERRORS.pop(key, None)
    z2m_set(s, device, payload)
    task.sleep(Z2M_GAP)
    err = Z2M_ERRORS.pop(key, None)
    if err:
        raise RuntimeError(f"Zigbee error on {list(payload)[0]}: {z2m_error_cause(err)}")


def program_z2m(s, device, groups, eid):
    # one message at a time: Z2M does not queue them, and the Ally refuses
    # schedule mode until the weekly schedule is stored
    z2m_step(s, device, {"clear_weekly_schedule": ""})
    for key, days in groups.items():
        transitions = []
        for b in json.loads(key):
            transitions.append({"transitionTime": int(b[0]), "heatSetpoint": float(b[1])})
        z2m_step(s, device, {"weekly_schedule": {"dayofweek": [DAY_NAMES[d] for d in days], "transitions": transitions}})
    want = z2m_oper_mode(s.get("oper_mode", 1))
    z2m_step(s, device, {"programming_operation_mode": want})
    return z2m_confirm(s, device, eid, want)


def retry_later(sid, eid, later):
    task.unique(f"climate_schedule_retry_{sid}_{eid}")
    task.sleep(RETRY_LATER[later] * 60)
    st = SCHEDULES.get(sid, {}).get("status", {}).get(eid)
    if not st or st.get("state") != "error":
        return  # programmed meanwhile (Re-sync, valve came back, ...)
    log.info(f"climate_schedule {sid}: retrying {eid} ({later + 1}/{len(RETRY_LATER)})")
    for c in SCHEDULES[sid]["climates"]:
        if ent_id(c) == eid:
            set_status(sid, eid, "pending")
            push_valve(sid, c, later + 1)
            save_store()


def push_valve(sid, c, later=0):
    s = SCHEDULES[sid]
    eid = ent_id(c)
    kind, target = resolve_target(c)
    if kind is None:
        set_status(sid, eid, "error", f"{target} (set ieee or z2m in card config)")
        return False
    if is_unavailable(eid):
        set_status(sid, eid, "error", "valve unavailable, will retry when it is back")
        return False
    lo, hi = valve_limits(eid)
    groups = day_groups(s, lo, hi)
    top = max([float(p["temp"]) for p in s["presets"]])
    note = f", limited to {hi:g}°" if hi < top else ""

    last_err = ""
    for attempt in range(RETRIES):
        try:
            if kind == "zha":
                program_zha(sid, s, eid, target, groups)
                set_status(sid, eid, "ok", f"{len(groups)} day group(s) via ZHA{note}")
            else:
                confirmed = program_z2m(s, target, groups, eid)
                set_status(sid, eid, "ok", f"{len(groups)} day group(s) via Z2M{note}" + ("" if confirmed else ", mode not confirmed"))
            log.info(f"climate_schedule {sid}: programmed {eid} ({kind} {target})")
            return True
        except Exception as e:
            # some errors (timeouts) have no message: always name the type
            last_err = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            log.warning(f"climate_schedule {sid}: {eid} attempt {attempt + 1} failed: {last_err}")
            task.sleep(RETRY_WAIT)
    if later < len(RETRY_LATER):
        nxt = (datetime.now() + timedelta(minutes=RETRY_LATER[later])).isoformat(timespec="seconds")
        set_status(sid, eid, "error", last_err[:200], nxt)
        task.create(retry_later, sid, eid, later)
    else:
        set_status(sid, eid, "error", last_err[:200])
    return False


def push_schedule(sid):
    task.unique(f"climate_schedule_push_{sid}")
    s = SCHEDULES.get(sid)
    if not s or s.get("mode") != "native":
        return
    for c in s["climates"]:
        SCHEDULES[sid].setdefault("status", {})[ent_id(c)] = {"state": "pending", "at": now_iso(), "msg": ""}
    publish(sid)
    # all valves in parallel: one unreachable valve (retries, timeouts) must not hold up the others
    tasks = set()
    for c in s["climates"]:
        tasks.add(task.create(push_valve, sid, c))
    task.wait(tasks)
    save_store()


def set_valves_manual(sid):
    """Switch valves back to plain setpoint mode (schedule bit off)."""
    s = SCHEDULES[sid]
    for c in s["climates"]:
        kind, target = resolve_target(c)
        try:
            if kind == "zha":
                service.call(
                    "zha", "set_zigbee_cluster_attribute", blocking=True,
                    ieee=target, endpoint_id=ENDPOINT, cluster_id=THERMOSTAT,
                    cluster_type="in", attribute=ATTR_PROG_MODE, value=0,
                )
            elif kind == "z2m":
                z2m_set(s, target, {"programming_operation_mode": z2m_oper_mode(0)})
        except Exception as e:
            log.warning(f"climate_schedule {sid}: could not reset {ent_id(c)}: {e}")


# ---------------------------------------------------------------- HA-driven mode
def current_temp(s, now):
    slot = (now.hour * 60 + now.minute) // SLOT_MIN
    return float(s["presets"][int(s["days"][now.weekday()][slot])]["temp"])


def next_change(s, now):
    """datetime of the next block with a different temperature, None if the week is flat"""
    day = now.weekday()
    slot = (now.hour * 60 + now.minute) // SLOT_MIN
    cur = float(s["presets"][int(s["days"][day][slot])]["temp"])
    for k in range(1, SLOTS * 7 + 1):
        n = slot + k
        d = (day + n // SLOTS) % 7
        if float(s["presets"][int(s["days"][d][n % SLOTS])]["temp"]) != cur:
            return now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=n * SLOT_MIN)
    return None


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def valve_limits(eid):
    """(min, max) setpoint the valve accepts: the climate entity's min/max_temp (ZHA reads the valve's
    min/max_heat_setpoint_limit), tightened by Z2M's number entities for the same limits if present."""
    lo, hi = 5.0, 35.0
    try:
        st = state.getattr(eid) or {}
    except NameError:
        st = {}
    if num(st.get("min_temp")) is not None:
        lo = max(lo, num(st.get("min_temp")))
    if num(st.get("max_temp")) is not None:
        hi = min(hi, num(st.get("max_temp")))
    reg = er.async_get(hass)
    ent = reg.async_get(eid)
    if ent is not None and ent.device_id is not None:
        for e in er.async_entries_for_device(reg, ent.device_id):
            if not e.entity_id.startswith("number."):
                continue
            try:
                v = num(state.get(e.entity_id))
            except NameError:
                v = None
            if v is None:
                continue
            if e.entity_id.endswith("max_heat_setpoint_limit"):
                hi = min(hi, v)
            elif e.entity_id.endswith("min_heat_setpoint_limit"):
                lo = max(lo, v)
    return lo, hi


def set_all(sid, t):
    for c in SCHEDULES[sid]["climates"]:
        lo, hi = valve_limits(ent_id(c))
        try:
            service.call("climate", "set_temperature", entity_id=ent_id(c), temperature=min(hi, max(lo, t)))
        except Exception as e:
            log.warning(f"climate_schedule {sid}: set_temperature {ent_id(c)} failed: {e}")


def base_temp(s, now):
    """what the room should be at without a boost: presence override, else the schedule"""
    ps = s.get("presence_state") or {}
    return float(ps["temp"]) if ps.get("active") else current_temp(s, now)


def preset_now(s, now):
    slot = (now.hour * 60 + now.minute) // SLOT_MIN
    return s["presets"][int(s["days"][now.weekday()][slot])]


def person_home(p):
    try:
        return state.get(p) == "home"
    except NameError:
        return False


def presence_eval(sid, force=False):
    """decide whether presence raises the current block, and apply a change to the valves"""
    s = SCHEDULES.get(sid)
    if not s:
        return
    cfg = s.get("presence") or {}
    now = datetime.now()
    who = [p for p in (cfg.get("persons") or []) if person_home(p)]
    manual = s.get("home_today") == now.date().isoformat()
    # debounce: "someone home" only counts after it held for `delay` minutes (both directions)
    delay = int(cfg.get("delay", 30) or 0)
    raw = bool(who)
    db = s.get("presence_debounce") or {}
    if "home" not in db or delay <= 0:
        db = {"home": raw}  # first look after start / no delay: take it as it is
    elif raw == db["home"]:
        db = {"home": raw}  # flipped back within the window: nothing happened
    elif db.get("pending") != raw:
        db = {"home": db["home"], "pending": raw, "since": now.isoformat(timespec="seconds")}
        task.create(presence_wait, sid, delay)
    elif (now - datetime.fromisoformat(db["since"])).total_seconds() >= delay * 60:
        db = {"home": raw}
    s["presence_debounce"] = db
    cur = preset_now(s, now)
    target = None
    for p in s["presets"]:
        if p.get("name") == cfg.get("preset"):
            target = p
    sched_t = float(cur["temp"])
    active = bool((db["home"] or manual) and target is not None and cur.get("name") in (cfg.get("replace") or [])
                  and float(target["temp"]) > sched_t)  # only ever raises
    prev = s.get("presence_state") or {}
    s["presence_state"] = {"active": active, "temp": float(target["temp"]) if active else None,
                           "preset": target.get("name") if target else None, "who": who, "manual": manual, "sched": sched_t,
                           "home": db["home"], "pending": db.get("pending"), "since": db.get("since"), "delay": delay}
    publish(sid)
    if s.get("boost"):
        return  # the boost owns the setpoint; end_boost restores to base_temp
    changed = active != bool(prev.get("active")) or (active and (s["presence_state"]["temp"] != prev.get("temp") or sched_t != prev.get("sched")))
    if not (changed or force):
        return
    if s.get("mode") == "ha":
        apply_ha(sid, force=True)
    elif active:
        log.info(f"climate_schedule {sid}: presence ({', '.join(who) or 'home today'}) -> {target.get('name')} {float(target['temp']):g}°")
        set_all(sid, float(target["temp"]))  # re-applied after the valve's own block change too (sched changed)
        task.create(verify_override, sid)
    elif prev.get("active") and prev.get("temp") != sched_t:  # the block may already be at that temperature
        log.info(f"climate_schedule {sid}: presence over -> schedule {sched_t:g}°")
        set_all(sid, sched_t)


def override_temp(s):
    """the temperature a boost or home mode holds the room at right now, else None"""
    if s.get("boost"):
        return float(s["boost"]["temp"])
    ps = s.get("presence_state") or {}
    return float(ps["temp"]) if ps.get("active") else None


def verify_override(sid):
    """3 and 6 minutes after setting a boost/home temperature, fix valves that don't have it: a lost
    Zigbee command, or a valve whose clock runs a bit late and did its own block change after ours.
    Only right after our own change, so a dial turned by hand later is left alone."""
    task.unique(f"climate_schedule_verify_{sid}")
    for _ in range(2):
        task.sleep(180)
        s = SCHEDULES.get(sid)
        t = override_temp(s) if s else None
        if t is None:
            return
        for c in s["climates"]:
            eid = ent_id(c)
            if is_unavailable(eid):
                continue
            lo, hi = valve_limits(eid)
            want = min(hi, max(lo, t))
            try:
                sp = num((state.getattr(eid) or {}).get("temperature"))
            except NameError:
                sp = None
            if sp is not None and abs(sp - want) > 0.05:
                log.info(f"climate_schedule {sid}: {eid} is at {sp:g}°, setting {want:g}° again")
                try:
                    service.call("climate", "set_temperature", entity_id=eid, temperature=want)
                except Exception as e:
                    log.warning(f"climate_schedule {sid}: set_temperature {eid} failed: {type(e).__name__} {e}")


def presence_wait(sid, delay):
    task.unique(f"climate_schedule_presence_wait_{sid}")  # a newer change restarts the window
    task.sleep(delay * 60 + 5)
    presence_eval(sid)


def presence_eval_all():
    for sid in list(SCHEDULES):
        if (SCHEDULES[sid].get("presence") or {}).get("persons") or SCHEDULES[sid].get("home_today") or (SCHEDULES[sid].get("presence_state") or {}).get("active"):
            presence_eval(sid)


@time_trigger("cron(1,31 * * * *)")
def climate_schedule_presence_tick():
    # 1 minute after each block boundary (the valve switched by itself); 00:01 also ends "Home today"
    presence_eval_all()


def make_person_trigger(person):
    @state_trigger(f"{person}")
    def _person_changed(**kwargs):
        for sid in list(SCHEDULES):
            if person in ((SCHEDULES[sid].get("presence") or {}).get("persons") or []):
                presence_eval(sid)
    return _person_changed


def apply_ha(sid, force=False):
    s = SCHEDULES[sid]
    if s.get("boost"):
        return  # the boost owns the setpoint until it ends
    t = base_temp(s, datetime.now())
    if not force and HA_LAST.get(sid) == t:
        return
    HA_LAST[sid] = t
    set_all(sid, t)


# ---------------------------------------------------------------- boost
def end_boost(sid, restore):
    s = SCHEDULES.get(sid)
    if not s or not s.get("boost"):
        return
    s.pop("boost", None)
    publish(sid)
    save_store()
    if not restore:
        return
    if s.get("mode") == "ha":
        apply_ha(sid, force=True)
    else:
        set_all(sid, base_temp(s, datetime.now()))  # back to the schedule (or presence); the valve follows its schedule at the next block


def boost_timer(sid, token):
    task.unique(f"climate_schedule_boost_{sid}")
    while True:
        s = SCHEDULES.get(sid)
        b = s.get("boost") if s else None
        if not b or b.get("token") != token:
            return
        now = datetime.now()
        end = datetime.fromisoformat(b["until"])
        if now >= end:
            break
        nxt = next_change(s, now) if s.get("mode") != "ha" else None
        if b["kind"] in ("timed", "hold") and nxt is not None and nxt < end:
            # the valve drops a manual setpoint at its next block change: put the boost back right after it
            task.sleep((nxt - now).total_seconds() + 60)
            b = SCHEDULES.get(sid, {}).get("boost")
            if b and b.get("token") == token:
                set_all(sid, b["temp"])
                task.create(verify_override, sid)
        else:
            task.sleep(max(1, (end - now).total_seconds()))
    # "until next change": the valve (or the HA tick) already moved on, only HA mode needs a push
    end_boost(sid, restore=b["kind"] in ("timed", "hold") or SCHEDULES[sid].get("mode") == "ha")


@time_trigger("cron(0,30 * * * *)")
def climate_schedule_ha_tick():
    for sid in list(SCHEDULES):
        if SCHEDULES[sid].get("mode") == "ha":
            apply_ha(sid)


# ---------------------------------------------------------------- triggers
def push_one(sid, eid, forget_clock=False):
    s = SCHEDULES.get(sid)
    if not s or s.get("mode") != "native":
        return
    if forget_clock:
        (s.get("clock") or {}).pop(eid, None)  # after a battery change the valve has no clock/zone anymore
    for c in s["climates"]:
        if ent_id(c) == eid:
            set_status(sid, eid, "pending")
            push_valve(sid, c)
            save_store()


def make_avail_trigger(sid, eid):
    @state_trigger(f"{eid} != 'unavailable' and {eid}.old == 'unavailable'")
    def _came_back(**kwargs):
        if STARTED_AT is None or (datetime.now() - STARTED_AT).total_seconds() < STARTUP_GRACE:
            return  # HA / Zigbee restart: every valve "comes back", nothing was lost
        back_at = datetime.now()
        COMEBACKS[eid] = back_at
        task.unique(f"climate_schedule_back_{sid}_{eid}")  # a flapping valve collapses into one push
        task.sleep(60)
        together = len([t for t in COMEBACKS.values() if abs((t - back_at).total_seconds()) <= BULK_WINDOW])
        if together >= BULK_MIN:
            # coordinator / mesh reconnect: the valves kept schedule and clock in their own memory, and
            # re-pushing all of them at once floods the network (the daily clock sync covers the clocks)
            log.info(f"climate_schedule {sid}: {eid} is back with {together - 1} other valve(s), Zigbee reconnect, not re-pushing")
            return
        log.info(f"climate_schedule {sid}: {eid} is back, re-pushing it")
        push_one(sid, eid, forget_clock=True)  # only this valve: the others still have their schedule
    return _came_back


def setup_triggers():
    global AVAIL_TRIGGERS, LOG_TRIGGERS, PERSON_TRIGGERS, CLOCK_TRIGGERS
    trig = {}
    clock = {}
    logs = {}
    persons = {}
    for sid, s in SCHEDULES.items():
        for p in (s.get("presence") or {}).get("persons") or []:
            persons[p] = PERSON_TRIGGERS.get(p) or make_person_trigger(p)
    PERSON_TRIGGERS = persons
    for sid, s in SCHEDULES.items():
        if s.get("mode") == "native":
            for c in s["climates"]:
                eid = ent_id(c)
                trig[f"{sid}|{eid}"] = make_avail_trigger(sid, eid)
                kind, target = resolve_target(c)
                if kind == "zha":  # Zigbee2MQTT sets the valve clocks itself
                    sw = sw_error_entity(eid)
                    if sw:
                        key = f"{sid}|{eid}|{sw}"
                        clock[key] = CLOCK_TRIGGERS.get(key) or make_clock_trigger(sid, eid, target, sw)
                if kind == "z2m":
                    base = s.get("z2m_base_topic") or Z2M_DEFAULT_BASE
                    if base not in logs:
                        logs[base] = LOG_TRIGGERS.get(base) or make_log_trigger(base)
    AVAIL_TRIGGERS = trig
    CLOCK_TRIGGERS = clock
    LOG_TRIGGERS = logs


@time_trigger("startup")
def climate_schedule_startup():
    global SCHEDULES, STARTED_AT
    STARTED_AT = datetime.now()
    try:
        SCHEDULES = task.executor(_read_store, STORE) or {}
    except Exception as e:
        log.error(f"climate_schedule: cannot read {STORE}: {e}")
        SCHEDULES = {}
    for sid in SCHEDULES:
        publish(sid)
        if SCHEDULES[sid].get("boost"):
            task.create(boost_timer, sid, SCHEDULES[sid]["boost"]["token"])  # resumes, or ends an expired boost
    setup_triggers()
    presence_eval_all()
    log.info(f"climate_schedule: loaded {len(SCHEDULES)} schedule(s)")


def zha_valves(schedule_id=None):
    """[(sid, eid, ieee)] of the ZHA valves in native schedules"""
    ids = [slug(schedule_id)] if schedule_id else list(SCHEDULES)
    out = []
    for sid in ids:
        s = SCHEDULES.get(sid)
        if not s or s.get("mode") != "native":
            continue
        for c in s["climates"]:
            kind, target = resolve_target(c)
            if kind == "zha":
                out.append((sid, ent_id(c), target))
    return out


def sync_time_one(sid, eid, ieee):
    try:
        sync_time_zha(sid, eid, ieee)
        log.info(f"climate_schedule: clock set on {eid} ({clock_rec(sid, eid).get('writes')} write(s))")
    except Exception as e:
        # no retry: the next daily sync (or the next programming) tries again
        log.warning(f"climate_schedule: clock sync failed on {eid}: {type(e).__name__} {e}")


def sw_error_entity(eid):
    """ZHA software error sensor (Danfoss cluster 0x0B05 attr sw_error_code) of the valve, or None."""
    reg = er.async_get(hass)
    ent = reg.async_get(eid)
    if ent is None or ent.device_id is None:
        return None
    for e in er.async_entries_for_device(reg, ent.device_id):
        if e.domain == "sensor" and str(e.unique_id).endswith("-sw_error_code"):
            return e.entity_id
    return None


def clock_error(sw):
    try:
        return state.get(sw) == "something" and bool((state.getattr(sw) or {}).get("Invalid_clock_information"))
    except NameError:
        return False


def clock_fix(sid, eid, ieee, sw):
    """The valve reports it has no valid clock (it restarted without going unavailable): write the clock
    again and check the mode. Spaced out and capped, so a valve that keeps the error isn't flooded."""
    task.unique(f"climate_schedule_clockfix_{eid}", kill_me=True)  # a run is already going: let it finish
    last = CLOCK_FIXED.get(eid)
    if last and (datetime.now() - last).total_seconds() < CLOCK_FIX_COOLDOWN_H * 3600:
        log.info(f"climate_schedule: {eid} reports an invalid clock, last fix run {last.strftime('%H:%M')}, waiting for the daily sync")
        return
    log.info(f"climate_schedule: {eid} reports an invalid clock, fixing it in {CLOCK_FIX_DELAY} s")
    task.sleep(CLOCK_FIX_DELAY)
    waits = [0] + CLOCK_FIX_RETRY
    result = "gave up"
    for n in range(len(waits)):
        if waits[n]:
            task.sleep(waits[n] * 60)
        if not clock_error(sw):
            result = "cleared"   # e.g. by the push after it came back, or the daily sync
            break
        if is_unavailable(eid):
            result = "unavailable, the push when it is back sets the clock"
            break
        at = clock_rec(sid, eid).get("at")
        if at and (datetime.now() - datetime.fromisoformat(at)).total_seconds() < CLOCK_FIX_VERIFY:
            log.info(f"climate_schedule: clock on {eid} was just written, only waiting for the valve")
        else:
            (SCHEDULES[sid].get("clock") or {}).pop(eid, None)  # full write: zone and DST rules are gone too
            sync_time_one(sid, eid, ieee)
            if n == 0:
                check_mode_zha(sid, eid, ieee)  # once: a restart can also drop schedule mode
            save_store()
        task.sleep(CLOCK_FIX_VERIFY)
        if not clock_error(sw):
            result = f"cleared after {n + 1} write(s)"
            break
    CLOCK_FIXED[eid] = datetime.now()
    if result == "gave up":
        log.warning(f"climate_schedule: {eid} still reports an invalid clock after {len(waits)} writes, next try in the daily sync")
    else:
        log.info(f"climate_schedule: clock fix on {eid}: {result}")


def make_clock_trigger(sid, eid, ieee, sw):
    # the attribute is named so its changes trigger too (another error bit may already be set);
    # the state test first, so an unavailable sensor without attributes is never looked into
    @state_trigger(f"{sw} == 'something' and {sw}.Invalid_clock_information == True")
    def _clock_invalid(**kwargs):
        clock_fix(sid, eid, ieee, sw)
    return _clock_invalid


def read_prog_mode_zha(ieee):
    """programming_operation_mode as the valve reports it right now (not ZHA's cache), None if no answer.
    ZHA has no service to read an attribute, so this asks zigpy directly. Imported here, not at the
    top: zigpy is only installed where ZHA is used, and a Zigbee2MQTT-only setup must still load."""
    from homeassistant.components.zha.helpers import get_zha_gateway
    import zigpy.types as zt
    device = get_zha_gateway(hass).application_controller.get_device(ieee=zt.EUI64.convert(ieee))
    cluster = device.endpoints[ENDPOINT].in_clusters[THERMOSTAT]
    res = cluster.read_attributes([ATTR_PROG_MODE], allow_cache=False)
    for value in res[0].values():
        return int(value)
    return None


def check_mode_zha(sid, eid, ieee):
    """A valve that is back in setpoint mode (firmware update, reset, valve menu) keeps the schedule
    in memory but ignores it: re-program it. Best effort, a valve that doesn't answer is skipped."""
    s = SCHEDULES.get(sid) or {}
    if s.get("mode") != "native" or not int(s.get("oper_mode", 1)) & 1:
        return
    try:
        got = read_prog_mode_zha(ieee)
    except Exception as e:
        log.warning(f"climate_schedule: mode check skipped on {eid}: {type(e).__name__} {e}")
        return
    if got is None or got & 1:
        return
    log.warning(f"climate_schedule {sid}: {eid} is not in schedule mode (programming_operation_mode {got}), re-programming it")
    task.create(push_one, sid, eid)


def check_modes_z2m():
    """Same check for Zigbee2MQTT valves, through the mode entity Z2M creates (refreshed with a get first)."""
    first = True
    for sid in list(SCHEDULES):
        s = SCHEDULES[sid]
        if s.get("mode") != "native" or not int(s.get("oper_mode", 1)) & 1:
            continue
        for c in s["climates"]:
            kind, target = resolve_target(c)
            eid = ent_id(c)
            if kind != "z2m" or is_unavailable(eid):
                continue
            me = mode_entity(eid)
            if me is None:
                continue
            if not first:
                task.sleep(TIME_SYNC_GAP)
            first = False
            try:
                z2m_get(s, target, "programming_operation_mode")
                task.sleep(Z2M_GAP)
                got = state.get(me)
            except Exception as e:
                log.warning(f"climate_schedule: mode check skipped on {eid}: {type(e).__name__} {e}")
                continue
            if got in ("setpoint", "eco"):  # schedule bit off
                log.warning(f"climate_schedule {sid}: {eid} is in '{got}' mode, not schedule, re-programming it")
                task.create(push_one, sid, eid)


def sync_time_all(schedule_id=None, full=False):
    """one valve at a time with a pause: a burst of writes to many battery valves causes timeouts"""
    task.unique("climate_schedule_time_sync")
    first = True
    for sid, eid, ieee in zha_valves(schedule_id):
        if is_unavailable(eid):
            continue
        if full:
            (SCHEDULES[sid].get("clock") or {}).pop(eid, None)
        if not first:
            task.sleep(TIME_SYNC_GAP)
        first = False
        sync_time_one(sid, eid, ieee)
        check_mode_zha(sid, eid, ieee)
    save_store()


@time_trigger(TIME_SYNC)
def climate_schedule_time_sync():
    sync_time_all()     # ZHA: clock, then the mode check per valve
    check_modes_z2m()   # Z2M sets its clocks itself, only the mode is checked


@time_trigger(NIGHTLY_RESYNC)
def climate_schedule_nightly():
    for sid in list(SCHEDULES):
        # off by default: re-writing an unchanged schedule only adds Zigbee traffic, and a
        # dropped link between Clear and Set would leave the valve without a schedule
        if SCHEDULES[sid].get("mode") == "native" and SCHEDULES[sid].get("nightly_resync"):
            push_schedule(sid)


# ---------------------------------------------------------------- services
@service
def climate_schedule_save(schedule_id=None, title=None, climates=None, presets=None,
                          days=None, mode="native", oper_mode=1, z2m_base_topic=None,
                          nightly_resync=False):
    """yaml
name: Save climate schedule
description: Store a week schedule and program the valves (called by danfoss-schedule-card).
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
  title:
    description: Display name
    example: Living room
    selector:
      text:
  climates:
    description: "Climate entities, or {entity, ieee} / {entity, z2m} objects"
    required: true
    selector:
      object:
  presets:
    description: "List of {name, temp, color}"
    required: true
    selector:
      object:
  days:
    description: "7 strings (Mon..Sun) of 48 preset indexes"
    required: true
    selector:
      object:
  mode:
    description: "native = on-valve schedule, ha = HA sets the temperature"
    example: native
    selector:
      select:
        options: [native, ha]
  oper_mode:
    description: "Value for programming_operation_mode (1 = schedule)"
    example: 1
    selector:
      number:
        min: 0
        max: 255
  z2m_base_topic:
    description: "Zigbee2MQTT base topic (only for Z2M valves)"
    example: zigbee2mqtt
    selector:
      text:
  nightly_resync:
    description: "Re-program the valves every night at 03:15"
    example: false
    selector:
      boolean:
"""
    if not schedule_id or not climates:
        raise ValueError("schedule_id and climates are required")
    err = validate(presets, days)
    if err:
        raise ValueError(err)
    sid = slug(schedule_id)
    old = SCHEDULES.get(sid, {})
    if old.get("mode") == "native" and mode == "ha":
        set_valves_manual(sid)
    SCHEDULES[sid] = {
        "title": title or old.get("title") or schedule_id,
        "climates": climates,
        "presets": [{"name": p.get("name", f"P{i}"), "temp": float(p["temp"]),
                     "color": safe_color(p.get("color"))} for i, p in enumerate(presets)],
        "days": days,
        "mode": mode if mode in ("native", "ha") else "native",
        "oper_mode": int(oper_mode),
        "z2m_base_topic": z2m_base_topic or old.get("z2m_base_topic") or Z2M_DEFAULT_BASE,
        "nightly_resync": str(nightly_resync).lower() in ("true", "1", "yes", "on"),
        "status": {},
        "updated": now_iso(),
    }
    for k in ("boost", "presence", "home_today", "clock"):  # survive editing the schedule
        if old.get(k):
            SCHEDULES[sid][k] = old[k]
    save_store()
    publish(sid)
    setup_triggers()
    if SCHEDULES[sid]["mode"] == "native":
        task.create(push_schedule, sid)
    else:
        apply_ha(sid, force=True)


@service
def climate_schedule_push(schedule_id=None, valve=None):
    """yaml
name: Re-push climate schedule
description: Program the valves again (all schedules if no id; only one valve if given).
fields:
  schedule_id:
    description: "Schedule id (empty = all)"
    example: living_room
    selector:
      text:
  valve:
    description: "Only this climate entity of the schedule"
    example: climate.living_room_trv_1
    selector:
      entity:
        domain: climate
"""
    if schedule_id and valve:
        task.create(push_one, slug(schedule_id), valve)
        return
    ids = [slug(schedule_id)] if schedule_id else list(SCHEDULES)
    for sid in ids:
        if sid in SCHEDULES:
            task.create(push_schedule, sid)


@service
def climate_schedule_boost(schedule_id=None, temperature=None, minutes=60):
    """yaml
name: Boost climate schedule
description: Set all valves of a schedule to a temperature for a while, then return to the schedule.
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
  temperature:
    description: Boost temperature
    required: true
    example: 23
    selector:
      number:
        min: 5
        max: 30
        step: 0.5
  minutes:
    description: "Duration in minutes, 0 = until the next block change, -1 = until cancelled"
    example: 60
    selector:
      number:
        min: -1
        max: 720
"""
    sid = slug(schedule_id)
    s = SCHEDULES.get(sid)
    if not s:
        raise ValueError(f"unknown schedule {schedule_id}")
    t = max(5.0, min(30.0, float(temperature)))
    now = datetime.now()
    if int(minutes or 0) > 0:
        kind, end = "timed", now + timedelta(minutes=int(minutes))
    elif int(minutes or 0) < 0:
        # until cancelled: re-applied after every block change, like a timed boost; the far end
        # only keeps the timer simple (the card shows "until cancelled", not this date)
        kind, end = "hold", now + timedelta(days=365)
    else:
        kind, end = "next", next_change(s, now)
        if end is None:
            raise ValueError("the schedule has no next change, give a duration")
    token = str(now.timestamp())
    s["boost"] = {"temp": t, "until": end.isoformat(timespec="seconds"), "kind": kind, "token": token}
    publish(sid)
    save_store()
    set_all(sid, t)
    task.create(boost_timer, sid, token)
    task.create(verify_override, sid)


@service
def climate_schedule_settings(schedule_id=None, presence_persons=None, presence_replace=None, presence_preset=None,
                              presence_delay=30):
    """yaml
name: Climate schedule settings
description: Presence settings of a schedule (set by the card; does not re-program the valves).
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
  presence_persons:
    description: "Persons: home mode while at least one of them is home"
    selector:
      entity:
        domain: person
        multiple: true
  presence_replace:
    description: "Preset names raised while someone is home, e.g. [Away]"
    selector:
      object:
  presence_preset:
    description: "Preset name to raise them to, e.g. Comfort"
    selector:
      text:
  presence_delay:
    description: "Minutes a change of who is home must last before it counts (both ways)"
    example: 30
    selector:
      number:
        min: 0
        max: 120
"""
    sid = slug(schedule_id)
    s = SCHEDULES.get(sid)
    if not s:
        raise ValueError(f"unknown schedule {schedule_id}")
    persons = presence_persons or []
    if isinstance(persons, str):
        persons = [persons]
    replace = presence_replace or []
    if isinstance(replace, str):
        replace = [replace]
    old_persons = (s.get("presence") or {}).get("persons") or []
    s["presence"] = {"persons": list(persons), "replace": list(replace), "preset": presence_preset or None,
                     "delay": max(0, int(float(presence_delay if presence_delay is not None else 30)))}
    if sorted(old_persons) != sorted(persons):
        s.pop("presence_debounce", None)  # other people: start from what they are now
    save_store()
    setup_triggers()
    presence_eval(sid)


@service
def climate_schedule_home_today(schedule_id=None, enable=True):
    """yaml
name: Home today
description: Treat the room as occupied (home mode) until midnight, or switch that off again.
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
  enable:
    description: On or off
    example: true
    selector:
      boolean:
"""
    sid = slug(schedule_id)
    s = SCHEDULES.get(sid)
    if not s:
        raise ValueError(f"unknown schedule {schedule_id}")
    s["home_today"] = datetime.now().date().isoformat() if str(enable).lower() in ("true", "1", "yes", "on") else None
    save_store()
    presence_eval(sid)


@service
def climate_schedule_sync_time(schedule_id=None):
    """yaml
name: Sync valve clocks
description: Write the current local time, zone and DST rules into the ZHA valves, one valve at a time (all schedules if no id), and re-program any valve that is no longer in schedule mode.
fields:
  schedule_id:
    description: "Schedule id (empty = all)"
    example: living_room
    selector:
      text:
"""
    sync_time_all(schedule_id, full=True)  # on demand: write everything, not only what changed


@service
def climate_schedule_boost_cancel(schedule_id=None):
    """yaml
name: Cancel climate schedule boost
description: End a running boost and return the valves to the schedule.
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
"""
    end_boost(slug(schedule_id), restore=True)


@service
def climate_schedule_delete(schedule_id=None):
    """yaml
name: Delete climate schedule
description: Remove a schedule and switch its valves back to manual setpoint mode.
fields:
  schedule_id:
    description: Schedule id
    required: true
    example: living_room
    selector:
      text:
"""
    sid = slug(schedule_id)
    if sid not in SCHEDULES:
        return
    if SCHEDULES[sid].get("mode") == "native":
        set_valves_manual(sid)
    del SCHEDULES[sid]
    HA_LAST.pop(sid, None)
    save_store()
    state.delete(ENTITY_PREFIX + sid)
    setup_triggers()
