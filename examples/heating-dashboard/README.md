# Heating dashboard example

A complete heating dashboard built around the schedule card: compact room tiles, a room pop-up with the full schedule card, today's plan of every room, a heat-demand chart and a maintenance view of all valves. Paste one YAML file, replace the entity ids, done.

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/heating-dashboard/overview.png" width="820" alt="Heating dashboard: status chips, attention banner, room tiles, main thermostat, timeline of all rooms and the heat-demand chart">

| Room pop-up (tap a tile) | Phone, dark theme |
|---|---|
| <img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/heating-dashboard/room-popup.png" width="480" alt="Bubble Card pop-up with the room's schedule card"> | <img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/heating-dashboard/phone.png" width="240" alt="The dashboard on a phone: chips, banner and room tiles"> |

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/heating-dashboard/maintenance.png" width="820" alt="Maintenance view: every valve with battery, status, how far it is open, setpoint source and last programming">

## What is on it

**Overview**
- **Status chips**: outside temperature, heating on or idle, who is home, how many valves are open, valve problems.
- **Needs attention** banner, only while something is wrong (valve offline, low battery, clock, not programmed), with what to do about it.
- **Room tiles** (one `button-card` template for all rooms): room temperature, target, the current preset (and *home* when home mode is on), one bar per valve showing how far it is open, a red frame when a valve is offline, and a short hint such as *warming up* or *2.5° short, valve fully open*.
- **Room pop-ups**: a tap on a tile, or on a row of the timeline, opens a Bubble Card pop-up with the room's schedule card. This is where you edit the schedule.
- **Main thermostat**: a thermostat card for the thermostat that switches your boiler or heat pump (any `climate` entity).
- **Boost · all rooms**: boost every room to one temperature (set with − / + on the card, e.g. 28°) for 30 min, 1 h, 2 h, until each room's next block change or until you cancel it, or cancel all boosts. The card shows how long is left, when the rooms go back to their schedule and each boosted room with its temperature, and the button of the running boost lights up. It uses the boost temperature helper and the two scripts in [`heating_dashboard_package.yaml`](heating_dashboard_package.yaml).
- **Schedules**: the timeline card, today's or tomorrow's plan of every room.
- **Heat demand**: how far the valves on each floor are open over the last 24 hours, when the main thermostat was calling for heat, and the outside temperature.

**Maintenance**
- Every `climate.danfoss_*` valve in one table, lowest battery first: battery, errors, open window, how far it is open, where the setpoint came from (schedule or by hand) and when the backend last programmed it.
- Battery trend of all valves over 90 days.

## What you need

| | |
|---|---|
| Backend and cards | the [pyscript backend](../../README.md#1-install-the-backend-pyscript) and this card (`danfoss-schedule-card` + `danfoss-schedule-timeline-card`) |
| Dashboard cards (HACS / Marketplace) | [button-card](https://github.com/custom-cards/button-card), [Mushroom](https://github.com/piitaya/lovelace-mushroom), [Bubble Card](https://github.com/Clooos/Bubble-Card), [ApexCharts card](https://github.com/RomRider/apexcharts-card) |
| Problem sensor | [`extras/danfoss_alerts.yaml`](../../extras/danfoss_alerts.yaml) (`sensor.danfoss_problems`, for the chip and the banner) |
| Heat-demand helpers, boost temperature and boost scripts | [`heating_dashboard_package.yaml`](heating_dashboard_package.yaml) (one average per floor for the chart, the boost temperature and the *boost all rooms* / *cancel all boosts* scripts) |
| Time sensor | the *Time & Date* integration with the **Time** sensor (`sensor.time`), so the tiles refresh every minute |

The example expects the entity ids the backend and ZHA create, with valves named `danfoss_*`:

| Example entity | What it is |
|---|---|
| `pyscript.climate_schedule_<schedule_id>` | the room's schedule, created by the backend |
| `climate.danfoss_living_room_1` | a valve |
| `sensor.danfoss_living_room_1_pi_heating_demand` | how far that valve is open (ZHA; Zigbee2MQTT calls it `..._pi_heating_demand` too) |
| `sensor.danfoss_living_room_1_battery` | its battery |
| `sensor.living_room_temperature` | a room temperature sensor (optional; without one the valves' own reading is used) |
| `climate.main_thermostat` | your main thermostat (the one that switches the boiler or heat pump) |
| `sensor.outdoor_temperature` | an outside temperature sensor |
| `person.alex`, `person.sam` | the people for home mode (only in rooms that use it) |

## Set it up

1. Install the four dashboard cards and set up the backend and the schedule card (see the main [README](../../README.md#quick-start)).
2. Put [`extras/danfoss_alerts.yaml`](../../extras/danfoss_alerts.yaml) and [`heating_dashboard_package.yaml`](heating_dashboard_package.yaml) in `/config/packages/`. `configuration.yaml` needs
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
   Restart Home Assistant.
3. **Settings → Dashboards → Add dashboard → New dashboard from scratch**, open it, then **pencil → ⋮ → Raw configuration editor**, and paste [`dashboard.yaml`](dashboard.yaml).
4. Replace the example entity ids with yours: search for `living_room`, `kitchen`, `office`, `hallway`, `bedroom`, `kids_room`, `climate.main_thermostat`, `sensor.outdoor_temperature` and `person.`. Save.

The rooms keep their schedule ids (`schedule_id`) from the schedule card. If you already use the schedule card on another dashboard, use the same ids here and the schedules show up straight away.

## Add or remove a room

A room appears in three places, all in `dashboard.yaml`:

1. **Tile** in the *Rooms* section:
   ```yaml
   - type: custom:button-card
     template: heating_room
     entity: pyscript.climate_schedule_bathroom
     variables:
       title: Bathroom
       temp_sensor: sensor.bathroom_temperature
       climates: [climate.danfoss_bathroom]
       # presence: [person.alex, person.sam]   # only if the room uses home mode
       # color: teal                           # optional: tints the tile (any CSS colour)
     triggers_update: [sensor.bathroom_temperature, climate.danfoss_bathroom, sensor.danfoss_bathroom_pi_heating_demand, sensor.time]
     tap_action:
       action: navigate
       navigation_path: "#heating-bathroom"
     grid_options:
       columns: 6
       rows: auto
   ```
   `triggers_update` lists everything the tile shows, so it redraws only when one of them changes.
2. **Row** in the timeline card (`rooms:`): `schedule_id`, `name` and `temperature_sensor`.
3. **Pop-up** in the last section: a Bubble Card pop-up with `hash: "#heating-bathroom"` and the room's schedule card inside. The hash must match the tile's `navigation_path`.

For the heat-demand chart, add the valve's `_pi_heating_demand` sensor to its floor in `heating_dashboard_package.yaml`. The Maintenance view and the chips pick up new `climate.danfoss_*` valves on their own, only the 90-day battery chart lists its sensors by name.

## Tips

- **One floor or three?** Each floor is a subtitle heading in the *Rooms* section, one helper in the package and one line in the chart. Add or remove all three together.
- **No main thermostat?** Delete the *Main thermostat* section, the *Heating on / idle* chip and the *Heating on* series of the chart.
- **Tiles on a phone** sit two per row (`columns: 6` of 12). Use `columns: 4` for three per row on a wide screen.
- The screenshots on this page come from a test Home Assistant with made-up valves, rendered from this exact `dashboard.yaml`.
