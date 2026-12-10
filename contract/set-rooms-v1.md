# set_rooms wire format (v1)

The Abstract Thermostats integration pushes room state to the dial with
`esphome.<node>_set_rooms`. The thermostat_rooms blueprint still implements the
same wire format when the integration is not installed.

```
v1;<record>[;<record>…]
```

Each record (pipe-separated, up to six rooms):

```
area_id|name|temperature|target|action|icon|schedule|mode|hold|schedules
```

`mode`, `hold` and `schedules` are optional. A record that ends at `schedule` is valid. Firmware that only reads seven fields ignores the rest.

| Field | Meaning |
|-------|---------|
| `area_id` | Home Assistant area id |
| `name` | Display name (max 40; no `\|` or `;`) |
| `temperature` | Current room temperature, or empty |
| `target` | Effective setpoint, or empty |
| `action` | `heating` \| `cooling` \| `off` \| `idle` |
| `icon` | Blueprint icon key (optional) |
| `schedule` | Schedule name currently in effect (optional, max 40) |
| `mode` | Room HVAC mode: `off`, `heat`, `cool`, `heat_cool`, or empty |
| `hold` | `1` while a manual change suspends the active schedule, otherwise empty |
| `schedules` | Up to six `id~name` pairs, comma-separated. `*` before an id marks it active. A trailing `+N` counts schedules that did not fit |

Rules:

- Prefix must be exactly `v1;`. A bad prefix must not clear the previous room list on the device.
- Empty temperature/target mean unknown.
- `schedule` empty means manual control. That includes a hold, no active schedule, or the integration not being installed.
- Producer binds `schedule` from `active_schedule_name` when a schedule is active and the room is not on hold. A climate target replaces the displayed setpoint only when that attribute is present.
- `schedules` lists schedules that have at least one entry. It still lists the active schedule during a hold, so the dial can select it again. Selecting a schedule calls `abstract_thermostats.set_active_schedule`, which clears the hold. An empty schedule id clears the active schedule.
- The dial sets the room mode with `esphome.thermostat_room_mode` and the active schedule with `esphome.thermostat_room_schedule`. Both events carry `node`, `room` (area id), and either `hvac_mode` or `schedule_id`.
