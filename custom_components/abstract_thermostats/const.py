"""Constants for Abstract Thermostats."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "abstract_thermostats"
PLATFORMS: Final = [Platform.TEXT, Platform.CLIMATE, Platform.SENSOR]

CONF_AUTOMATION_ENTITY_ID: Final = "automation_entity_id"
CONF_THERMOSTAT_DEVICE_ID: Final = "thermostat_device_id"
CONF_EXTRA_DIAL_DEVICE_IDS: Final = "extra_dial_device_ids"
CONF_ROOMS: Final = "rooms"
CONF_CENTRAL_CLIMATE: Final = "central_climate"
CONF_EXCLUDE_LABEL: Final = "exclude_label"
CONF_LIMIT_TRVS_TO_CENTRAL: Final = "limit_trvs_to_central"
CONF_RAISE_CENTRAL: Final = "raise_central"
CONF_RAISE_CENTRAL_MAX: Final = "raise_central_max"
CONF_AC_POLICY: Final = "ac_policy"
CONF_AC_ASSIST: Final = "ac_assist"
CONF_AC_ASSIST_GAP: Final = "ac_assist_gap"
CONF_RUNAWAY_GUARD: Final = "runaway_guard"
CONF_RUNAWAY_GUARD_TOLERANCE: Final = "runaway_guard_tolerance"
CONF_WEATHER_ENTITY: Final = "weather_entity"
CONF_OUTDOOR_TEMPERATURE: Final = "outdoor_temperature"
CONF_OUTDOOR_HUMIDITY: Final = "outdoor_humidity"
CONF_FEELS_LIKE: Final = "feels_like"
SERVICE_POPULATE_ROOM_SELECTORS: Final = "populate_room_selectors"
SERVICE_SET_ROOM_SCHEDULES: Final = "set_room_schedules"
SERVICE_UPSERT_SCHEDULE: Final = "upsert_schedule"
SERVICE_REMOVE_SCHEDULE: Final = "remove_schedule"
SERVICE_SET_ACTIVE_SCHEDULE: Final = "set_active_schedule"

# Schedule HVAC modes stored in `.storage` (match climate entity modes).
SCHEDULE_MODE_OFF: Final = "off"
SCHEDULE_MODE_HEAT: Final = "heat"
SCHEDULE_MODE_COOL: Final = "cool"
SCHEDULE_MODE_HEAT_COOL: Final = "heat_cool"
SCHEDULE_MODES: Final = frozenset(
    {
        SCHEDULE_MODE_OFF,
        SCHEDULE_MODE_HEAT,
        SCHEDULE_MODE_COOL,
        SCHEDULE_MODE_HEAT_COOL,
    }
)

BLUEPRINT_PATH_SUFFIX: Final = "thermostat_rooms.yaml"
AUTOMATION_DOMAIN: Final = "automation"
EVENT_THERMOSTAT_ROOM_SET: Final = "esphome.thermostat_room_set"
EVENT_THERMOSTAT_ROOMS_REQUEST: Final = "esphome.thermostat_rooms_request"
EVENT_THERMOSTAT_ROOM_MODE: Final = "esphome.thermostat_room_mode"
EVENT_THERMOSTAT_ROOM_SCHEDULE: Final = "esphome.thermostat_room_schedule"

# Attribute keys rendered as entity links in Home Assistant more-info.
ATTR_AREA_ID: Final = "area_id"
ATTR_TEMPERATURE_SENSOR_ENTITY_IDS: Final = "temperature_sensor_entity_ids"
ATTR_RADIATOR_VALVE_ENTITY_IDS: Final = "radiator_valve_entity_ids"
ATTR_AIR_CONDITIONING_ENTITY_IDS: Final = "air_conditioning_entity_ids"
ATTR_CENTRAL_HEATING_ENTITY_ID: Final = "central_heating_entity_id"
ATTR_ROOM_TEMPERATURE_SOURCE: Final = "room_temperature_source"
ATTR_CONTROL_PATH: Final = "control_path"
ATTR_SETPOINT_ACTIONS: Final = "setpoint_actions"
ATTR_HEAT_MAX_OFFSET: Final = "heat_max_offset"
ATTR_COOL_MAX_OFFSET: Final = "cool_max_offset"
ATTR_AUTOMATION_ENTITY_ID: Final = "automation_entity_id"
ATTR_ENTITY_IDS: Final = "entity_ids"
ATTR_READINGS: Final = "readings"
ATTR_SETPOINTS: Final = "setpoints"
ATTR_HVAC_MODES_BY_ENTITY: Final = "hvac_modes"
ATTR_HVAC_ACTIONS_BY_ENTITY: Final = "hvac_actions"
ATTR_ROOM_ICON: Final = "room_icon"
ATTR_SCHEDULES: Final = "schedules"
ATTR_ACTIVE_SCHEDULE_ID: Final = "active_schedule_id"
ATTR_ACTIVE_SCHEDULE_NAME: Final = "active_schedule_name"
ATTR_SCHEDULE_HOLD_UNTIL: Final = "schedule_hold_until"
ATTR_SCHEDULE_STATUS: Final = "schedule_status"
ATTR_SCHEDULE_ISSUES: Final = "schedule_issues"

SCHEDULE_STATUS_OK: Final = "ok"
SCHEDULE_STATUS_EMPTY: Final = "empty"
SCHEDULE_STATUS_DEGRADED: Final = "degraded"
SCHEDULE_ISSUE_MAX_ATTR: Final = 5

# Material icons for blueprint room icon keys (match ESPHome thermostat glyphs).
ROOM_ICON_MDI: Final = {
    "": "mdi:alphabetical-variant",
    "bed": "mdi:bed",
    "sofa": "mdi:sofa",
    "stove": "mdi:stove",
    "silverware": "mdi:silverware-fork-knife",
    "desk": "mdi:desk",
    "shower": "mdi:shower",
    "table_chair": "mdi:table-chair",
    "home": "mdi:home",
    "stairs": "mdi:stairs",
    "washing": "mdi:washing-machine",
    "garage": "mdi:garage",
    "baby": "mdi:baby-carriage",
    "radiator": "mdi:radiator",
    "thermometer": "mdi:thermometer",
}

DEFAULT_HEAT_MAX_OFFSET: Final = 3.0
DEFAULT_COOL_MAX_OFFSET: Final = 3.0
DEFAULT_RAISE_CENTRAL_MAX: Final = 22.0
DEFAULT_AC_ASSIST_GAP: Final = 0.5
DEFAULT_RUNAWAY_TOLERANCE: Final = 0.5
DEFAULT_AC_POLICY: Final = "adjust_running"
DEFAULT_CENTRAL_CLIMATE: Final = "climate.central_heating"
DEFAULT_TARGET_TEMP: Final = 20.0

MIN_TEMP: Final = 4.0
MAX_TEMP: Final = 35.0
TEMP_STEP: Final = 0.5

TRV_DEFAULT_MIN: Final = 4.0
TRV_DEFAULT_MAX: Final = 35.0
AC_DEFAULT_MIN: Final = 16.0
AC_DEFAULT_MAX: Final = 30.0
SENSOR_VALID_MIN: Final = 0.0
SENSOR_VALID_MAX: Final = 45.0

SENSOR_EXCLUDE_RE: Final = (
    r"device|outdoor|battery|cpu|mcu|raspberry|extruder|aggregate"
)

UPDATE_INTERVAL_SECONDS: Final = 60

# Temperature source identifiers (machine values).
SOURCE_ROOM_SENSORS: Final = "room_sensors"
SOURCE_AIR_CONDITIONING: Final = "air_conditioning"
SOURCE_RADIATOR_VALVES: Final = "radiator_valves"
SOURCE_NONE: Final = "none"

SOURCE_LABELS: Final = {
    SOURCE_ROOM_SENSORS: "Room temperature sensors",
    SOURCE_AIR_CONDITIONING: "Air conditioning sensors",
    SOURCE_RADIATOR_VALVES: "Radiator valve sensors",
    SOURCE_NONE: "No temperature source",
}

# Control path identifiers (machine values).
PATH_OFF: Final = "off"
PATH_HEAT: Final = "heat"
PATH_COOL: Final = "cool"
PATH_IDLE: Final = "idle"

PATH_LABELS: Final = {
    PATH_OFF: "Off",
    PATH_HEAT: "Heat",
    PATH_COOL: "Cool",
    PATH_IDLE: "Idle at target",
}

# Actuator roles in setpoint traces.
ROLE_RADIATOR_VALVE: Final = "radiator_valve"
ROLE_AIR_CONDITIONING: Final = "air_conditioning"
ROLE_CENTRAL_HEATING: Final = "central_heating"
ROLE_ROOM: Final = "room"

ACTION_SET_HVAC_MODE: Final = "set_hvac_mode"
ACTION_SET_TEMPERATURE: Final = "set_temperature"
ACTION_IDLE: Final = "idle"

AC_POLICY_ADJUST_RUNNING: Final = "adjust_running"
AC_POLICY_IGNORE: Final = "ignore"
