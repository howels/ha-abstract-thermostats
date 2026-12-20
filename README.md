# Abstract Thermostats

Home Assistant custom integration that owns the rotary thermostat hub: configuration (formerly the thermostat_rooms blueprint), per-room climates, schedules, and the `room_targets` text map. Pair it with [esphome-thermostat](https://github.com/howels/esphome-thermostat) firmware.

Modes match the rotary thermostat menu: **Off**, **Heat**, **Cool**, **Heat/Cool**.

**Hub device** (one per config entry) owns `text.*_room_targets` and is parent of each room climate. Schedules and targets share `.storage/abstract_thermostats`. The coordinator pushes `set_rooms`, `set_controller`, and `set_weather` to the master dial and to every extra screen on that entry. A disabled thermostat_rooms automation is ignored. If that automation stays enabled, set **Abstract Thermostats owns dial** so the blueprint does not command the same rooms.

## Behaviour

| Mode | Effect |
|---|---|
| Off | Switches radiator valves and air conditioning in the area off |
| Heat | Turns valves to heat. A room 0.5°C above target closes its valve and stops a heat-mode air conditioner. The boiler follows rooms that are still short of heat |
| Cool | Switches valves off and runs AC in cool |
| Heat/Cool | Heats when the room is below target, cools when above |

Policy (central heating limits, AC assist, offsets, runaway guard) is read from the selected blueprint automation. Room membership follows the blueprint rules: climate entities with a cool mode are AC; other climate entities in the area are radiator valves; the configured central heating entity is excluded.

Empty **Radiator valves** / **Air conditioning** selectors on that automation are filled from the area and saved into `automations.yaml` (service `abstract_thermostats.populate_room_selectors`, also run on setup and on Reload rooms). Non-empty lists are left alone as manual overrides. Clear a list and save, then reload rooms or wait for the automation run, to re-discover.

A room with an active schedule follows that schedule until a manual change. The hold lasts until the next schedule entry. A room with no active schedule keeps the mode last set on that room. A manual change of the central mode is copied onto every room. Boiler demand does not change room mode.

A manual change of the central heating mode or setpoint is stored until the earliest next schedule entry and survives a restart. The hold stops demand only while the boiler is already in heat above the setpoint the rooms require. Demand still turns the boiler off when every room is within 0.5°C of its target or above it, and still raises it when a room is short of the live setpoint. The heat command is the highest of those targets, capped by the central maximum. A missing room climate does not turn the boiler off. A dial change during a boiler write stops the rest of that write.

## Room schedules

Free-form daily schedules are stored in Home Assistant `.storage` (`abstract_thermostats.schedules`), not on the ESPHome `room_targets` text entity (that entity remains the short `area=21.0;…` setpoint map). Wire formats and the schedule JSON shape are documented under [`contract/`](contract/).

Each room may have several named schedules; at most one is active. An entry is a time, a mode (`heat` / `cool` / `heat_cool` / `off`), and a setpoint (omitted when off). The integration applies the current entry every minute, on startup, and when schedules change. Manual dial or climate changes while a schedule is active hold until the next entry (hold is persisted). Choosing that schedule again on the dial clears the hold and resumes it. Clear schedule on the dial, or deactivate the schedule in the card, leaves the room on manual control.

Invalid service writes raise `ServiceValidationError` with field paths. Storage load coerces bad rows and surfaces `schedule_status` / `schedule_issues` on the room climate without unloading the integration. Room climate attributes also expose `schedules`, `active_schedule_id`, `active_schedule_name`, and `schedule_hold_until`. Services: `set_room_schedules`, `upsert_schedule`, `remove_schedule`, `set_active_schedule`.

### Schedule card

Released builds auto-load `/abstract_thermostats/schedule-card.js` via the frontend. After updating the integration, restart Home Assistant once, hard-refresh the browser, then add:

```yaml
type: custom:abstract-thermostats-schedule-card
title: Room schedules
# entity: climate.living_room   # optional default room
```

### Boiler card

The boiler card reads recorder history for the room climates and the central climate. It plots the recorded boiler setpoint against the demand those rooms required. Shaded intervals are times the boiler stayed in heat while no room was short. The default window is seven days. No extra sensors are created.

```yaml
type: custom:abstract-thermostats-boiler-card
# hours: 168
# entry_id:   # only when more than one thermostat hub is loaded
```

### Heat route

[`docs/heat-route.md`](docs/heat-route.md) describes the Heat route device, the help text for each control, and the chart card. The rated coefficient stays 4.0 until you enter the figure from your outdoor unit.

**Local test without an integration restart.** Copy the card into Home Assistant `config/www` (served as `/local/…`), add a Lovelace resource, and hard-refresh the browser after each edit:

```bash
# from the repo root; set HA_HOST / HA_CONFIG_DIR if needed
./scripts/push-schedule-card.sh
```

Then in **Settings → Dashboards → Resources** add:

| Field | Value |
|---|---|
| URL | `/local/abstract-thermostats-schedule-card.js?v=1` |
| Type | JavaScript module |

Bump `?v=` when the browser caches an old file. Remove that resource once a released build auto-loads the card.

The card lists abstract room climates, creates and renames schedules, edits entries on a 24-hour setpoint graph (heat / cool / heat-cool / off), and can disable or delete a schedule. The ESPHome dial shows Manual or Schedule control and can select a room mode or an active schedule. It does not edit schedule JSON. `esphome.thermostat_room_mode` sets the room climate mode. `esphome.thermostat_room_schedule` calls `set_active_schedule` for that area; an empty `schedule_id` clears it, and selecting the current schedule clears a hold.

## Device sensors

Each room device also exposes diagnostic sensors so the device page shows the same detail as the blueprint and ESPHome UI:

| Sensor | Meaning |
|---|---|
| Room temperature | Resolved room temperature used for control |
| Temperature sensors | Median of configured/area temperature sensors, with per-entity readings |
| Radiator valve temperature / setpoint | Median TRV current temperature and active setpoints, with per-entity maps |
| Air conditioning temperature / setpoint | Median AC current temperature and active setpoints, with per-entity maps |
| Central heating setpoint | Shared central climate setpoint and mode |
| Requested target | Room target stored on the ESPHome thermostat |
| Heating / cooling max offset | Blueprint offset limits for that room |
| Room icon | Blueprint icon key (and matching Material icon) |
| Temperature source | Which class produced the room temperature |
| Action | Aggregated heating / cooling / idle / off across room units |

## Attributes

Each room climate still exposes linked entities and the last control decision:

| Attribute | Meaning |
|---|---|
| Temperature sensors | Room sensors used for the current temperature (configured sensor, else area temperature sensors) |
| Radiator valves | TRVs in the area |
| Air conditioning | AC units in the area |
| Central heating | Shared central climate entity |
| Temperature source | Which class of sensor produced the room temperature |
| Control path | Off / Heat / Cool / Idle at target |
| Setpoint actions | Per-actuator commands with reasons (offsets, central cap, AC assist, runaway guard) |
| Schedules | Named daily schedules for the room (from `.storage`) |
| Active schedule id / name | Currently active schedule, if any |
| Schedule hold until | Manual override expiry while a schedule remains active |
| Schedule status / issues | `ok` / `empty` / `degraded`, plus capped validation messages |

Entity-id attributes render as links in the more-info dialog.

## Install

1. Copy `custom_components/abstract_thermostats` into Home Assistant `config/custom_components/`, or add this repository in HACS as a custom integration.
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **Abstract Thermostats**.
4. Import from an existing thermostat_rooms automation, or select the master ESPHome thermostat and configure rooms in **Configure**.
5. Open **Configure** → **Screens** and select every extra howels thermostat. They share this entry. Do not add a second Abstract Thermostats entry for the same rooms.
6. Leave the thermostat_rooms automation disabled. If it stays enabled, re-import the blueprint, enable **Abstract Thermostats owns dial**, and reload the automation.

Edit rooms, policy, and screens under the integration options. Wire contracts live in [`contract/`](contract/).

## Startup

Setup reads the bound automation once and yields. If that automation is not loaded yet, the entry raises `ConfigEntryNotReady` and platforms stay unloaded so registry rows remain. Home Assistant retries after startup (same pattern as MoonLight / WLED). Actuator `climate` and `text` service calls are non-blocking, so an offline TRV or AC cannot stall Core. Control apply waits until Core is `running`.

The integration is a **hub**: one config entry creates one climate device per room. Add it under Settings → Devices & services → Add integration (not Helpers).

## Requirements

- Home Assistant 2025.1 or newer
- One howels thermostat ESPHome device as the master dial. Extra screens of the same project attach to that config entry under **Configure** → **Screens**.
- A thermostat_rooms automation is optional. A disabled automation does not drive the dials. An enabled automation still needs **Abstract Thermostats owns dial** so it does not command the same rooms.
