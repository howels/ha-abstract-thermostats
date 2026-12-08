"""Per-room temperature schedules stored in Home Assistant `.storage`."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, time
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    SCHEDULE_STATUS_DEGRADED,
    SCHEDULE_STATUS_EMPTY,
    SCHEDULE_STATUS_OK,
)
from .schedule_schema import (
    ValidationIssue,
    normalise_time,
    summarise_issues,
    validate_room_schedule,
    validate_room_schedules,
    validate_schedule_entry,
)
from .schedules_models import RoomSchedule, ScheduleEntry

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 2
STORAGE_KEY = DOMAIN
LEGACY_STORAGE_VERSION = 1
LEGACY_STORAGE_KEY = f"{DOMAIN}.schedules"

# Re-export models and helpers used by climate, services, and tests.
__all__ = [
    "RoomSchedule",
    "ScheduleEntry",
    "ScheduleStore",
    "ValidationIssue",
    "active_schedule",
    "async_get_schedule_store",
    "async_setup_schedule_store",
    "next_entry_boundary",
    "normalise_time",
    "parse_room_schedule",
    "parse_room_schedules",
    "parse_schedule_entry",
    "resolve_entry_at",
    "room_document",
    "summarise_issues",
]


def parse_schedule_entry(raw: Any) -> ScheduleEntry | None:
    """Lenient parse of one entry (storage / attributes)."""
    entry, _issues = validate_schedule_entry(raw)
    return entry


def parse_room_schedule(
    raw: Any, *, force_id: str | None = None
) -> RoomSchedule | None:
    """Lenient parse of one schedule."""
    schedule, _issues = validate_room_schedule(
        raw, force_id=force_id, strict_entries=False
    )
    return schedule


def parse_room_schedules(raw: Any) -> list[RoomSchedule]:
    """Lenient parse of a room's schedules list."""
    schedules, _issues = validate_room_schedules(raw, strict=False)
    return schedules


def _minutes_since_midnight(value: time) -> int:
    return value.hour * 60 + value.minute


def _parse_hhmm(value: str) -> time | None:
    clock = normalise_time(value)
    if clock is None:
        return None
    hour, minute = clock.split(":")
    return time(int(hour), int(minute))


def resolve_entry_at(
    entries: tuple[ScheduleEntry, ...] | list[ScheduleEntry],
    when: datetime,
) -> ScheduleEntry | None:
    """Return the last entry whose time is at or before ``when`` (wraps midnight)."""
    if not entries:
        return None
    ordered = sorted(entries, key=lambda item: item.time)
    now_mins = when.hour * 60 + when.minute
    current: ScheduleEntry | None = None
    for entry in ordered:
        parsed = _parse_hhmm(entry.time)
        if parsed is None:
            continue
        if _minutes_since_midnight(parsed) <= now_mins:
            current = entry
        else:
            break
    if current is not None:
        return current
    return ordered[-1]


def next_entry_boundary(
    entries: tuple[ScheduleEntry, ...] | list[ScheduleEntry],
    when: datetime,
) -> datetime | None:
    """Return the next entry start after ``when`` (may be tomorrow)."""
    if not entries:
        return None
    ordered = sorted(entries, key=lambda item: item.time)
    now_mins = when.hour * 60 + when.minute
    for entry in ordered:
        entry_time = _parse_hhmm(entry.time)
        if entry_time is None:
            continue
        if _minutes_since_midnight(entry_time) > now_mins:
            return when.replace(
                hour=entry_time.hour,
                minute=entry_time.minute,
                second=0,
                microsecond=0,
            )
    first = _parse_hhmm(ordered[0].time)
    if first is None:
        return None
    tomorrow = when + timedelta(days=1)
    return tomorrow.replace(
        hour=first.hour, minute=first.minute, second=0, microsecond=0
    )


def active_schedule(
    schedules: list[RoomSchedule] | tuple[RoomSchedule, ...],
) -> RoomSchedule | None:
    """Return the active schedule that has at least one entry, if any."""
    for schedule in schedules:
        if schedule.active and schedule.entries:
            return schedule
    return None


