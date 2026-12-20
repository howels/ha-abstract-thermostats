"""Config flow for Abstract Thermostats."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, selector

from .blueprint import async_read_blueprint_config
from .config_model import (
    as_entity_ids,
    as_str,
    config_to_entry_data,
    default_policy_fields,
    rooms_from_entry,
    room_to_dict,
    split_dial_selection,
)
from .const import (
    AC_POLICY_ADJUST_RUNNING,
    AC_POLICY_IGNORE,
    AUTOMATION_DOMAIN,
    CONF_AC_ASSIST,
    CONF_AC_ASSIST_GAP,
    CONF_AC_POLICY,
    CONF_AUTOMATION_ENTITY_ID,
    CONF_CENTRAL_CLIMATE,
    CONF_ELECTRICITY_RATE,
    CONF_EXCLUDE_LABEL,
    CONF_EXTRA_DIAL_DEVICE_IDS,
    CONF_FEELS_LIKE,
    CONF_GAS_RATE,
    CONF_LIMIT_TRVS_TO_CENTRAL,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_RAISE_CENTRAL,
    CONF_RAISE_CENTRAL_MAX,
    CONF_ROOMS,
    CONF_RUNAWAY_GUARD,
    CONF_RUNAWAY_GUARD_TOLERANCE,
    CONF_THERMOSTAT_DEVICE_ID,
    CONF_WEATHER_ENTITY,
    DEFAULT_COOL_MAX_OFFSET,
    DEFAULT_HEAT_MAX_OFFSET,
    DOMAIN,
    ROOM_ICON_MDI,
)

_LOGGER = logging.getLogger(__name__)

CONF_SOURCE = "source"
SOURCE_IMPORT_AUTOMATION = "import_automation"
SOURCE_THERMOSTAT_DEVICE = "thermostat_device"
_DIAL_DEVICES = "dial_devices"

_MENU_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SOURCE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(
                        value=SOURCE_IMPORT_AUTOMATION,
                        label="Import from thermostat rooms automation",
                    ),
                    selector.SelectOptionDict(
                        value=SOURCE_THERMOSTAT_DEVICE,
                        label="ESPHome thermostat device",
                    ),
                ],
                mode=selector.SelectSelectorMode.LIST,
            )
        )
    }
)

_THERMOSTAT_DEVICE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_THERMOSTAT_DEVICE_ID): selector.DeviceSelector(
            selector.DeviceSelectorConfig(
                integration="esphome",
                manufacturer="howels",
                model="thermostat",
            )
        )
    }
)

_AUTOMATION_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AUTOMATION_ENTITY_ID): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=AUTOMATION_DOMAIN)
        )
    }
)

_ICON_OPTIONS = [
    selector.SelectOptionDict(value=key, label=key or "default")
    for key in sorted(ROOM_ICON_MDI, key=lambda k: (k == "", k))
]


def _optional_entity(domain: str | list[str]) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain=domain, multiple=False)
    )


def _optional_entities(domain: str) -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain=domain, multiple=True)
    )


def _policy_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Schema for shared policy fields (config entry data)."""
    return vol.Schema(
        {
            vol.Required(
                CONF_CENTRAL_CLIMATE,
                default=defaults.get(CONF_CENTRAL_CLIMATE),
            ): _optional_entity("climate"),
            vol.Optional(
                CONF_EXCLUDE_LABEL, default=defaults.get(CONF_EXCLUDE_LABEL, "")
            ): selector.TextSelector(),
            vol.Required(
                CONF_LIMIT_TRVS_TO_CENTRAL,
                default=defaults.get(CONF_LIMIT_TRVS_TO_CENTRAL, True),
            ): bool,
            vol.Required(
                CONF_RAISE_CENTRAL,
                default=defaults.get(CONF_RAISE_CENTRAL, False),
            ): bool,
            vol.Required(
                CONF_RAISE_CENTRAL_MAX,
                default=defaults.get(CONF_RAISE_CENTRAL_MAX, 22.0),
            ): vol.Coerce(float),
            vol.Required(
                CONF_AC_POLICY,
                default=defaults.get(CONF_AC_POLICY, AC_POLICY_ADJUST_RUNNING),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        AC_POLICY_ADJUST_RUNNING,
                        AC_POLICY_IGNORE,
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_AC_ASSIST, default=defaults.get(CONF_AC_ASSIST, False)
            ): bool,
            vol.Required(
                CONF_AC_ASSIST_GAP, default=defaults.get(CONF_AC_ASSIST_GAP, 0.5)
            ): vol.Coerce(float),
            vol.Required(
                CONF_RUNAWAY_GUARD, default=defaults.get(CONF_RUNAWAY_GUARD, False)
            ): bool,
            vol.Required(
                CONF_RUNAWAY_GUARD_TOLERANCE,
                default=defaults.get(CONF_RUNAWAY_GUARD_TOLERANCE, 0.5),
            ): vol.Coerce(float),
            vol.Optional(
                CONF_WEATHER_ENTITY, default=defaults.get(CONF_WEATHER_ENTITY, "")
            ): _optional_entity("weather"),
            vol.Optional(
                CONF_OUTDOOR_TEMPERATURE,
                default=defaults.get(CONF_OUTDOOR_TEMPERATURE, ""),
            ): _optional_entity("sensor"),
            vol.Optional(
                CONF_OUTDOOR_HUMIDITY,
                default=defaults.get(CONF_OUTDOOR_HUMIDITY, ""),
            ): _optional_entity("sensor"),
            vol.Optional(
                CONF_FEELS_LIKE, default=defaults.get(CONF_FEELS_LIKE, "")
            ): _optional_entity("sensor"),
            vol.Optional(
                CONF_ELECTRICITY_RATE,
                default=defaults.get(CONF_ELECTRICITY_RATE, ""),
            ): _optional_entity("sensor"),
            vol.Optional(
                CONF_GAS_RATE, default=defaults.get(CONF_GAS_RATE, "")
            ): _optional_entity("sensor"),
        }
    )


