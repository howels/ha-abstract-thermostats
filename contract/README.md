# Shared contracts (Abstract Thermostats ↔ ESPHome thermostat)

Identical copies live in [esphome-thermostat](https://github.com/howels/esphome-thermostat)/`contract/`.

| File | Owner | Consumers |
|------|-------|-----------|
| [room-schedules-v1.schema.json](room-schedules-v1.schema.json) | HA `.storage` via `ha-abstract-thermostats` | Integration, Lovelace card |
| [set-rooms-v1.md](set-rooms-v1.md) | Abstract Thermostats integration (blueprint fallback) | Firmware `thermostat_rooms.h`, dial UI |
| [room-targets-v1.md](room-targets-v1.md) | ESPHome `text.*_room_targets` | Blueprint, integration |

Schedule JSON is never stored on the ESPHome text entity (255-char limit). The dial receives the effective target, the in-effect schedule name, the room mode, the hold flag, and up to six schedule ids over `set_rooms`.