def room_document(
    schedules: list[RoomSchedule],
    *,
    hold_until: datetime | None = None,
) -> dict[str, Any]:
    """Serialise one room's schedules (and optional hold) for storage."""
    data: dict[str, Any] = {
        "schedules": [schedule.as_dict() for schedule in schedules]
    }
    if hold_until is not None:
        data["hold_until"] = hold_until.isoformat()
    return data


def _parse_hold(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = dt_util.parse_datetime(str(raw))
    except (TypeError, ValueError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return parsed


class ScheduleStore:
    """Persistent schedule document keyed by config entry id."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._data: dict[str, Any] = {"entries": {}}
        self._holds: dict[tuple[str, str], datetime] = {}
        self._room_issues: dict[tuple[str, str], list[str]] = {}

    def _empty_entry_block(self) -> dict[str, Any]:
        return {"room_targets": {}, "rooms": {}}

    def _entry_block(self, entry_id: str, *, create: bool = True) -> dict[str, Any]:
        """Return the unified document for one config entry."""
        entries = self._data.setdefault("entries", {})
        if create:
            block = entries.setdefault(entry_id, self._empty_entry_block())
        else:
            block = entries.get(entry_id)
            if not isinstance(block, dict):
                return self._empty_entry_block()
        if not isinstance(block.get("room_targets"), dict):
            block["room_targets"] = {}
        if not isinstance(block.get("rooms"), dict):
            block["rooms"] = {}
        return block

    async def _async_migrate_legacy_storage(self) -> bool:
        """Import v1 ``abstract_thermostats.schedules`` into the unified v2 store."""
        legacy = Store[dict[str, Any]](
            self.hass, LEGACY_STORAGE_VERSION, LEGACY_STORAGE_KEY
        )
        raw = await legacy.async_load()
        if not isinstance(raw, dict) or not isinstance(raw.get("entries"), dict):
            return False
        migrated: dict[str, Any] = {"entries": {}}
        for entry_id, block in raw["entries"].items():
            if not isinstance(block, dict):
                continue
            rooms = block.get("rooms")
            room_targets = block.get("room_targets")
            migrated["entries"][str(entry_id)] = {
                "room_targets": deepcopy(room_targets)
                if isinstance(room_targets, dict)
                else {},
                "rooms": deepcopy(rooms) if isinstance(rooms, dict) else {},
            }
        if not migrated["entries"]:
            return False
        self._data = migrated
        await self.async_save()
        _LOGGER.info(
            "Migrated thermostat storage from %s to %s",
            LEGACY_STORAGE_KEY,
            STORAGE_KEY,
        )
        return True

    async def async_load(self) -> None:
        """Load schedules and room targets from disk; migrate legacy v1 when empty."""
        raw = await self._store.async_load()
        if isinstance(raw, dict) and isinstance(raw.get("entries"), dict):
            self._data = {"entries": deepcopy(raw["entries"])}
        else:
            if raw is not None:
                _LOGGER.warning(
                    "Thermostat storage was not a recognised object; starting empty"
                )
            self._data = {"entries": {}}
        if not self._data["entries"]:
            await self._async_migrate_legacy_storage()
        self._holds.clear()
        self._room_issues.clear()
        for entry_id, block in list(self._data["entries"].items()):
            if not isinstance(block, dict):
                _LOGGER.warning(
                    "Ignoring non-object thermostat block for entry %s", entry_id
                )
                continue
            self._entry_block(str(entry_id))
            rooms = block.get("rooms")
            if not isinstance(rooms, dict):
                continue
            for area_id, payload in rooms.items():
                self._ingest_room_payload(entry_id, str(area_id), payload, persist=False)

    async def async_save(self) -> None:
        """Persist schedules to disk."""
        await self._store.async_save(self._data)

    def _ingest_room_payload(
        self,
        entry_id: str,
        area_id: str,
        payload: Any,
        *,
        persist: bool,
    ) -> list[RoomSchedule]:
        """Parse one room blob, record issues, restore hold."""
        if not isinstance(payload, dict):
            self._room_issues[(entry_id, area_id)] = [
                "room: schedule document must be an object"
            ]
            return []
        schedules, issues = validate_room_schedules(
            payload.get("schedules"), strict=False
        )
        if issues:
            texts = summarise_issues(issues)
            self._room_issues[(entry_id, area_id)] = texts
            _LOGGER.warning(
                "Schedule issues for %s / %s: %s",
                entry_id,
                area_id,
                "; ".join(texts),
            )
        else:
            self._room_issues.pop((entry_id, area_id), None)
        hold = _parse_hold(payload.get("hold_until"))
        if hold is not None:
            self._holds[(entry_id, area_id)] = hold
        elif (entry_id, area_id) in self._holds and persist:
            pass
        else:
            self._holds.pop((entry_id, area_id), None)
        if persist:
            rooms = self._entry_block(entry_id)["rooms"]
            rooms[area_id] = room_document(
                schedules, hold_until=self._holds.get((entry_id, area_id))
            )
        return schedules

    def room_targets(self, entry_id: str) -> dict[str, float]:
        """Return persisted setpoint map for a config entry."""
        block = self._entry_block(entry_id, create=False)
        raw = block.get("room_targets")
        if not isinstance(raw, dict):
            return {}
        result: dict[str, float] = {}
        for key, value in raw.items():
            area = str(key).strip()
            if not area:
                continue
            try:
                result[area] = float(value)
            except (TypeError, ValueError):
                continue
        return result

    async def async_set_room_targets(
        self, entry_id: str, targets: dict[str, float]
    ) -> None:
        """Replace the room setpoint map for a config entry."""
        block = self._entry_block(entry_id)
        block["room_targets"] = {str(k): float(v) for k, v in targets.items()}
        await self.async_save()

    async def async_remove_entry(self, entry_id: str) -> None:
        """Drop all stored schedules and room targets for one config entry."""
        entries = self._data.get("entries")
        if not isinstance(entries, dict):
            return
        if entry_id not in entries:
            return
        entries.pop(entry_id, None)
        keys = [key for key in self._holds if key[0] == entry_id]
        for key in keys:
            self._holds.pop(key, None)
        keys = [key for key in self._room_issues if key[0] == entry_id]
        for key in keys:
            self._room_issues.pop(key, None)
        await self.async_save()

    def entry_rooms(self, entry_id: str) -> dict[str, list[RoomSchedule]]:
        """Return parsed schedules for every room on a config entry."""
        block = self._entry_block(entry_id, create=False)
        rooms_raw = block.get("rooms")
        if not isinstance(rooms_raw, dict):
            return {}
        result: dict[str, list[RoomSchedule]] = {}
        for area_id, payload in rooms_raw.items():
            if not isinstance(payload, dict):
                continue
            schedules, _issues = validate_room_schedules(
                payload.get("schedules"), strict=False
            )
            result[str(area_id)] = schedules
        return result

    def room_schedules(self, entry_id: str, area_id: str) -> list[RoomSchedule]:
        """Return schedules for one room."""
        return self.entry_rooms(entry_id).get(area_id, [])

    def room_issues(self, entry_id: str, area_id: str) -> list[str]:
        """Human-readable validation issues for a room, if any."""
        return list(self._room_issues.get((entry_id, area_id), []))

    def room_status(self, entry_id: str, area_id: str) -> str:
        """ok / empty / degraded for climate attributes."""
        schedules = self.room_schedules(entry_id, area_id)
        if self.room_issues(entry_id, area_id):
            return SCHEDULE_STATUS_DEGRADED
        if not schedules:
            return SCHEDULE_STATUS_EMPTY
        return SCHEDULE_STATUS_OK

    def room_payload(self, entry_id: str, area_id: str) -> dict[str, Any]:
        """Attribute payload for one room."""
        return room_document(
            self.room_schedules(entry_id, area_id),
            hold_until=self.hold_until(entry_id, area_id),
        )

    def active_schedule_name(self, entry_id: str, area_id: str) -> str:
        """Friendly name of the active schedule, or empty."""
        schedule = active_schedule(self.room_schedules(entry_id, area_id))
        return schedule.name if schedule else ""

    def _write_room(
        self,
        entry_id: str,
        area_id: str,
        schedules: list[RoomSchedule],
        *,
        clear_hold: bool,
        previous_active_id: str | None,
    ) -> None:
        new_active = active_schedule(schedules)
        new_active_id = new_active.id if new_active else None
        if clear_hold or previous_active_id != new_active_id:
            self.clear_hold(entry_id, area_id)
        rooms = self._entry_block(entry_id)["rooms"]
        rooms[area_id] = room_document(
            schedules, hold_until=self._holds.get((entry_id, area_id))
        )
        self._room_issues.pop((entry_id, area_id), None)

    async def async_set_room_schedules(
        self,
        entry_id: str,
        area_id: str,
        schedules_raw: list[Any],
        *,
        strict: bool = True,
        clear_hold: bool = False,
    ) -> tuple[list[RoomSchedule], list[ValidationIssue]]:
        """Replace all schedules for a room.

        When ``strict`` is True, reject the write if any entry is invalid.
        """
        previous_active = active_schedule(self.room_schedules(entry_id, area_id))
        previous_active_id = previous_active.id if previous_active else None
        schedules, issues = validate_room_schedules(schedules_raw, strict=strict)
        fatal = [i for i in issues if "deactivated" not in i.message]
        if strict and fatal:
            return [], fatal
        self._write_room(
            entry_id,
            area_id,
            schedules,
            clear_hold=clear_hold,
            previous_active_id=previous_active_id,
        )
        await self.async_save()
        return schedules, issues

    async def async_upsert_schedule(
        self,
        entry_id: str,
        area_id: str,
        schedule_raw: dict[str, Any],
    ) -> tuple[RoomSchedule | None, list[ValidationIssue]]:
        """Create or replace one schedule by id (strict)."""
        existing = self.room_schedules(entry_id, area_id)
        force_id = str(schedule_raw.get("id") or "").strip() or None
        incoming, issues = validate_room_schedule(
            schedule_raw, force_id=force_id, strict_entries=True
        )
        if incoming is None:
            return None, issues
        previous_active = active_schedule(existing)
        previous_active_id = previous_active.id if previous_active else None
        updated: list[RoomSchedule] = []
        found = False
        for schedule in existing:
            if schedule.id == incoming.id:
                updated.append(incoming)
                found = True
            elif incoming.active and schedule.active:
                updated.append(
                    RoomSchedule(
                        id=schedule.id,
                        name=schedule.name,
                        active=False,
                        entries=schedule.entries,
                    )
                )
            else:
                updated.append(schedule)
        if not found:
            if incoming.active:
                updated = [
                    RoomSchedule(
                        id=s.id, name=s.name, active=False, entries=s.entries
                    )
                    for s in updated
                ]
            updated.append(incoming)
        self._write_room(
            entry_id,
            area_id,
            updated,
            clear_hold=False,
            previous_active_id=previous_active_id,
        )
        await self.async_save()
        return incoming, []

    async def async_remove_schedule(
        self, entry_id: str, area_id: str, schedule_id: str
    ) -> bool:
        """Delete one schedule. Returns False when missing."""
        existing = self.room_schedules(entry_id, area_id)
        previous_active = active_schedule(existing)
        previous_active_id = previous_active.id if previous_active else None
        remaining = [s for s in existing if s.id != schedule_id]
        if len(remaining) == len(existing):
            return False
        self._write_room(
            entry_id,
            area_id,
            remaining,
            clear_hold=False,
            previous_active_id=previous_active_id,
        )
        await self.async_save()
        return True

    async def async_set_active_schedule(
        self,
        entry_id: str,
        area_id: str,
        schedule_id: str | None,
    ) -> tuple[list[RoomSchedule] | None, list[ValidationIssue]]:
        """Activate one schedule by id, or none when ``schedule_id`` is empty."""
        existing = self.room_schedules(entry_id, area_id)
        if schedule_id:
            if not any(s.id == schedule_id for s in existing):
                return None, [
                    ValidationIssue(
                        "schedule_id",
                        f"no schedule with id {schedule_id} in this room",
                    )
                ]
            if not any(
                s.id == schedule_id and s.entries for s in existing
            ):
                return None, [
                    ValidationIssue(
                        "schedule_id",
                        "active schedule must contain at least one entry",
                    )
                ]
        previous_active = active_schedule(existing)
        previous_active_id = previous_active.id if previous_active else None
        updated = [
            RoomSchedule(
                id=s.id,
                name=s.name,
                active=bool(schedule_id) and s.id == schedule_id,
                entries=s.entries,
            )
            for s in existing
        ]
        self._write_room(
            entry_id,
            area_id,
            updated,
            clear_hold=True,
            previous_active_id=previous_active_id,
        )
        await self.async_save()
        return updated, []

    def hold_until(self, entry_id: str, area_id: str) -> datetime | None:
        """Return the manual hold expiry, if any."""
        return self._holds.get((entry_id, area_id))

    def set_hold_until_next(
        self, entry_id: str, area_id: str, when: datetime | None = None
    ) -> datetime | None:
        """Hold schedule apply until the next entry after ``when``."""
        schedule = active_schedule(self.room_schedules(entry_id, area_id))
        if schedule is None:
            self.clear_hold(entry_id, area_id)
            return None
        now = when or dt_util.now()
        boundary = next_entry_boundary(schedule.entries, now)
        if boundary is None:
            self.clear_hold(entry_id, area_id)
            return None
        self._holds[(entry_id, area_id)] = boundary
        rooms = self._entry_block(entry_id)["rooms"]
        rooms[area_id] = room_document(
            self.room_schedules(entry_id, area_id), hold_until=boundary
        )
        self.hass.async_create_task(self.async_save())
        return boundary

    def clear_hold(self, entry_id: str, area_id: str) -> None:
        """Clear a manual hold for the room."""
        self._holds.pop((entry_id, area_id), None)
        block = self._data.get("entries", {}).get(entry_id)
        if not isinstance(block, dict):
            return
        rooms = block.get("rooms")
        if not isinstance(rooms, dict) or area_id not in rooms:
            return
        payload = rooms.get(area_id)
        if isinstance(payload, dict) and "hold_until" in payload:
            rooms[area_id] = room_document(
                parse_room_schedules(payload.get("schedules"))
            )

    def is_on_hold(
        self, entry_id: str, area_id: str, when: datetime | None = None
    ) -> bool:
        """Return True while a manual hold is still in force."""
        expiry = self.hold_until(entry_id, area_id)
        if expiry is None:
            return False
        now = when or dt_util.now()
        if now >= expiry:
            self.clear_hold(entry_id, area_id)
            self.hass.async_create_task(self.async_save())
            return False
        return True

    def resolve_for_room(
        self,
        entry_id: str,
        area_id: str,
        when: datetime | None = None,
    ) -> tuple[RoomSchedule | None, ScheduleEntry | None]:
        """Return active schedule and current entry, honouring holds."""
        schedule = active_schedule(self.room_schedules(entry_id, area_id))
        if schedule is None:
            return None, None
        now = when or dt_util.now()
        if self.is_on_hold(entry_id, area_id, now):
            return schedule, None
        return schedule, resolve_entry_at(schedule.entries, now)


@callback
def async_get_schedule_store(hass: HomeAssistant) -> ScheduleStore | None:
    """Return the loaded schedule store, if setup has completed."""
    domain = hass.data.get(DOMAIN)
    if not isinstance(domain, dict):
        return None
    store = domain.get("schedule_store")
    return store if isinstance(store, ScheduleStore) else None


async def async_setup_schedule_store(hass: HomeAssistant) -> ScheduleStore:
    """Create and load the shared schedule store once."""
    domain = hass.data.setdefault(DOMAIN, {})
    existing = domain.get("schedule_store")
    if isinstance(existing, ScheduleStore):
        return existing
    store = ScheduleStore(hass)
    await store.async_load()
    domain["schedule_store"] = store
    return store
