<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/icon.png" width="96" align="right" alt="">

# Danfoss Schedule Card

Week schedules for Danfoss Ally radiator valves (ZHA and/or Zigbee2MQTT). The schedule is written into the valves, so they keep following it even when Home Assistant or Zigbee is down.

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/schedule-card.png" width="560" alt="Schedule card">

- Drag to paint days × hours, with editable presets (name, temperature, colour) and the Danfoss 6-blocks-per-day check
- **Boost** for 30 min – 3 h, **home mode** when someone is home, **Home today** by hand
- Room temperature history under the schedule, valve setpoints, battery and status on the card
- Valves re-programmed automatically after a battery change, clock and schedule mode checked daily
- **New in v1.20: timeline card** – today's (or tomorrow's) schedule of every room on one card, in the same file
- **Heating dashboard example** – room tiles, pop-ups, chips, heat-demand chart and a maintenance view, ready to paste (see `examples/heating-dashboard/` in the repository)

<img src="https://raw.githubusercontent.com/Thoky81/ha-danfoss-schedule-card/main/images/timeline.png" width="520" alt="Timeline card">

> **Requires the pyscript backend.** This installs only the card: copy `pyscript/climate_schedule.py` to `/config/pyscript/` by hand. See *Quick start* in the README.

If this saves you time, you can buy me a beer 🍺

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/T6Y62BTXSZ)
