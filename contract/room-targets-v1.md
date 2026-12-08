# room_targets text map (v1)

Integration hub `text.*_room_targets` on the config-entry device (`native_max_length` 255). ESPHome template text with suffix `_room_targets` remains a read/write fallback when the hub entity is absent.

```
area_id=21.0;other_area=19.5
```

| Rule | Detail |
|------|--------|
| Separators | `;` between pairs, `=` between area id and value |
| Values | One decimal place (`%.1f`) |
| Bad pairs | Skipped (missing `=`, non-numeric value) |
| Bad area ids | Must not contain `=` or `;` |

The map holds current requested setpoints. It is persisted in Home Assistant `.storage` (`abstract_thermostats` v2, `room_targets` per config entry) and mirrored on the hub text entity. Schedules live in the same store under `rooms`.