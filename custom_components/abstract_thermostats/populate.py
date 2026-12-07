"""Fill empty radiator/AC blueprint selectors from area membership and persist them."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import voluptuous as vol

from homeassistant.config import AUTOMATION_CONFIG_PATH
from homeassistant.const import CONF_ID, SERVICE_RELOAD
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.util.file import write_utf8_file_atomic
from homeassistant.util.yaml import dump, load_yaml

from .blueprint import (
    CONF_USE_BLUEPRINT,
    RoomConfig,
    ThermostatBlueprintConfig,
    as_entity_ids,
    as_str,
    async_get_automation_raw_config,
    async_read_blueprint_config,
)
from .const import (
    AUTOMATION_DOMAIN,
    CONF_AUTOMATION_ENTITY_ID,
    DOMAIN,
    SERVICE_POPULATE_ROOM_SELECTORS,
)
from .members import discover_room_members

_LOGGER = logging.getLogger(__name__)

_RELOAD_DELAY_SECONDS = 5.0
_DATA_LOCK = "populate_lock"
_DATA_PENDING_RELOAD = "populate_reload_tasks"


def _is_empty_entity_list(value: Any) -> bool:
    """Return True when a blueprint entity selector should be auto-filled."""
    if value is None or value == "":
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set)):
        return not any(str(item).strip() for item in value if item is not None)
    return False


def _automation_config_id(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return the automations.yaml id for a UI automation entity."""
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(entity_id)
    if entry is None or not entry.unique_id:
        return None
    return str(entry.unique_id)


async def _async_read_automations_file(hass: HomeAssistant) -> list[dict[str, Any]]:
    path = hass.config.path(AUTOMATION_CONFIG_PATH)
    if not os.path.isfile(path):
        return []
    raw = await hass.async_add_executor_job(load_yaml, path)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


async def _async_write_automations_file(
    hass: HomeAssistant, data: list[dict[str, Any]]
) -> None:
    path = hass.config.path(AUTOMATION_CONFIG_PATH)
    contents = dump(data)

    def _write() -> None:
        write_utf8_file_atomic(path, contents)

    await hass.async_add_executor_job(_write)


def _patch_runtime_inputs(
    hass: HomeAssistant, entity_id: str, updates: dict[str, Any]
) -> None:
    """Update the loaded automation's blueprint inputs before reload."""
    raw = async_get_automation_raw_config(hass, entity_id)
    if raw is None:
        return
    use_blueprint = raw.get(CONF_USE_BLUEPRINT) or raw.get("use_blueprint")
    if not isinstance(use_blueprint, dict):
        return
    inputs = use_blueprint.setdefault("input", {})
    if not isinstance(inputs, dict):
        return
    inputs.update(updates)


