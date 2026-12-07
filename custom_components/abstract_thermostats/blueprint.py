"""Read room and policy config from a thermostat_rooms automation blueprint."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar

from .const import (
    AUTOMATION_DOMAIN,
    BLUEPRINT_PATH_SUFFIX,
    DEFAULT_AC_ASSIST_GAP,
    DEFAULT_AC_POLICY,
    DEFAULT_CENTRAL_CLIMATE,
    DEFAULT_COOL_MAX_OFFSET,
    DEFAULT_HEAT_MAX_OFFSET,
    DEFAULT_RAISE_CENTRAL_MAX,
    DEFAULT_RUNAWAY_TOLERANCE,
)

_LOGGER = logging.getLogger(__name__)

# Literal matches homeassistant.components.blueprint.CONF_USE_BLUEPRINT. Keep the
# string here so config_flow import does not pull the blueprint component.
CONF_USE_BLUEPRINT = "use_blueprint"


@dataclass(slots=True, frozen=True)
class RoomConfig:
    """One room slot from the blueprint."""

    area_id: str
    icon: str
    temp_sensor: str | None
    heat_max_offset: float
    cool_max_offset: float
    # Empty tuples mean auto-discover from the area (blueprint default).
    trvs: tuple[str, ...] = ()
    acs: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """Fallback name when the area registry has no entry yet."""
        return self.area_id.replace("_", " ").title()


@dataclass(slots=True, frozen=True)
class ThermostatBlueprintConfig:
    """Policy and rooms taken from one thermostat_rooms automation."""

    automation_entity_id: str
    blueprint_path: str
    rooms: tuple[RoomConfig, ...]
    central_climate: str
    exclude_label: str
    limit_trvs_to_central: bool
    raise_central: bool
    raise_central_max: float
    ac_policy: str
    ac_assist: bool
    ac_assist_gap: float
    runaway_guard: bool
    runaway_guard_tolerance: float
    thermostat_device_id: str | None


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def as_str(value: Any, default: str = "") -> str:
    """Normalise a blueprint scalar to a stripped string."""
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def as_entity_ids(value: Any) -> tuple[str, ...]:
    """Normalise a blueprint entity or entity-list input to entity ids."""
    if value is None or value == "":
        return ()
    if isinstance(value, str):
        text = value.strip()
        return (text,) if text else ()
    if isinstance(value, (list, tuple, set)):
        return tuple(
            text
            for item in value
            if (text := as_str(item))
        )
    return ()


def is_thermostat_rooms_blueprint(path: str | None) -> bool:
    """Return True when the blueprint path is a thermostat_rooms controller."""
    if not path:
        return False
    return path.replace("\\", "/").endswith(BLUEPRINT_PATH_SUFFIX)


def _automation_component(hass: HomeAssistant) -> Any | None:
    return hass.data.get(AUTOMATION_DOMAIN)


@callback
def async_list_thermostat_automations(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Return (entity_id, friendly name) for thermostat_rooms automations."""
    component = _automation_component(hass)
    if component is None:
        return []

    results: list[tuple[str, str]] = []
    for entity in component.entities:
        if not is_thermostat_rooms_blueprint(entity.referenced_blueprint):
            continue
        state = hass.states.get(entity.entity_id)
        name = state.name if state else entity.entity_id
        results.append((entity.entity_id, name))
    return sorted(results, key=lambda item: item[1].lower())


@callback
def async_get_automation_raw_config(
    hass: HomeAssistant, entity_id: str
) -> dict[str, Any] | None:
    """Return the blueprint instance config (path + inputs) for an automation.

    Home Assistant expands blueprints at load time. ``AutomationEntity.raw_config``
    is the substituted automation and no longer contains ``use_blueprint``.

    On Home Assistant 2026.12+ the instance that still has path and inputs is the
    public ``raw_blueprint_inputs`` attribute. Older cores used ``_blueprint_inputs``.
    """
    component = _automation_component(hass)
    if component is None:
        return None
    entity = component.get_entity(entity_id)
    if entity is None:
        return None

    for attr in ("raw_blueprint_inputs", "_blueprint_inputs"):
        blueprint_inputs = getattr(entity, attr, None)
        if isinstance(blueprint_inputs, dict) and (
            CONF_USE_BLUEPRINT in blueprint_inputs or "use_blueprint" in blueprint_inputs
        ):
            return blueprint_inputs

    # Last resort: some cores kept use_blueprint on raw_config before expansion.
    raw = getattr(entity, "raw_config", None)
    if isinstance(raw, dict) and (
        CONF_USE_BLUEPRINT in raw or "use_blueprint" in raw
    ):
        return raw
    return None


