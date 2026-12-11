<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/icon.png" width="96" align="right" alt="">

# Danfoss Ally week schedule (ZHA / Zigbee2MQTT + pyscript)

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![Buy me a beer](https://img.shields.io/badge/Buy%20me%20a%20beer-Ko--fi-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/T6Y62BTXSZ)

Paint a week schedule for your Danfoss Ally radiator valves on a dashboard card. The schedule is kept in Home Assistant and written **into the valves** (ZCL Thermostat `SetWeeklySchedule`), so the valves keep following it even when Home Assistant or Zigbee is down.

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/schedule-card.png" width="620" alt="Schedule card: week grid, presets, room temperature history and valve status">

**[▶ Try it in your browser](https://thoky81.github.io/ha-danfoss-schedule-card/preview.html)**: the card with a simulated Home Assistant. Paint a schedule and press *Save & program*.

**Two cards in one file** (installing the card gives you both):
- `custom:danfoss-schedule-card` – the week schedule of one room: paint the grid, presets, Boost, home mode, temperature history, valve status and battery.
- `custom:danfoss-schedule-timeline-card` – **new in v1.20**: today's (or tomorrow's) schedule of **every room** on one card, with a line at *now*, the current targets and a running Boost. See [Timeline card](#timeline-card).

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/timeline.png" width="560" alt="Timeline card: one strip per room with today's schedule">

**Want a whole heating dashboard?** The [heating dashboard example](#heating-dashboard-example) has compact room tiles, room pop-ups, status chips, a heat-demand chart and a maintenance view, ready to paste.

## Requirements
- **Danfoss Ally** radiator thermostats (eTRV), paired with **ZHA** or **Zigbee2MQTT** (both can be mixed on one card).
- **[pyscript](https://github.com/custom-components/pyscript)** – the backend that talks to the valves runs in it.
- For `mode: ha` (Home Assistant sets the temperature instead of programming the valve) any `climate` entity works.

## Quick start
1. **Backend:** install pyscript, add its two settings to `configuration.yaml`, copy `pyscript/climate_schedule.py` to `/config/pyscript/` and restart Home Assistant. → [Step 1](#1-install-the-backend-pyscript)
2. **Card:** install this repository from the Marketplace / HACS. → [Step 2](#2-install-the-card)
3. **Dashboard:** add *Danfoss Schedule Card*, pick a schedule ID and the room's valves, paint a schedule, press **Save & program**. → [Step 3](#3-add-the-card)
4. **Check:** try it on one valve first. → [Step 4](#4-first-test-on-one-valve)

> [!IMPORTANT]
> The Marketplace / HACS installs **only the card**. The backend file `pyscript/climate_schedule.py` always has to be copied to `/config/pyscript/` by hand, also after updates that change it (the release notes say when). Without it the card shows *Backend not loaded*.

## 1. Install the backend (pyscript)
Install pyscript (Marketplace / HACS), then add to `configuration.yaml`:
```yaml
pyscript:
  allow_all_imports: true   # json/os/re + HA registry helpers
  hass_is_global: true      # needed to look up each valve's device (ZHA or Zigbee2MQTT)
```
Copy [`pyscript/climate_schedule.py`](pyscript/climate_schedule.py) to `/config/pyscript/` and restart Home Assistant (later updates of the file only need *pyscript: Reload*). Schedules are saved to `/config/climate_schedules.json`.

## 2. Install the card

### Marketplace (Home Assistant 2026.11 and later)
1. **Settings → Marketplace → Add from link** (adding a repository by link needs a GitHub account connected in the Marketplace).
2. Paste `https://github.com/Thoky81/ha-danfoss-schedule-card` and install **Danfoss Schedule Card**.
3. Reload the browser page. The dashboard resource is added automatically.

### HACS (Home Assistant 2026.10 and older)
1. HACS → ⋮ → **Custom repositories**
2. Add `https://github.com/Thoky81/ha-danfoss-schedule-card`, type **Dashboard** (older HACS: **Lovelace**)
3. Install **Danfoss Schedule Card**, then reload the browser page (HACS adds the dashboard resource automatically)

### Manual
1. Download `dist/danfoss-schedule-card.js` to `/config/www/danfoss-schedule-card.js`
2. Settings → Dashboards → ⋮ Resources → add `/local/danfoss-schedule-card.js?v=1` (JavaScript module). Raise `?v=` after every update so browsers load the new file.

## 3. Add the card
Add the card from the dashboard card picker (**Danfoss Schedule Card**) and set it up in the visual editor:

- **Schedule ID** – unique per room (e.g. `living_room`). Changing it starts a new, empty schedule.
- **Valves** – pick the `climate.*` entities of your Danfoss Ally valves. All valves on one card get the same schedule.
- **Mode** – *Native* programs the valves, *HA* lets Home Assistant set the temperature.
- **Presets** – name, temperature and color of each preset. Applied with **Save & program** on the card.

YAML equivalent:

```yaml
type: custom:danfoss-schedule-card
schedule_id: living_room
title: Living room
icon: mdi:thermometer    # any mdi: icon, or an emoji
temperature_sensor: sensor.living_room_temperature   # optional, room temperature in the header
show_graph: true         # today's room temperature + target under the schedule (needs temperature_sensor)
battery_low: 15          # %, valve battery shown red below this
presence_persons: [person.alex, person.sam]       # optional home mode, see Presence
presence_replace: [Away]  # presets raised while someone is home (default Away)
presence_preset: Comfort  # …to this preset (default Comfort)
climates:
  - climate.living_room_trv_1
  - climate.living_room_trv_2
  # - entity: climate.kids_trv
  #   ieee: "00:15:bc:00:1a:01:23:45"   # ZHA, only if auto-detection fails
  # - entity: climate.office_trv
  #   z2m: "Office TRV"                 # Zigbee2MQTT friendly name, only if auto-detection fails
mode: native            # native = program the valves | ha = HA calls climate.set_temperature
# oper_mode: 1          # programming_operation_mode written after upload (bit0 = schedule)
# nightly_resync: false        # re-program the valves every night at 03:15
# z2m_base_topic: zigbee2mqtt   # only for Zigbee2MQTT valves with a non-default base topic
# presets:              # edited in the card editor; defaults:
#   - {name: Eco, temp: 19, color: "#34c759"}
#   - {name: Night, temp: 17.5, color: "#5e5ce6"}
#   - {name: Away, temp: 15, color: "#8e8e93"}
#   - {name: Comfort, temp: 23, color: "#ff8a3d"}
#   - {name: Warm, temp: 25, color: "#ff453a"}
```
One card = one schedule. All valves in `climates` get the same schedule (one room).

### ZHA and Zigbee2MQTT
Each valve is detected automatically from its device in HA, so one card can mix ZHA and Zigbee2MQTT valves. The valve chips at the bottom of the card show a **ZHA** / **Z2M** tag.

| | ZHA | Zigbee2MQTT |
|---|---|---|
| Sent with | `zha.issue_zigbee_cluster_command` | `mqtt.publish` to `<base_topic>/<ieee>/set` |
| Green dot means | the valve acknowledged every command | the valve reports `programming_operation_mode = schedule` (read back from Z2M's entity) |
| Errors | reported by ZHA | read from Z2M's `<base_topic>/bridge/logging` (e.g. `NWK_NO_ROUTE`), shown on the red dot |
| Needs | ZHA integration | MQTT integration; Z2M's base topic in `z2m_base_topic` if it isn't `zigbee2mqtt` |

`mode: ha` works with any climate entity, regardless of integration.

## 4. First test (on one valve)
1. Put a single TRV in `climates`, set a block change 5–10 minutes from now, and press Save & program.
2. The dot turns green.
   - ZHA: device → Manage Zigbee device → Thermostat (0x0201), read `programing_oper_mode`. It should be `1`.
   - Zigbee2MQTT: in the Z2M frontend → device → Exposes, `programming_operation_mode` should be `schedule`. Check the Z2M log for `weekly_schedule` errors.
3. At the change time the setpoint should move on its own. `setpoint_change_source` should read `schedule` (0x01).
4. If the change happens at the wrong hour, the valve's clock or time zone is off. Use `mode: ha` until that is fixed.

## Using the schedule card
The card is **view-only** by default, so a stray tap (or a swipe on mobile) can't change anything.

- Press **✎ Edit schedule** to change it. Pick a preset, then drag over the grid. The drag fills a **rectangle**: Mon→Fri × 08:00→17:00 in one move.
- **Copy Mon → Tue–Fri** copies Monday's day onto Tuesday–Friday; **Copy Sat → Sun** copies Saturday onto Sunday. Paint one day, copy it to the rest.
- **Save & program** sends the schedule to the valves and locks the card again; **Cancel** drops the changes.
- The `n/6` counter on each row is the number of temperature blocks that day. Danfoss stores **at most 6 per day**. If any day is over the limit, the row turns red and Save is disabled.
- Two adjacent presets with the same temperature count as one block.
- Each valve chip shows the measured temperature and what the valve is **set** to. If the setpoint differs from the schedule (or a running boost) it turns amber with ⚠ – the valve was changed by hand, or the schedule wasn't applied. No warning in the first 10 minutes after a block change, while the valve reports its new setpoint.
- Each chip also shows the valve's **battery** (green, red under 15 %, adjustable in the editor as *Battery warning below*), found automatically through the valve's device.
- **Valves with their own limits** (e.g. max 20° in one room valve): the backend fits each valve's copy of the schedule and any boost into that valve's min/max (ZHA: the climate entity's min/max temperature; Z2M: also the *Max/Min heat setpoint limit* entities), so the other valves still get the full temperatures. The chip then shows *set 20.0° (max)* instead of a warning.
- Valve dots: green = programmed, orange blinking = programming in progress, red = programming failed **or** the valve is `unavailable` in HA right now. Hover a dot for the reason.

### Temperature history
With a room temperature sensor set, the bottom of the card shows **today** (or **yesterday**) laid out exactly like the schedule rows above: one column per half hour, in the colour and height of that half hour's target, with the room temperature as a line over it. So each column sits right under its cell in the grid. The rest of today is faded (planned), a line marks *now*. The scale is fixed at 5–35° (the Ally's range) on every card, so cards compare at a glance. Hover for exact values. The data comes from Home Assistant's history (recorder). Turn it off with *Show temperature history* in the editor.

### Presence (home mode)
Pick one or more **people** in the card editor (*Presence: people*). While **at least one of them is home**, blocks of the presets in *Presence: raise these presets* (default **Away**) are raised to *Presence: raise to* (default **Comfort**) – e.g. working from home on a weekday. One person home is enough. A change of who is home only counts after it lasted **30 min** (both ways, *Presence: delay*), so short trips or tracking glitches don't move the valves; the header shows a pending change (*🏠 from 10:30*, *🏠 Home · until 14:30*). The header shows **🏠 Home** and the raised target; it never lowers a room, and a Boost takes priority. **🏠 Home today** on the card does the same by hand until midnight.

It runs in the backend, so it works without the card open: valves stay in schedule mode, the temperature is set temporarily and re-applied after the valve's own block changes, and when nobody is home anymore the room goes straight back to the schedule. The card sends these settings to the backend by itself (no Save & program needed). Services: `pyscript.climate_schedule_settings`, `pyscript.climate_schedule_home_today`.

### Boost
**🔥 Boost** sets all valves of the card to a temperature for 30 min – 3 h, until the next block change, or until you cancel it, then returns them to the schedule. While it runs the header shows e.g. *24.0° Boost until 16:30*, and **Cancel boost** ends it early.

You can also just change the setpoint on the valve or in HA: in schedule mode the Ally keeps a manual setpoint **until its next block change** and then follows the schedule again. Boost does the same, but for a fixed time or until cancelled (if a block change falls inside a boost, the boost is re-applied right after it).

Services: `pyscript.climate_schedule_boost` (`schedule_id`, `temperature`, `minutes`, 0 = until next change, -1 = until cancelled) and `pyscript.climate_schedule_boost_cancel`, e.g. for an automation or a button.

#### Boost every room at once
One script can boost all rooms: it walks through every `pyscript.climate_schedule_*` entity and boosts each room to **its own Warm preset**, so each room keeps its own idea of warm (the [heating dashboard example](#heating-dashboard-example) instead uses one boost temperature for all rooms, set with − / + on the card):

<!-- GitHub Pages (Jekyll) would read the Home Assistant templates below as Liquid: keep them raw. {% raw %} -->
```yaml
script:
  heating_boost_all:
    alias: Heating – boost all rooms
    fields:
      minutes:
        default: 60
        selector:
          number: {min: 0, max: 720, step: 15, unit_of_measurement: min}
    sequence:
      - repeat:
          for_each: >-
            {{ states.pyscript | selectattr('entity_id', 'search', '^pyscript\.climate_schedule_')
               | map(attribute='entity_id') | list }}
          sequence:
            - variables:
                presets: "{{ state_attr(repeat.item, 'presets') or [] }}"
                warm: >-
                  {% set w = presets | selectattr('name', 'eq', 'Warm') | map(attribute='temp') | list %}
                  {{ w | first if w else (presets | map(attribute='temp') | max if presets else 25) }}
            - action: pyscript.climate_schedule_boost
              continue_on_error: true   # one room failing must not stop the others
              data:
                schedule_id: "{{ repeat.item | replace('pyscript.climate_schedule_', '') }}"
                temperature: "{{ warm }}"
                minutes: "{{ minutes | int(60) }}"
```
<!-- {% endraw %} -->

`minutes: 0` boosts each room until its own next block change, `minutes: -1` until you cancel it. A matching *cancel all* script (it calls `pyscript.climate_schedule_boost_cancel` for every room whose schedule entity has a `boost` attribute) and a ready-made **Boost · all rooms** card with *30 min / 1 h / 2 h / until next change / until cancelled / cancel* buttons are in the [heating dashboard example](#heating-dashboard-example).

#### Tip: limit the knob on the valve
The Ally's **Max heat setpoint limit** is 35° from the factory, so turning the knob to the end asks for 35° and keeps the valve fully open, and in schedule mode it stays that way until the next block change. Setting the limit lower (ZHA: the valve's *Max heat setpoint limit* number entity, Zigbee2MQTT: `max_heat_setpoint_limit`), e.g. to 26°, caps both the knob and HA. Keep it at or above your highest preset (usually *Warm*) and your boost temperature, otherwise a boost is cut to the limit; the chip then shows *set 26.0° (max)*. A lower limit on a single valve (e.g. 20° on one of two radiators in a room) works the same way, see *Valves with their own limits* above.

### Presets
Preset names, temperatures and colors are edited in the **card editor** (dashboard edit mode → edit the card), not on the card itself. The editor shows the presets the schedule uses now; after changing them the card shows a note and **Save & program** applies them. **Undo changes** in the editor goes back to the saved presets.

New presets are added at the end. Only the last preset can be removed, and only when no block uses it (paint it over first), because removing one would shift the others.

## Timeline card
A second card in the same file shows **today's schedule of every room**, one strip per room in the preset colours, with a line at *now*. A running Boost is drawn hatched from now to its end, and on **Tomorrow** too when it runs past midnight (e.g. *until cancelled*). On the right is each room's current target (tagged *boost* or *home* when one of those is active), and under the room name its temperature, if a sensor is set. **Tomorrow** switches to the next day's plan; the right column then shows each room's target at the same time tomorrow, marked by a dashed line. Hover a block for its times and preset.

```yaml
type: custom:danfoss-schedule-timeline-card
title: All rooms                # optional
rooms:                           # optional, default: every schedule the backend has, sorted by title
  - living_room                  # a schedule_id …
  - schedule_id: kids_room       # … or with a name and a room temperature sensor
    name: Kids room
    temperature_sensor: sensor.kids_room_temperature
tap_navigation: "#room-{id}"     # optional: a tap on a row goes here ({id} = schedule_id), e.g. to a Bubble Card pop-up
```

Instead of `tap_navigation` a row can run any Home Assistant action with `tap_action`; `{id}` in its texts becomes the room's `schedule_id`. For example, to open a [browser_mod](https://github.com/thomasloven/hass-browser_mod) popup card with `popup_card_id: heating-<schedule_id>`:

```yaml
tap_action:
  action: fire-dom-event
  browser_mod:
    service: browser_mod.popup
    data:
      popup_card_id: heating-{id}
```

It only reads the backend's `pyscript.climate_schedule_*` entities, so it needs no setup and changes nothing.

## Heating dashboard example
[`examples/heating-dashboard/`](examples/heating-dashboard/) is a complete heating dashboard to paste into the raw configuration editor: status chips, a *needs attention* banner, compact room tiles (one `button-card` template), a Bubble Card pop-up per room with its schedule card, the timeline card, a main thermostat, a heat-demand chart per floor and a maintenance view with every valve's battery and status. It needs button-card, Mushroom, Bubble Card and ApexCharts card. The [guide](examples/heating-dashboard/README.md) lists what to replace and how to add a room.

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/heating-dashboard/overview.png" width="820" alt="Heating dashboard example: chips, attention banner, room tiles, main thermostat, timeline and heat-demand chart">

## Extras

### Valve alerts (optional)
Phone notifications for valve problems, independent of the card:
- [`extras/danfoss_alerts.yaml`](extras/danfoss_alerts.yaml) – a package with two sensors: *Danfoss problems* (error codes from ZHA `sensor.danfoss_*_software_error` / Z2M `sensor.danfoss_*_system_status_code`, a valve without contact for 30 min, battery under 20 %, valves the schedule couldn't program) and a small memory for the automation. Put it in `/config/packages/` and enable packages in `configuration.yaml` (`homeassistant: packages: !include_dir_named packages`), then restart.
- [`extras/danfoss_alerts_automation.yaml`](extras/danfoss_alerts_automation.yaml) – the notification automation. Add it in the UI (Settings → Automations → Create automation → ⋮ → *Edit in YAML* → paste → Save) so it stays editable there, and pick your phone in the two notify actions.

A problem is sent once it has lasted **10 minutes** (`confirm_minutes`), so a valve dropping out for a minute sends nothing; each problem is sent once, and "all OK" when everything that was sent is solved. Valves are matched by entity ids starting with `danfoss_`.

## Troubleshooting
| You see | What it means / what to do |
|---|---|
| **Backend not loaded** on the card | `climate_schedule.py` is missing or pyscript didn't load it. Copy it to `/config/pyscript/`, check the two pyscript settings in [Step 1](#1-install-the-backend-pyscript), run *pyscript: Reload* and look for pyscript errors in the Home Assistant log. |
| A **red dot** on a valve | Programming failed. Hover the dot for the Zigbee error. `NWK_NO_ROUTE` or a timeout means the valve wasn't reachable: check the Zigbee mesh and the battery, then click the red dot to retry that valve, or press **Re-sync**. Failed valves are also retried on their own after 15 min, 1 h and 3 h. |
| A valve marked **unavailable** / no contact | Home Assistant can't reach the valve, so nothing can be sent to it (tap the valve chip for details). Wake it with its button, or take the batteries out for 10 s. The schedule is sent again on its own once it is back. |
| ⚠ *the valve clock is probably 2 h behind* | ZHA doesn't set the valve clock. The backend sets it once a day at 03:05 and before programming; to do it now, call `pyscript.climate_schedule_sync_time`. |
| A valve **ignores the schedule** and holds one temperature | It dropped out of schedule mode (e.g. after a firmware update or a reset). The daily check re-programs it; **Re-sync** does it right away. |
| A row turns **red** and Save is disabled | That day has more than 6 temperature blocks, the Danfoss limit. Merge some blocks. |
| A valve shows *set 20.0° (max)* | The valve has its own max/min limit; its copy of the schedule is fitted into it. Not an error. |
| The card looks old after an update | Reload the page; in the Companion app use **Settings → Reset frontend cache**. |

## Reference

### Services
| Service | What it does |
|---|---|
| `pyscript.climate_schedule_save` | Save a schedule and program its valves (the card calls it on **Save & program**). |
| `pyscript.climate_schedule_push` | Program the valves of a schedule again (`schedule_id`, optional `valve` for just one). **Re-sync** on the card. |
| `pyscript.climate_schedule_delete` | Delete a schedule and put its valves back into plain setpoint mode. |
| `pyscript.climate_schedule_boost` | Boost: `schedule_id`, `temperature`, `minutes` (0 = until the next block change, -1 = until cancelled). |
| `pyscript.climate_schedule_boost_cancel` | End a running boost (`schedule_id`). |
| `pyscript.climate_schedule_sync_time` | Set the valve clocks and check schedule mode now (ZHA valves). |
| `pyscript.climate_schedule_settings` | Presence settings of a schedule (the card sends them by itself). |
| `pyscript.climate_schedule_home_today` | Home mode by hand until midnight (`schedule_id`, `enable`). **🏠 Home today** on the card. |

### Files
| File | Goes to |
|---|---|
| `dist/danfoss-schedule-card.js` | installed by the Marketplace / HACS (or `/config/www/danfoss-schedule-card.js` manually) |
| `pyscript/climate_schedule.py` | `/config/pyscript/climate_schedule.py` (always by hand) |
| `extras/` | optional valve alerts, see [Extras](#extras) |
| `examples/heating-dashboard/` | heating dashboard example, see [Heating dashboard example](#heating-dashboard-example) |
| `preview.html` | local preview with a simulated Home Assistant (not needed in Home Assistant) |

### Recorder (optional)
Keep the schedule entities out of the recorder:
```yaml
recorder:
  exclude:
    entity_globs: [pyscript.climate_schedule_*]
```

<details>
<summary><b>How the valves are kept in sync</b> (details)</summary>

- On **Save**: `ClearWeeklySchedule`, then one `SetWeeklySchedule` per group of identical days (e.g. Mon–Fri + Sat–Sun = 2 commands), then `programming_operation_mode = 1`. Each valve is tried twice, 30 s apart; if all fail, that valve alone is tried again after 15 min, 1 h and 3 h (the tooltip shows the next try, and clicking the red dot retries it right away). A red dot shows the Zigbee error (hover it); `NWK_NO_ROUTE` or timeouts mean the valve wasn't reachable: check the mesh, then press **Re-sync**.
- The Ally **loses its schedule after a battery change or OTA**, so the schedule is re-pushed automatically:
  - when a valve comes back from `unavailable` (60 s later, only that valve; ignored in the first 10 min after HA/pyscript starts, since a restart doesn't erase schedules, and ignored when 3 or more valves come back within 3 min: that is a Zigbee coordinator/mesh reconnect, the valves kept their schedule, and re-pushing all of them at once would flood the network)
  - every night at 03:15, **only if** *Re-program valves every night* (`nightly_resync: true`) is on. Off by default: once the schedule is final nothing needs to touch the valves, and re-writing it adds Zigbee traffic for no gain.
  - manually with **Re-sync**
- **Valve clocks (ZHA):** ZHA doesn't set the Danfoss clock, so valves can run in UTC or without summer time and switch blocks hours late (the card's ⚠ tooltip then says *"the valve clock is probably 2 h behind"*). The backend writes the valve clock – UTC time, time zone and daylight-saving rules, like Zigbee2MQTT does – before programming (if not done in the last 20 h) and once a day at 03:05, one valve at a time. ZHA sends each value as its own Zigbee message, so only what a valve doesn't have yet is written: normally just the time (all values again after a battery change). A failed clock write never fails or retries the schedule programming. `pyscript.climate_schedule_sync_time` does it on demand. Zigbee2MQTT sets the clock itself.
- **Schedule mode check:** after a firmware update, a reset or a change in the valve's own menu, the Ally can be back in plain setpoint mode. It still has the schedule in memory but ignores it, and holds the last setpoint for days (one valve here held 25 °C for at least 10 days, most likely since its firmware update). Once a day, right after the clock sync, each valve of a native schedule is asked for `programming_operation_mode`, one valve at a time; a valve with the schedule bit off is re-programmed (and logs a warning). ZHA: the attribute is read from the valve itself, not from ZHA's cache. Zigbee2MQTT: its `programming_operation_mode` entity, refreshed with a `get` first. A valve that doesn't answer is skipped until the next day. `pyscript.climate_schedule_sync_time` runs the check too (ZHA valves).
- Switching a schedule to `mode: ha`, or deleting it, puts the valves back into plain setpoint mode.

</details>

## Support
If this saves you time or you just like it, you can buy me a beer 🍺 Thank you!

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/T6Y62BTXSZ)
