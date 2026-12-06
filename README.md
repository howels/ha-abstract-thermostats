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

## Attributes

Each room climate exposes linked entities and the last control decision:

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

## Requirements

- Home Assistant 2025.1 or newer
- A loaded automation from the `thermostat_rooms.yaml` blueprint (path ending in that filename)
