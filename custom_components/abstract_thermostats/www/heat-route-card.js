/**
 * Abstract Thermostats heat route card.
 *
 * Resource URL: /abstract_thermostats/heat-route-card.js
 *
 * type: custom:abstract-thermostats-heat-route-card
 * entity: the Route sensor on the Heat route device
 */
(() => {
  const CARD_TYPE = "abstract-thermostats-heat-route-card";
  const RANGES = [
    { hours: 24, label: "24 hours" },
    { hours: 168, label: "7 days" },
    { hours: 744, label: "31 days" },
  ];

  const sourceColour = {
    gas: "var(--orange-color, #ef6c00)",
    electric: "var(--info-color, #039be5)",
    unmet: "var(--error-color, #db4437)",
    idle: "var(--secondary-text-color, #727272)",
  };

  class AbstractThermostatsHeatRouteCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._hours = 168;
      this._error = "";
      this._loading = false;
      this._fetchedAt = 0;
      this._history = null;
    }

    static getStubConfig() {
      return {};
    }

    setConfig(config) {
      if (!config || !config.entity) {
        throw new Error("Select the Route sensor from the Heat route device.");
      }
      this._config = config;
      this._fetchedAt = 0;
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      const now = Date.now();
      if (!this._loading && now - this._fetchedAt > 5 * 60 * 1000) {
        this._load();
      }
    }

    getCardSize() {
      return 8;
    }

    _related() {
      const hass = this._hass;
      const routeId = this._config.entity;
      const route = hass.entities && hass.entities[routeId];
      const deviceId = route && route.device_id;
      const device = deviceId && hass.devices && hass.devices[deviceId];
      const entryId = device && (device.primary_config_entry || (device.config_entries || [])[0]);
      const onEntry = (entity) => {
        const owner = hass.devices && hass.devices[entity.device_id];
        if (!owner) return false;
        return owner.primary_config_entry === entryId || (owner.config_entries || []).includes(entryId);
      };
      const entities = Object.values(hass.entities || {}).filter(onEntry);
      const byKey = (suffix) => {
        const found = entities.find((entity) => (entity.unique_id || "").endsWith(suffix));
        return found && found.entity_id;
      };
      const rooms = entities
        .filter((entity) => (entity.unique_id || "").endsWith("_heat_source"))
        .map((entity) => ({
          entity_id: entity.entity_id,
          name: (hass.states[entity.entity_id] && hass.states[entity.entity_id].attributes.friendly_name) || entity.entity_id,
        }));
      return {
        route: routeId,
        gas: byKey("_gas_heat_price"),
        electric: byKey("_electric_heat_price"),
        cop: byKey("_coefficient_of_performance"),
        breakEven: byKey("_break_even_coefficient"),
        rooms,
      };
    }

    async _load() {
      if (!this._hass || !this._config.entity) return;
      this._loading = true;
      this._error = "";
      const end = new Date();
      const start = new Date(end.getTime() - this._hours * 3600 * 1000);
      const related = this._related();
      const entityIds = [related.route, related.gas, related.electric, related.cop, related.breakEven]
        .concat(related.rooms.map((room) => room.entity_id))
        .filter(Boolean);
      try {
        const response = await this._hass.callWS({
          type: "history/history_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          entity_ids: entityIds,
          significant_changes_only: true,
          include_start_time_state: true,
          minimal_response: false,
        });
        this._history = { related, response, start, end };
        this._fetchedAt = Date.now();
      } catch (err) {
        this._error = (err && err.message) || "Heat-route history is unavailable.";
        this._history = null;
      } finally {
        this._loading = false;
        this._render();
      }
    }

    _series(entityId) {
      const response = this._history && this._history.response;
      if (!response || !entityId) return [];
      const rows = Array.isArray(response) ? response : response[entityId];
      const list = Array.isArray(response)
        ? (response.find((row) => row[0] && row[0].entity_id === entityId) || [])
        : rows || [];
      return list
        .map((item) => ({
          t: Date.parse(item.last_changed || item.last_updated),
          state: item.state,
          attributes: item.attributes || {},
        }))
        .filter((item) => Number.isFinite(item.t));
    }

    _render() {
      const root = this;
      const rangeButtons = RANGES.map(
        (range) =>
          `<button data-hours="${range.hours}" class="${range.hours === this._hours ? "on" : ""}">${range.label}</button>`
      ).join("");
      let body = "";
      if (this._error) {
        body = `<p class="note">${this._error}</p>`;
      } else if (!this._history) {
        body = `<p class="note">${this._loading ? "Loading history." : "Select a range."}</p>`;
      } else if (!this._series(this._history.related.route).length) {
        body = `<p class="note">This range has no history.</p>`;
      } else {
        body = [
          this._sourceChart(),
          this._priceChart(),
          this._copChart(),
        ].join("");
      }
      root.innerHTML = `
        <ha-card>
          <h1 class="card-header">Heat route</h1>
          <div class="card-content">
            <div class="ranges">${rangeButtons}</div>
            <p class="note">How each room's demand was met, and what a kilowatt-hour of warmth cost.</p>
            ${body}
          </div>
        </ha-card>`;
      root.querySelectorAll("button[data-hours]").forEach((button) => {
        button.addEventListener("click", () => {
          this._hours = Number(button.dataset.hours);
          this._fetchedAt = 0;
          this._load();
        });
      });
    }

    _sourceChart() {
      const related = this._history.related;
      const rows = [{ name: "House", id: related.route, house: true }].concat(
        related.rooms.map((room) => ({ name: room.name.replace(/ Heat source$/, ""), id: room.entity_id, house: false }))
      );
      return `<h2>Source that met each room</h2>${this._bands(rows)}
        <div class="legend">
          <span><i style="background:${sourceColour.gas}"></i>Met by gas</span>
          <span><i style="background:${sourceColour.electric}"></i>Met by electric</span>
          <span><i style="background:${sourceColour.idle}"></i>Idle</span>
        </div>
        <p class="note">Gas or electric means that room needed heat and the route gave it that source. Idle means the room was within 0.5°C of its target.</p>`;
    }

    _bands(rows) {
      const start = this._history.start.getTime();
      const end = this._history.end.getTime();
      const span = Math.max(end - start, 1);
      const height = 28;
      const width = 720;
      const label = 120;
      const svgHeight = rows.length * height + 8;
      const parts = rows.map((row, index) => {
        const y = index * height;
        const series = this._series(row.id);
        let rects = "";
        for (let i = 0; i < series.length; i += 1) {
          const point = series[i];
          const next = series[i + 1] ? series[i + 1].t : end;
          const x = label + ((point.t - start) / span) * (width - label);
          const w = Math.max(((next - point.t) / span) * (width - label), 0);
          const key = point.state === "gas" || point.state === "electric" || point.state === "idle"
            ? point.state
            : "unmet";
          const colour = row.house && key === "idle" ? sourceColour.idle : sourceColour[key] || sourceColour.unmet;
          if (point.state === "unavailable" || point.state === "unknown") continue;
          rects += `<rect x="${x.toFixed(1)}" y="${y + 6}" width="${w.toFixed(1)}" height="${height - 12}" fill="${colour}"><title>${row.name}: ${point.state}</title></rect>`;
        }
        return `<text x="0" y="${y + 18}" fill="var(--primary-text-color)">${row.name}</text>${rects}`;
      });
      return `<svg viewBox="0 0 ${width} ${svgHeight}" class="chart">${parts.join("")}</svg>`;
    }

    _priceChart() {
      const related = this._history.related;
      const gas = this._series(related.gas);
      const electric = this._series(related.electric);
      return `<h2>Delivered heat price</h2>${this._lines([
        { name: "Gas heat", colour: sourceColour.gas, points: gas },
        { name: "Electric heat", colour: sourceColour.electric, points: electric },
      ], "p/kWh", 100)}
        <p class="note">Pence per kilowatt-hour of warmth. A change in which line is lower is where the cheaper source changed.</p>`;
    }

    _copChart() {
      const related = this._history.related;
      return `<h2>Outdoor temperature and coefficient of performance</h2>
        <p class="note">The coefficient and the break-even coefficient use the right-hand scale. Outdoor temperature is the sensor selected in the integration options and is not drawn here; the coefficient already includes it.</p>
        ${this._lines([
          { name: "Coefficient of performance", colour: sourceColour.electric, points: this._series(related.cop) },
          { name: "Break-even coefficient", colour: sourceColour.gas, points: this._series(related.breakEven) },
        ], "coefficient", 1)}`;
    }

    _lines(series, unit, scale) {
      const start = this._history.start.getTime();
      const end = this._history.end.getTime();
      const span = Math.max(end - start, 1);
      const width = 720;
      const height = 160;
      const values = [];
      series.forEach((item) => {
        item.points.forEach((point) => {
          const value = Number(point.state);
          if (Number.isFinite(value)) values.push(value * scale);
        });
      });
      if (!values.length) {
        return `<p class="note">This range has no ${unit} history.</p>`;
      }
      const min = Math.min(...values);
      const max = Math.max(...values);
      const plot = (value) => {
        const ratio = max === min ? 0.5 : (value - min) / (max - min);
        return height - 16 - ratio * (height - 32);
      };
      const paths = series.map((item) => {
        const commands = [];
        item.points.forEach((point) => {
          const value = Number(point.state);
          if (!Number.isFinite(value)) return;
          const x = 8 + ((point.t - start) / span) * (width - 16);
          const y = plot(value * scale);
          commands.push(`${commands.length ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`);
        });
        return `<path d="${commands.join(" ")}" fill="none" stroke="${item.colour}" stroke-width="2"><title>${item.name}</title></path>`;
      });
      const legend = series
        .map((item) => `<span><i style="background:${item.colour}"></i>${item.name}</span>`)
        .join("");
      return `<svg viewBox="0 0 ${width} ${height}" class="chart">${paths.join("")}</svg>
        <div class="legend">${legend}<span>${min.toFixed(1)}–${max.toFixed(1)} ${unit}</span></div>`;
    }
  }

  if (!customElements.get(CARD_TYPE)) {
    customElements.define(CARD_TYPE, AbstractThermostatsHeatRouteCard);
  }
  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
    window.customCards.push({
      type: CARD_TYPE,
      name: "Abstract Thermostats Heat Route Card",
      description: "How demand was met, and the price of warmth from the boiler and the heat pump.",
    });
  }

  const style = document.createElement("style");
  style.textContent = `
    ${CARD_TYPE} .ranges { display: flex; gap: 8px; margin-bottom: 8px; }
    ${CARD_TYPE} button { border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); border-radius: 4px; padding: 4px 8px; }
    ${CARD_TYPE} button.on { border-color: var(--primary-color); }
    ${CARD_TYPE} h2 { font-size: 1rem; font-weight: 500; margin: 16px 0 4px; }
    ${CARD_TYPE} .note { color: var(--secondary-text-color); font-size: 0.85rem; }
    ${CARD_TYPE} .chart { width: 100%; height: auto; }
    ${CARD_TYPE} .legend { display: flex; flex-wrap: wrap; gap: 8px 16px; color: var(--primary-text-color); font-size: 0.85rem; }
    ${CARD_TYPE} .legend i { display: inline-block; width: 12px; height: 12px; margin-right: 6px; }
  `;
  document.head.appendChild(style);
})();
