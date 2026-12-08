# set_rooms wire format (v1)

The Abstract Thermostats integration pushes room state to the dial with
`esphome.<node>_set_rooms`. The thermostat_rooms blueprint still implements the
same wire format when the integration is not installed.

```
v1;<record>[;<record>…]
```

Each record (pipe-separated, up to six rooms):

```
area_id|name|temperature|target|action|icon|schedule
```

| Field | Meaning |
|-------|---------|
| `area_id` | Home Assistant area id |
| `name` | Display name (max 40; no `\|` or `;`) |
| `temperature` | Current room temperature, or empty |
| `target` | Effective setpoint, or empty |
| `action` | `heating` \| `cooling` \| `off` \| `idle` |
| `icon` | Blueprint icon key (optional) |
| `schedule` | Active Abstract Thermostats schedule name (optional, max 40) |

Rules:

- Prefix must be exactly `v1;`. A bad prefix must not clear the previous room list on the device.
- Empty temperature/target mean unknown.
- `schedule` empty means manual control (no active schedule, or integration not installed).
- Producer binds schedule name from room climate attributes `automation_entity_id`
  and `active_schedule_name` when a schedule is active and the room is not on hold.