def _room_slot_schema(index: int, defaults: dict[str, Any] | None = None) -> dict:
    """Build voluptuous keys for one room slot."""
    defaults = defaults or {}
    prefix = f"room_{index}"
    return {
        vol.Optional(f"{prefix}_area", default=defaults.get("area_id", "")): (
            selector.AreaSelector(selector.AreaSelectorConfig())
        ),
        vol.Optional(f"{prefix}_icon", default=defaults.get("icon", "")): (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_ICON_OPTIONS,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        ),
        vol.Optional(
            f"{prefix}_temp_sensor", default=defaults.get("temp_sensor") or ""
        ): _optional_entity("sensor"),
        vol.Optional(
            f"{prefix}_heat_max_offset",
            default=defaults.get("heat_max_offset", DEFAULT_HEAT_MAX_OFFSET),
        ): vol.Coerce(float),
        vol.Optional(
            f"{prefix}_cool_max_offset",
            default=defaults.get("cool_max_offset", DEFAULT_COOL_MAX_OFFSET),
        ): vol.Coerce(float),
        vol.Optional(f"{prefix}_trvs", default=list(defaults.get("trvs", []))): (
            _optional_entities("climate")
        ),
        vol.Optional(f"{prefix}_acs", default=list(defaults.get("acs", []))): (
            _optional_entities("climate")
        ),
    }


def _rooms_schema(existing: tuple[Any, ...] = ()) -> vol.Schema:
    """Up to six room slots for options or manual setup."""
    by_index: dict[int, dict[str, Any]] = {}
    room_dicts: list[dict[str, Any]] = []
    for room in existing:
        if hasattr(room, "area_id"):
            room_dicts.append(room_to_dict(room))
        elif isinstance(room, dict):
            room_dicts.append(room)
    for index, data in enumerate(room_dicts[:6], start=1):
        by_index[index] = data

    fields: dict[Any, Any] = {}
    for index in range(1, 7):
        fields.update(_room_slot_schema(index, by_index.get(index)))
    return vol.Schema(fields)


