"""Config flow for Abstract Thermostats."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .blueprint import async_read_blueprint_config
from .const import AUTOMATION_DOMAIN, CONF_AUTOMATION_ENTITY_ID, DOMAIN
from .populate import async_populate_room_selectors

_LOGGER = logging.getLogger(__name__)

_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AUTOMATION_ENTITY_ID): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=AUTOMATION_DOMAIN)
        )
    }
)


class AbstractThermostatsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Bind one thermostat_rooms automation; each room becomes a climate device."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        _config_entry: Any,
    ) -> AbstractThermostatsOptionsFlow:
        """Return the options flow handler."""
        return AbstractThermostatsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which thermostat rooms automation to bind."""
        errors: dict[str, str] = {}

        if user_input is not None:
            entity_id = user_input[CONF_AUTOMATION_ENTITY_ID]
            await self.async_set_unique_id(entity_id)
            self._abort_if_unique_id_configured()

            try:
                config = async_read_blueprint_config(self.hass, entity_id)
            except Exception:  # noqa: BLE001 — surface as a form error, never crash the flow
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
                    state = self.hass.states.get(entity_id)
                    return self.async_create_entry(
                        title=state.name if state else entity_id,
                        data={CONF_AUTOMATION_ENTITY_ID: entity_id},
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=_USER_SCHEMA,
            errors=errors,
        )


class AbstractThermostatsOptionsFlow(OptionsFlowWithReload):
    """Reload climate devices from the bound automation."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer a reload after blueprint room or policy changes."""
        if user_input is not None:
            automation_entity_id = self.config_entry.data.get(CONF_AUTOMATION_ENTITY_ID)
            if automation_entity_id:
                await async_populate_room_selectors(
                    self.hass, automation_entity_id
                )
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({}),
            description_placeholders={
                "automation": self.config_entry.data.get(CONF_AUTOMATION_ENTITY_ID, "")
            },
        )