def _schedule_automation_reload(hass: HomeAssistant, config_id: str) -> None:
    """Reload the automation after the current run can finish."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    pending: dict[str, asyncio.Task[None]] = domain_data.setdefault(
        _DATA_PENDING_RELOAD, {}
    )
    existing = pending.get(config_id)
    if existing is not None and not existing.done():
        return

    async def _reload_later() -> None:
        try:
            await asyncio.sleep(_RELOAD_DELAY_SECONDS)
            await hass.services.async_call(
                AUTOMATION_DOMAIN,
                SERVICE_RELOAD,
                {CONF_ID: config_id},
                blocking=True,
            )
        except Exception:  # noqa: BLE001 — populate must not raise into callers
            _LOGGER.exception(
                "Failed to reload automation %s after populating room selectors",
                config_id,
            )
        finally:
            pending.pop(config_id, None)

    pending[config_id] = hass.async_create_task(
        _reload_later(), f"{DOMAIN}_reload_{config_id}"
    )


def _discover_for_populate(
    hass: HomeAssistant,
    config: ThermostatBlueprintConfig,
    room: RoomConfig,
    *,
    fill_trvs: bool,
    fill_acs: bool,
) -> tuple[list[str], list[str]]:
    """Discover members while only leaving empty selector sides open for auto-fill."""
    probe = RoomConfig(
        area_id=room.area_id,
        icon=room.icon,
        temp_sensor=room.temp_sensor,
        heat_max_offset=room.heat_max_offset,
        cool_max_offset=room.cool_max_offset,
        trvs=() if fill_trvs else room.trvs,
        acs=() if fill_acs else room.acs,
    )
    members = discover_room_members(hass, probe, config)
    return list(members.trvs), list(members.acs)


async def async_populate_room_selectors(
    hass: HomeAssistant, automation_entity_id: str
) -> dict[str, Any]:
    """Fill empty room TRV/AC inputs from the area and save them on the automation.

    Non-empty selector lists are left alone (manual overrides). Empty lists are
    replaced with the auto-discovered climate entities for that area and written
    to automations.yaml so the blueprint UI shows them.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    lock: asyncio.Lock = domain_data.setdefault(_DATA_LOCK, asyncio.Lock())

    async with lock:
        config = async_read_blueprint_config(hass, automation_entity_id)
        if config is None:
            _LOGGER.warning(
                "Cannot populate room selectors; automation %s is not loaded",
                automation_entity_id,
            )
            return {"updated": False, "reason": "automation_not_loaded"}

        config_id = _automation_config_id(hass, automation_entity_id)
        if not config_id:
            _LOGGER.warning(
                "Cannot populate room selectors; %s has no unique id "
                "(only UI automations in automations.yaml are updated)",
                automation_entity_id,
            )
            return {"updated": False, "reason": "missing_unique_id"}

        file_items = await _async_read_automations_file(hass)
        stored = next(
            (item for item in file_items if str(item.get(CONF_ID)) == config_id),
            None,
        )
        if stored is None:
            _LOGGER.warning(
                "Cannot populate room selectors; %s (%s) was not found in %s",
                automation_entity_id,
                config_id,
                AUTOMATION_CONFIG_PATH,
            )
            return {"updated": False, "reason": "not_in_automations_yaml"}

        use_blueprint = stored.get(CONF_USE_BLUEPRINT) or stored.get("use_blueprint")
        if not isinstance(use_blueprint, dict):
            return {"updated": False, "reason": "not_blueprint"}
        inputs = use_blueprint.setdefault("input", {})
        if not isinstance(inputs, dict):
            return {"updated": False, "reason": "missing_inputs"}

        updates: dict[str, Any] = {}
        filled_rooms: list[dict[str, Any]] = []

        for index in range(1, 7):
            area = as_str(inputs.get(f"room_{index}_area"))
            if not area:
                continue
            room = next((item for item in config.rooms if item.area_id == area), None)
            if room is None:
                room = RoomConfig(
                    area_id=area,
                    icon=as_str(inputs.get(f"room_{index}_icon")),
                    temp_sensor=as_str(inputs.get(f"room_{index}_temp_sensor"))
                    or None,
                    heat_max_offset=0.0,
                    cool_max_offset=0.0,
                    trvs=as_entity_ids(inputs.get(f"room_{index}_trvs")),
                    acs=as_entity_ids(inputs.get(f"room_{index}_acs")),
                )

            fill_trvs = _is_empty_entity_list(inputs.get(f"room_{index}_trvs"))
            fill_acs = _is_empty_entity_list(inputs.get(f"room_{index}_acs"))
            if not fill_trvs and not fill_acs:
                continue

            trvs, acs = _discover_for_populate(
                hass, config, room, fill_trvs=fill_trvs, fill_acs=fill_acs
            )
            room_update: dict[str, Any] = {"area_id": area, "index": index}
            if fill_trvs and trvs:
                key = f"room_{index}_trvs"
                updates[key] = trvs
                inputs[key] = trvs
                room_update["trvs"] = trvs
            if fill_acs and acs:
                key = f"room_{index}_acs"
                updates[key] = acs
                inputs[key] = acs
                room_update["acs"] = acs
            if "trvs" in room_update or "acs" in room_update:
                filled_rooms.append(room_update)

        if not updates:
            return {
                "updated": False,
                "reason": "nothing_to_fill",
                "automation_entity_id": automation_entity_id,
            }

        await _async_write_automations_file(hass, file_items)
        _patch_runtime_inputs(hass, automation_entity_id, updates)

        refreshed = async_read_blueprint_config(hass, automation_entity_id)
        if refreshed is not None:
            for key, entry_data in domain_data.items():
                if key in (_DATA_LOCK, _DATA_PENDING_RELOAD):
                    continue
                if (
                    isinstance(entry_data, dict)
                    and entry_data.get("config") is not None
                    and entry_data["config"].automation_entity_id
                    == automation_entity_id
                ):
                    entry_data["config"] = refreshed

        _schedule_automation_reload(hass, config_id)
        _LOGGER.info(
            "Populated empty room selectors on %s (%s): %s",
            automation_entity_id,
            config_id,
            updates,
        )
        return {
            "updated": True,
            "automation_entity_id": automation_entity_id,
            "config_id": config_id,
            "rooms": filled_rooms,
            "updates": updates,
        }


async def async_register_services(hass: HomeAssistant) -> None:
    """Register the populate_room_selectors service once."""
    if hass.services.has_service(DOMAIN, SERVICE_POPULATE_ROOM_SELECTORS):
        return

    async def _handle(call: ServiceCall) -> None:
        entity_id = call.data.get(CONF_AUTOMATION_ENTITY_ID)
        if not entity_id:
            # Fall back to the first configured Abstract Thermostats entry.
            for entry_data in hass.data.get(DOMAIN, {}).values():
                if not isinstance(entry_data, dict):
                    continue
                config = entry_data.get("config")
                if config is not None:
                    entity_id = config.automation_entity_id
                    break
        if not entity_id:
            _LOGGER.warning(
                "populate_room_selectors requires %s", CONF_AUTOMATION_ENTITY_ID
            )
            return
        await async_populate_room_selectors(hass, entity_id)

    hass.services.async_register(
        DOMAIN,
        SERVICE_POPULATE_ROOM_SELECTORS,
        _handle,
        schema=vol.Schema(
            {
                vol.Optional(CONF_AUTOMATION_ENTITY_ID): cv.entity_id,
            }
        ),
    )