def _parse_room_slots(user_input: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect non-empty room slots from a form submission."""
    rooms: list[dict[str, Any]] = []
    for index in range(1, 7):
        area = user_input.get(f"room_{index}_area")
        if not area:
            continue
        temp_sensor = user_input.get(f"room_{index}_temp_sensor") or None
        if temp_sensor == "":
            temp_sensor = None
        trvs = user_input.get(f"room_{index}_trvs") or []
        acs = user_input.get(f"room_{index}_acs") or []
        if not isinstance(trvs, list):
            trvs = [trvs] if trvs else []
        if not isinstance(acs, list):
            acs = [acs] if acs else []
        rooms.append(
            {
                "area_id": area,
                "icon": user_input.get(f"room_{index}_icon") or "",
                "temp_sensor": temp_sensor,
                "heat_max_offset": user_input.get(
                    f"room_{index}_heat_max_offset", DEFAULT_HEAT_MAX_OFFSET
                ),
                "cool_max_offset": user_input.get(
                    f"room_{index}_cool_max_offset", DEFAULT_COOL_MAX_OFFSET
                ),
                "trvs": trvs,
                "acs": acs,
            }
        )
    return rooms


def _normalise_optional_entity(value: Any) -> str:
    if value in (None, ""):
        return ""
    return str(value)


class AbstractThermostatsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Bind a thermostat via automation import or ESPHome device + entry data."""

    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> AbstractThermostatsOptionsFlow:
        """Return the options flow handler."""
        return AbstractThermostatsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose import path or ESPHome device."""
        if user_input is not None:
            if user_input[CONF_SOURCE] == SOURCE_IMPORT_AUTOMATION:
                return await self.async_step_import_automation()
            return await self.async_step_thermostat_device()
        return self.async_show_form(
            step_id="user",
            data_schema=_MENU_SCHEMA,
        )

    async def async_step_import_automation(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Import rooms and policy from a thermostat_rooms automation."""
        errors: dict[str, str] = {}

        if user_input is not None:
            entity_id = user_input[CONF_AUTOMATION_ENTITY_ID]
            try:
                config = async_read_blueprint_config(self.hass, entity_id)
            except Exception:  # noqa: BLE001 — form error, not flow crash
                _LOGGER.exception(
                    "Failed reading thermostat rooms config from %s", entity_id
                )
                errors["base"] = "invalid_automation"
            else:
                if config is None:
                    errors["base"] = "invalid_automation"
                elif not config.rooms:
                    errors["base"] = "no_rooms"
                else:
                    unique_id = config.thermostat_device_id or entity_id
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                    data = config_to_entry_data(config)
                    data[CONF_AUTOMATION_ENTITY_ID] = entity_id
                    state = self.hass.states.get(entity_id)
                    return self.async_create_entry(
                        title=state.name if state else entity_id,
                        data=data,
                    )

        return self.async_show_form(
            step_id="import_automation",
            data_schema=_AUTOMATION_SCHEMA,
            errors=errors,
        )

    async def async_step_thermostat_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create an entry bound to one ESPHome thermostat device."""
        errors: dict[str, str] = {}

        if user_input is not None:
            device_id = user_input[CONF_THERMOSTAT_DEVICE_ID]
            await self.async_set_unique_id(device_id)
            self._abort_if_unique_id_configured()

            dev_reg = dr.async_get(self.hass)
            device = dev_reg.async_get(device_id)
            title = device.name if device and device.name else device_id
            data = {
                CONF_THERMOSTAT_DEVICE_ID: device_id,
                CONF_ROOMS: [],
                **default_policy_fields(),
            }
            return self.async_create_entry(title=title, data=data)

        return self.async_show_form(
            step_id="thermostat_device",
            data_schema=_THERMOSTAT_DEVICE_SCHEMA,
            errors=errors,
        )

    async def async_step_import(
        self, import_data: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle YAML import (unused)."""
        return self.async_abort(reason="not_supported")


class AbstractThermostatsOptionsFlow(OptionsFlowWithReload):
    """Edit stored rooms and policy; reload platforms on save."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menu: rooms, policy, or finish."""
        if user_input is not None:
            step = user_input.get("next_step")
            if step == "rooms":
                return await self.async_step_rooms()
            if step == "policy":
                return await self.async_step_policy()
            if step == "screens":
                return await self.async_step_screens()
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("next_step"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(
                                    value="rooms", label="Rooms"
                                ),
                                selector.SelectOptionDict(
                                    value="policy", label="Policy and weather"
                                ),
                                selector.SelectOptionDict(
                                    value="screens", label="Screens"
                                ),
                                selector.SelectOptionDict(
                                    value="done", label="Reload integration"
                                ),
                            ],
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            description_placeholders={
                "title": self.config_entry.title,
            },
        )

    async def async_step_rooms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit up to six room slots in entry.data."""
        current = rooms_from_entry(self.config_entry.data.get(CONF_ROOMS, []))

        if user_input is not None:
            rooms = _parse_room_slots(user_input)
            new_data = {
                **dict(self.config_entry.data),
                CONF_ROOMS: rooms,
            }
            self.hass.config_entries.async_update_entry(
                self.config_entry, data=new_data
            )
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="rooms",
            data_schema=_rooms_schema(current),
        )

    async def async_step_policy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit policy and outdoor weather fields in entry.data."""
        data = dict(self.config_entry.data)

        if user_input is not None:
            policy_patch = {
                CONF_CENTRAL_CLIMATE: user_input[CONF_CENTRAL_CLIMATE],
                CONF_EXCLUDE_LABEL: user_input.get(CONF_EXCLUDE_LABEL) or "",
                CONF_LIMIT_TRVS_TO_CENTRAL: user_input[CONF_LIMIT_TRVS_TO_CENTRAL],
                CONF_RAISE_CENTRAL: user_input[CONF_RAISE_CENTRAL],
                CONF_RAISE_CENTRAL_MAX: user_input[CONF_RAISE_CENTRAL_MAX],
                CONF_AC_POLICY: user_input[CONF_AC_POLICY],
                CONF_AC_ASSIST: user_input[CONF_AC_ASSIST],
                CONF_AC_ASSIST_GAP: user_input[CONF_AC_ASSIST_GAP],
                CONF_RUNAWAY_GUARD: user_input[CONF_RUNAWAY_GUARD],
                CONF_RUNAWAY_GUARD_TOLERANCE: user_input[
                    CONF_RUNAWAY_GUARD_TOLERANCE
                ],
                CONF_WEATHER_ENTITY: _normalise_optional_entity(
                    user_input.get(CONF_WEATHER_ENTITY)
                ),
                CONF_OUTDOOR_TEMPERATURE: _normalise_optional_entity(
                    user_input.get(CONF_OUTDOOR_TEMPERATURE)
                ),
                CONF_OUTDOOR_HUMIDITY: _normalise_optional_entity(
                    user_input.get(CONF_OUTDOOR_HUMIDITY)
                ),
                CONF_FEELS_LIKE: _normalise_optional_entity(
                    user_input.get(CONF_FEELS_LIKE)
                ),
                CONF_ELECTRICITY_RATE: _normalise_optional_entity(
                    user_input.get(CONF_ELECTRICITY_RATE)
                ),
                CONF_GAS_RATE: _normalise_optional_entity(
                    user_input.get(CONF_GAS_RATE)
                ),
            }
            new_data = {**dict(self.config_entry.data), **policy_patch}
            self.hass.config_entries.async_update_entry(
                self.config_entry, data=new_data
            )
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="policy",
            data_schema=_policy_schema(data),
        )

    async def async_step_screens(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Attach extra howels.thermostat screens to this entry."""
        data = dict(self.config_entry.data)
        primary = as_str(data.get(CONF_THERMOSTAT_DEVICE_ID)) or None
        current: list[str] = []
        if primary:
            current.append(primary)
        for device_id in as_entity_ids(data.get(CONF_EXTRA_DIAL_DEVICE_IDS)):
            if device_id not in current:
                current.append(device_id)

        if user_input is not None:
            selected = as_entity_ids(user_input.get(_DIAL_DEVICES))
            if not selected:
                return self.async_show_form(
                    step_id="screens",
                    data_schema=_screens_schema(current),
                    errors={"base": "need_dial"},
                )
            new_primary, extras = split_dial_selection(
                selected, current_primary=primary
            )
            new_data = {
                **data,
                CONF_EXTRA_DIAL_DEVICE_IDS: list(extras),
            }
            if new_primary:
                new_data[CONF_THERMOSTAT_DEVICE_ID] = new_primary
            self.hass.config_entries.async_update_entry(
                self.config_entry, data=new_data
            )
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="screens",
            data_schema=_screens_schema(current),
        )


def _screens_schema(device_ids: list[str]) -> vol.Schema:
    """Multi-select of howels.thermostat devices that share this entry."""
    return vol.Schema(
        {
            vol.Required(_DIAL_DEVICES, default=device_ids): selector.DeviceSelector(
                selector.DeviceSelectorConfig(
                    integration="esphome",
                    manufacturer="howels",
                    model="thermostat",
                    multiple=True,
                )
            )
        }
    )