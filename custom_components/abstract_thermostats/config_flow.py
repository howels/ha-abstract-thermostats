"""Config flow for Abstract Thermostats."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .blueprint import (
    async_list_thermostat_automations,
    async_read_blueprint_config,
)
from .const import CONF_AUTOMATION_ENTITY_ID, DOMAIN


class AbstractThermostatsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Bind one thermostat_rooms automation; each room becomes a climate device."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return AbstractThermostatsOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which thermostat rooms automation to bind."""
        errors: dict[str, str] = {}
        automations = async_list_thermostat_automations(self.hass)

        if not automations:
            return self.async_abort(reason="no_automations")

        options = [
            selector.SelectOptionDict(value=entity_id, label=name)
            for entity_id, name in automations
        ]

        if user_input is not None:
            entity_id = user_input[CONF_AUTOMATION_ENTITY_ID]
            await self.async_set_unique_id(entity_id)
            self._abort_if_unique_id_configured()

            config = async_read_blueprint_config(self.hass, entity_id)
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
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AUTOMATION_ENTITY_ID): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
        )


class AbstractThermostatsOptionsFlow(OptionsFlow):
    """Reload climate devices from the bound automation."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer a reload after blueprint room or policy changes."""
        if user_input is not None:
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({}),
            description_placeholders={
                "automation": self.config_entry.data.get(CONF_AUTOMATION_ENTITY_ID, "")
            },
        )
