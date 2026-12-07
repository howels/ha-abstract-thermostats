# Abstract Thermostats

Home Assistant custom integration that creates one abstract `climate` device per room configured in a [esphome-thermostat](https://github.com/howels/esphome-thermostat) **Thermostat rooms controller** automation.

Modes match the rotary thermostat menu: **Off**, **Heat**, **Cool**, **Heat/Cool**.

## Behaviour

| Mode | Effect |
|---|---|
| Off | Switches radiator valves and air conditioning in the area off |
| Heat | Turns valves on, raises central heating when allowed, adjusts or assists AC heat |
| Cool | Switches valves off and runs AC in cool |
| Heat/Cool | Heats when the room is below target, cools when above |

Policy (central heating limits, AC assist, offsets, runaway guard) is read from the selected blueprint automation. Room membership follows the blueprint rules: climate entities with a cool mode are AC; other climate entities in the area are radiator valves; the configured central heating entity is excluded.

Empty **Radiator valves** / **Air conditioning** selectors on that automation are filled from the area and saved into `automations.yaml` (service `abstract_thermostats.populate_room_selectors`, also run on setup and on Reload rooms). Non-empty lists are left alone as manual overrides. Clear a list and save, then reload rooms or wait for the automation run, to re-discover.

HVAC mode (Off / Heat / Cool / Heat/Cool) mirrors the central heating climate that the ESPHome dial writes. Changing mode on a room climate writes the same mode back to that central entity so the dial stays aligned.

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

Entity-id attributes render as links in the more-info dialog.

## Install

1. Copy `custom_components/abstract_thermostats` into Home Assistant `config/custom_components/`, or add this repository in HACS as a custom integration.
2. Restart Home Assistant.
3. Settings → Devices & services → Add integration → **Abstract Thermostats**.
4. Select the Thermostat rooms controller automation.

After changing rooms or policy on that automation, open the integration options and submit **Reload rooms**, or wait for the one-minute refresh of targets and setpoints. Adding or removing rooms requires that reload so climate devices are recreated.

## Startup

Setup reads the bound automation once and yields. If that automation is not loaded yet, the entry raises `ConfigEntryNotReady` and platforms stay unloaded so registry rows remain. Home Assistant retries after startup (same pattern as MoonLight / WLED). Actuator `climate` and `text` service calls are non-blocking, so an offline TRV or AC cannot stall Core. Control apply waits until Core is `running`.

The integration is a **hub**: one config entry creates one climate device per room. Add it under Settings → Devices & services → Add integration (not Helpers).

## Requirements

- Home Assistant 2025.1 or newer
- A loaded automation from the `thermostat_rooms.yaml` blueprint (path ending in that filename)