def _parse_rooms_from_inputs(inputs: dict[str, Any]) -> list[RoomConfig]:
    """Parse room slots from either the v1 rooms list or room_1..room_6 inputs."""
    rooms: list[RoomConfig] = []

    for index in range(1, 7):
        area = as_str(inputs.get(f"room_{index}_area"))
        if not area:
            continue
        sensor = as_str(inputs.get(f"room_{index}_temp_sensor")) or None
        rooms.append(
            RoomConfig(
                area_id=area,
                icon=as_str(inputs.get(f"room_{index}_icon")),
                temp_sensor=sensor,
                heat_max_offset=_as_float(
                    inputs.get(f"room_{index}_heat_max_offset"),
                    DEFAULT_HEAT_MAX_OFFSET,
                ),
                cool_max_offset=_as_float(
                    inputs.get(f"room_{index}_cool_max_offset"),
                    DEFAULT_COOL_MAX_OFFSET,
                ),
                trvs=as_entity_ids(inputs.get(f"room_{index}_trvs")),
                acs=as_entity_ids(inputs.get(f"room_{index}_acs")),
            )
        )

    if rooms:
        return rooms

    legacy = inputs.get("rooms") or []
    if isinstance(legacy, str):
        legacy = [legacy]
    if not isinstance(legacy, list):
        return []

    for area in legacy:
        area_id = as_str(area)
        if not area_id:
            continue
        rooms.append(
            RoomConfig(
                area_id=area_id,
                icon="",
                temp_sensor=None,
                heat_max_offset=DEFAULT_HEAT_MAX_OFFSET,
                cool_max_offset=DEFAULT_COOL_MAX_OFFSET,
            )
        )
    return rooms


@callback
def async_read_blueprint_config(
    hass: HomeAssistant, automation_entity_id: str
) -> ThermostatBlueprintConfig | None:
    """Load rooms and policy from the selected thermostat_rooms automation."""
    raw = async_get_automation_raw_config(hass, automation_entity_id)
    if raw is None:
        _LOGGER.warning(
            "Automation %s is not loaded; cannot read thermostat rooms config",
            automation_entity_id,
        )
        return None

    use_blueprint = raw.get(CONF_USE_BLUEPRINT) or raw.get("use_blueprint")
    if not isinstance(use_blueprint, dict):
        _LOGGER.warning(
            "Automation %s has no use_blueprint block", automation_entity_id
        )
        return None

    path = as_str(use_blueprint.get("path"))
    if not is_thermostat_rooms_blueprint(path):
        _LOGGER.warning(
            "Automation %s does not use a thermostat_rooms blueprint (%s)",
            automation_entity_id,
            path,
        )
        return None

    inputs = use_blueprint.get("input")
    if not isinstance(inputs, dict):
        inputs = {}

    rooms = _parse_rooms_from_inputs(inputs)
    if not rooms:
        _LOGGER.warning(
            "Automation %s has no rooms configured in the blueprint inputs",
            automation_entity_id,
        )

    return ThermostatBlueprintConfig(
        automation_entity_id=automation_entity_id,
        blueprint_path=path,
        rooms=tuple(rooms),
        central_climate=as_str(
            inputs.get("central_climate"), DEFAULT_CENTRAL_CLIMATE
        )
        or DEFAULT_CENTRAL_CLIMATE,
        exclude_label=as_str(inputs.get("exclude_label")),
        limit_trvs_to_central=_as_bool(inputs.get("limit_trvs_to_central"), True),
        raise_central=_as_bool(inputs.get("raise_central"), False),
        raise_central_max=_as_float(
            inputs.get("raise_central_max"), DEFAULT_RAISE_CENTRAL_MAX
        ),
        ac_policy=as_str(inputs.get("ac_policy"), DEFAULT_AC_POLICY)
        or DEFAULT_AC_POLICY,
        ac_assist=_as_bool(inputs.get("ac_assist"), False),
        ac_assist_gap=_as_float(inputs.get("ac_assist_gap"), DEFAULT_AC_ASSIST_GAP),
        runaway_guard=_as_bool(inputs.get("runaway_guard"), False),
        runaway_guard_tolerance=_as_float(
            inputs.get("runaway_guard_tolerance"), DEFAULT_RUNAWAY_TOLERANCE
        ),
        thermostat_device_id=as_str(inputs.get("thermostat_device")) or None,
    )


@callback
def async_room_display_name(hass: HomeAssistant, room: RoomConfig) -> str:
    """Resolve the area name for a room slot."""
    area = ar.async_get(hass).async_get_area(room.area_id)
    if area and area.name:
        return area.name
    return room.name
