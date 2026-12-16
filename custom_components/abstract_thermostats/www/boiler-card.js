/**
 * Abstract Thermostats boiler card.
 *
 * Resource URL: /abstract_thermostats/boiler-card.js
 *
 * type: custom:abstract-thermostats-boiler-card
 */
(() => {
  const CARD_TYPE = "abstract-thermostats-boiler-card";
  const WS_TYPE = "abstract_thermostats/boiler_history";

  class AbstractThermostatsBoilerCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._payload = null;
      this._error = "";
      this._loading = false;
      this._fetchedAt = 0;
    }

    static getStubConfig() {
      return { hours: 168 };
    }

    setConfig(config) {
      this._config = config || {};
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

    connectedCallback() {
      this._render();
    }

    getCardSize() {
      return 5;
    }

    async _load() {
      if (!this._hass) return;
      this._loading = true;
      this._fetchedAt = Date.now();
      const hours = Number(this._config.hours) > 0 ? Number(this._config.hours) : 168;
      try {
        this._payload = await this._hass.callWS({
          type: WS_TYPE,
          hours,
          entry_id: this._config.entry_id || undefined,
        });
        this._error = "";
      } catch (err) {
        this._payload = null;
        this._error = (err && err.message) || "Boiler history is not available.";
        this._fetchedAt = 0;
      } finally {
        this._loading = false;
        this._render();
      }
    }

    _render() {
      if (!this.isConnected) return;
      const root = this._ensure();
      const headline = this._headline();
      const chart = this._payload ? this._chart(this._payload) : "";
      const message = this._error
        ? `<p class="message">${this._escape(this._error)}</p>`
        : this._payload
          ? ""
          : `<p class="message">Loading the last week.</p>`;
      root.innerHTML = `
        <h3>Boiler command from the rooms</h3>
        <p class="description">The setpoint the rooms required, and the boiler setpoint that was recorded.</p>
        <p class="headline">${this._escape(headline)}</p>
        ${message}
        ${chart}
        <div class="legend">
          <span><i class="swatch demand"></i>Calculated demand</span>
          <span><i class="swatch recorded"></i>Recorded boiler</span>
          <span><i class="swatch shade"></i>In heat while no room was short</span>
        </div>
      `;
    }

    _headline() {
      if (!this._payload) {
        const hours = Number(this._config.hours) > 0 ? Number(this._config.hours) : 168;
        return `Last ${Math.round(hours / 24)} days`;
      }
      const hours = Number(this._payload.hours_on_without_demand);
      if (!Number.isFinite(hours)) return "Last 7 days";
      return `${hours.toFixed(1)} hours in heat while no room was short`;
    }

    _chart(payload) {
      const samples = payload.samples || [];
      if (samples.length < 2) return "";
      const width = 640;
      const height = 260;
      const left = 44;
      const right = 12;
      const top = 12;
      const bottom = 28;
      const values = [];
      samples.forEach((sample) => {
        if (sample.recorded_setpoint != null) values.push(sample.recorded_setpoint);
        if (sample.demand_setpoint != null) values.push(sample.demand_setpoint);
      });
      const low = Math.min(17.5, ...(values.length ? values : [18]));
      const high = Math.max(22.5, ...(values.length ? values : [22]));
      const start = Date.parse(samples[0].t);
      const end = Date.parse(samples[samples.length - 1].t);
      const span = Math.max(end - start, 1);
      const xOf = (iso) =>
        left + ((Date.parse(iso) - start) / span) * (width - left - right);
      const yOf = (value) =>
        top + ((high - value) / (high - low)) * (height - top - bottom);
      const shades = [];
      for (let i = 0; i < samples.length - 1; i += 1) {
        const sample = samples[i];
        if (sample.recorded_mode === "heat" && sample.demand_mode === "off") {
          const x = xOf(sample.t);
          const next = xOf(samples[i + 1].t);
          shades.push(
            `<rect class="shade" x="${x.toFixed(1)}" y="${top}" width="${Math.max(next - x, 0).toFixed(1)}" height="${height - top - bottom}"></rect>`
          );
        }
      }
      const yTicks = [];
      for (let value = Math.ceil(low); value <= Math.floor(high); value += 1) {
        const y = yOf(value);
        yTicks.push(
          `<line class="grid" x1="${left}" x2="${width - right}" y1="${y}" y2="${y}"></line>` +
            `<text class="tick" x="${left - 6}" y="${y + 4}" text-anchor="end">${value}</text>`
        );
      }
      const day = 24 * 60 * 60 * 1000;
      const xTicks = [];
      const firstDay = new Date(start);
      firstDay.setUTCHours(0, 0, 0, 0);
      for (let t = firstDay.getTime(); t <= end; t += day) {
        if (t < start) continue;
        const x = left + ((t - start) / span) * (width - left - right);
        const label = new Intl.DateTimeFormat("en-GB", {
          day: "numeric",
          month: "short",
          timeZone: "UTC",
        }).format(new Date(t));
        xTicks.push(
          `<text class="tick" x="${x}" y="${height - 8}" text-anchor="middle">${label}</text>`
        );
      }
      return `
        <svg class="chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="Recorded boiler setpoint, calculated demand, and intervals in heat while no room was short">
          ${shades.join("")}
          ${yTicks.join("")}
          ${xTicks.join("")}
          ${this._lines(samples, xOf, yOf, "recorded_setpoint", "recorded")}
          ${this._lines(samples, xOf, yOf, "demand_setpoint", "demand")}
        </svg>
      `;
    }

    _lines(samples, xOf, yOf, key, klass) {
      const parts = [];
      let run = [];
      const flush = () => {
        if (run.length < 2) {
          run = [];
          return;
        }
        const points = run
          .map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`)
          .join(" ");
        parts.push(`<polyline class="series ${klass}" points="${points}"></polyline>`);
        run = [];
      };
      samples.forEach((sample, index) => {
        const value = sample[key];
        if (value == null) {
          flush();
          return;
        }
        const y = yOf(value);
        run.push({ x: xOf(sample.t), y });
        const next = samples[index + 1];
        if (!next || next[key] == null) {
          if (next) run.push({ x: xOf(next.t), y });
          flush();
        }
      });
      flush();
      return parts.join("");
    }

    _ensure() {
      let card = this.querySelector("ha-card");
      if (!card) {
        card = document.createElement("ha-card");
        const style = document.createElement("style");
        style.textContent = `
          ha-card { padding: 16px; }
          h3 { margin: 0 0 4px; font-size: 1.1rem; font-weight: 500; }
          .description { margin: 0 0 4px; color: var(--primary-text-color); }
          .headline, .message { margin: 0 0 12px; color: var(--secondary-text-color); }
          .chart { width: 100%; height: auto; display: block; }
          .shade { fill: color-mix(in srgb, var(--primary-text-color) 14%, transparent); }
          .grid { stroke: var(--divider-color); stroke-width: 1; }
          .tick { fill: var(--secondary-text-color); font-size: 11px; }
          .series { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
          .series.demand { stroke: var(--green-color, #2e7d32); }
          .series.recorded { stroke: var(--orange-color, #ef6c00); }
          .legend { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 8px; color: var(--primary-text-color); font-size: 0.85rem; }
          .swatch { display: inline-block; width: 12px; height: 12px; margin-right: 6px; vertical-align: -1px; }
          .swatch.demand { background: var(--green-color, #2e7d32); }
          .swatch.recorded { background: var(--orange-color, #ef6c00); }
          .swatch.shade {
            background: color-mix(in srgb, var(--primary-text-color) 14%, transparent);
            box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--primary-text-color) 35%, transparent);
          }
        `;
        this.prepend(style);
        this.append(card);
      }
      return card;
    }

    _escape(value) {
      return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }
  }

  if (!customElements.get(CARD_TYPE)) {
    customElements.define(CARD_TYPE, AbstractThermostatsBoilerCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
    window.customCards.push({
      type: CARD_TYPE,
      name: "Abstract Thermostats Boiler Card",
      description:
        "The setpoint the rooms required, and the boiler setpoint that was recorded.",
    });
  }
})();
