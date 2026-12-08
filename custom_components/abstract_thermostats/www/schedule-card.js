/**
 * Abstract Thermostats — room schedule editor.
 *
 * Resource URL: /abstract_thermostats/schedule-card.js
 *
 * type: custom:abstract-thermostats-schedule-card
 */
(() => {
  const CARD_TYPE = "abstract-thermostats-schedule-card";
  const DOMAIN = "abstract_thermostats";
  const MODES = [
    { value: "heat", label: "Heat" },
    { value: "cool", label: "Cool" },
    { value: "heat_cool", label: "Heat/Cool" },
    { value: "off", label: "Off" },
  ];
  const TIME_RE = /^([01]?\d|2[0-3]):([0-5]\d)$/;

  const newId = () =>
    Math.random().toString(16).slice(2, 10) + Math.random().toString(16).slice(2, 6);

  const padTime = (value) => {
    const m = String(value || "").trim().match(TIME_RE);
    if (!m) return null;
    return `${String(Number(m[1])).padStart(2, "0")}:${m[2]}`;
  };

  const minutes = (hhmm) => {
    const padded = padTime(hhmm);
    if (!padded) return 0;
    const [h, m] = padded.split(":").map(Number);
    return h * 60 + m;
  };

  const sortEntries = (entries) =>
    [...entries].sort((a, b) => minutes(a.time) - minutes(b.time));

  class AbstractThermostatsScheduleCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._areaId = null;
      this._selectedScheduleId = null;
      this._draft = null;
      this._dirty = false;
      this._error = "";
      this._lastSig = "";
    }

    static getStubConfig() {
      return {};
    }

    setConfig(config) {
      this._config = config || {};
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      if (!this._areaId) {
        const rooms = this._rooms();
        if (rooms.length) {
          const preferred = this._config.entity
            ? rooms.find((r) => r.entity_id === this._config.entity)
            : null;
          this._selectRoom(preferred || rooms[0]);
          return;
        }
      }
      const room = this._currentRoom();
      const sig = room
        ? JSON.stringify({
            schedules: room.schedules,
            active: room.active_schedule_id,
            hold: room.hold_until,
            status: room.schedule_status,
            issues: room.schedule_issues,
          })
        : "";
      if (this._dirty) {
        return;
      }
      if (this.shadowRoot?.activeElement || this.contains(document.activeElement)) {
        if (sig === this._lastSig) return;
        // Defer rebuild while typing; still refresh when remote data changes.
      }
      if (sig !== this._lastSig) {
        this._lastSig = sig;
        this._syncDraftFromHass();
        this._render();
      }
    }

    getCardSize() {
      return 6;
    }

    _rooms() {
      if (!this._hass) return [];
      return Object.values(this._hass.states)
        .filter(
          (s) =>
            s.entity_id.startsWith("climate.") &&
            Array.isArray(s.attributes.schedules) &&
            s.attributes.area_id
        )
        .map((s) => ({
          entity_id: s.entity_id,
          area_id: s.attributes.area_id,
          name: s.attributes.friendly_name || s.entity_id,
          schedules: s.attributes.schedules || [],
          active_schedule_id: s.attributes.active_schedule_id || null,
          active_schedule_name: s.attributes.active_schedule_name || "",
          hold_until: s.attributes.schedule_hold_until || null,
          schedule_status: s.attributes.schedule_status || "empty",
          schedule_issues: s.attributes.schedule_issues || [],
        }))
        .sort((a, b) => a.name.localeCompare(b.name));
    }

    _currentRoom() {
      return this._rooms().find((r) => r.area_id === this._areaId) || null;
    }

    _selectRoom(room) {
      if (this._dirty && !window.confirm("Discard unsaved schedule edits?")) {
        this._render();
        return;
      }
      this._areaId = room.area_id;
      this._dirty = false;
      this._error = "";
      const active =
        room.schedules.find((s) => s.id === room.active_schedule_id) ||
        room.schedules[0] ||
        null;
      this._selectedScheduleId = active ? active.id : null;
      this._syncDraftFromHass();
      this._lastSig = "";
      this._render();
    }

    _syncDraftFromHass() {
      const room = this._currentRoom();
      if (!room) {
        this._draft = null;
        return;
      }
      let schedule =
        room.schedules.find((s) => s.id === this._selectedScheduleId) || null;
      if (!schedule && room.schedules.length) {
        schedule = room.schedules[0];
        this._selectedScheduleId = schedule.id;
      }
      this._draft = schedule ? JSON.parse(JSON.stringify(schedule)) : null;
      this._dirty = false;
    }

    _validateDraft() {
      if (!this._draft) return ["No schedule selected"];
      const errors = [];
      const name = (this._draft.name || "").trim();
      if (!name) errors.push("Name is required");
      const entries = this._draft.entries || [];
      if (!entries.length) errors.push("Add at least one entry");
      const seen = new Set();
      entries.forEach((e, i) => {
        const t = padTime(e.time);
        if (!t) errors.push(`Entry ${i + 1}: time must be HH:MM`);
        else if (seen.has(t)) errors.push(`Entry ${i + 1}: duplicate time ${t}`);
        else seen.add(t);
        if (!MODES.some((m) => m.value === e.mode)) {
          errors.push(`Entry ${i + 1}: invalid mode`);
        } else if (e.mode !== "off") {
          const sp = Number(e.setpoint);
          if (!Number.isFinite(sp) || sp < 4 || sp > 35) {
            errors.push(`Entry ${i + 1}: setpoint must be 4–35`);
          }
        }
      });
      return errors;
    }

    async _call(service, data) {
      if (!this._hass) return false;
      try {
        await this._hass.callService(DOMAIN, service, {
          area_id: this._areaId,
          ...data,
        });
        this._error = "";
        this._dirty = false;
        return true;
      } catch (err) {
        this._error = err?.message || String(err);
        this._render();
        return false;
      }
    }

    async _saveDraft() {
      if (!this._draft) return;
      const errors = this._validateDraft();
      if (errors.length) {
        this._error = errors.join("; ");
        this._render();
        return;
      }
      const entries = sortEntries(this._draft.entries || []).map((e) => {
        const row = { time: padTime(e.time), mode: e.mode || "heat" };
        if (row.mode !== "off") row.setpoint = Number(e.setpoint ?? 20);
        return row;
      });
      await this._call("upsert_schedule", {
        schedule: {
          id: this._draft.id,
          name: this._draft.name || "Schedule",
          active: !!this._draft.active,
          entries,
        },
      });
      this._render();
    }

    async _createSchedule() {
      const id = newId();
      const schedule = {
        id,
        name: "New schedule",
        active: false,
        entries: [
          { time: "06:30", mode: "heat", setpoint: 20.5 },
          { time: "22:00", mode: "off" },
        ],
      };
      this._selectedScheduleId = id;
      this._draft = schedule;
      this._dirty = true;
      if (await this._call("upsert_schedule", { schedule })) {
        this._syncDraftFromHass();
      }
      this._render();
    }

    async _deleteSchedule() {
      if (!this._draft) return;
      if (!window.confirm(`Delete schedule “${this._draft.name}”?`)) return;
      const id = this._draft.id;
      if (await this._call("remove_schedule", { schedule_id: id })) {
        this._selectedScheduleId = null;
        this._draft = null;
      }
      this._render();
    }

    async _setActive(scheduleId) {
      await this._call("set_active_schedule", { schedule_id: scheduleId || "" });
      this._render();
    }

    _mutateDraft(mutator) {
      if (!this._draft) return;
      mutator(this._draft);
      this._dirty = true;
      this._error = "";
      this._render();
    }

    _addEntry() {
      this._mutateDraft((draft) => {
        draft.entries = draft.entries || [];
        draft.entries.push({ time: "12:00", mode: "heat", setpoint: 20 });
        draft.entries = sortEntries(draft.entries);
      });
    }

    _removeEntry(index) {
      this._mutateDraft((draft) => {
        draft.entries.splice(index, 1);
      });
    }

    _escape(text) {
      return String(text)
        .replace(/&/g, "&amp;")
        .replace(/"/g, "&quot;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
    }

    _renderBar(entries) {
      const sorted = sortEntries(entries || []);
      if (!sorted.length) {
        return `<div class="bar empty">No entries</div>`;
      }
      const slots = [];
      for (let i = 0; i < sorted.length; i++) {
        const start = minutes(sorted[i].time);
        const end = i + 1 < sorted.length ? minutes(sorted[i + 1].time) : 24 * 60;
        const width = Math.max(end - start, 1);
        const mode = sorted[i].mode || "heat";
        const label =
          mode === "off"
            ? "Off"
            : `${mode.replace("_", "/")} ${sorted[i].setpoint ?? ""}°`;
        const t = padTime(sorted[i].time) || "--:--";
        slots.push(
          `<div class="slot mode-${this._escape(mode)}" style="flex:${width}" title="${this._escape(
            `${t} · ${label}`
          )}"><span>${this._escape(t)}</span><small>${this._escape(label)}</small></div>`
        );
      }
      const first = minutes(sorted[0].time);
      if (first > 0) {
        const wrap = sorted[sorted.length - 1];
        const mode = wrap.mode || "heat";
        const label = mode === "off" ? "Off" : `${wrap.setpoint ?? ""}°`;
        slots.unshift(
          `<div class="slot mode-${this._escape(mode)} wrap" style="flex:${first}" title="${this._escape(
            `From previous day · ${label}`
          )}"><span>00:00</span><small>${this._escape(label)}</small></div>`
        );
      }
      return `<div class="bar">${slots.join("")}</div>`;
    }

    _render() {
      if (!this._hass) {
        this.innerHTML = `<ha-card><div class="pad">Waiting for Home Assistant…</div></ha-card>`;
        return;
      }
      const rooms = this._rooms();
      const room = this._currentRoom();
      const draft = this._draft;
      const title = this._escape(this._config.title || "Room schedules");

      this.innerHTML = `
        <ha-card header="${title}">
          <div class="pad">
            ${
              this._error
                ? `<p class="error">${this._escape(this._error)}</p>`
                : ""
            }
            ${
              room && room.schedule_status === "degraded" && room.schedule_issues.length
                ? `<p class="warn">${this._escape(room.schedule_issues.join("; "))}</p>`
                : ""
            }
            <label class="row">Room
              <select id="room">
                ${rooms
                  .map(
                    (r) =>
                      `<option value="${this._escape(r.area_id)}" ${
                        r.area_id === this._areaId ? "selected" : ""
                      }>${this._escape(r.name)}</option>`
                  )
                  .join("")}
              </select>
            </label>
            ${
              !room
                ? `<p class="hint">No abstract room climates with schedule attributes found.</p>`
                : `
            <div class="row schedules">
              <select id="schedule">
                ${room.schedules
                  .map(
                    (s) =>
                      `<option value="${this._escape(s.id)}" ${
                        s.id === this._selectedScheduleId ? "selected" : ""
                      }>${this._escape(s.name)}${s.active ? " (active)" : ""}</option>`
                  )
                  .join("")}
              </select>
              <button id="add-schedule" type="button">Add</button>
              <button id="manual" type="button" title="No active schedule">Manual</button>
            </div>
            ${
              room.hold_until
                ? `<p class="hint">Manual hold until ${this._escape(room.hold_until)}</p>`
                : ""
            }
            ${
              draft
                ? `
            <label class="row">Name
              <input id="name" type="text" value="${this._escape(draft.name || "")}" />
            </label>
            <label class="row check">
              <input id="active" type="checkbox" ${draft.active ? "checked" : ""} />
              Active for this room
            </label>
            ${this._renderBar(draft.entries || [])}
            <div class="entries">
              ${(draft.entries || [])
                .map((e, i) => {
                  const t = padTime(e.time) || "12:00";
                  return `
                <div class="entry" data-i="${i}">
                  <input class="time" type="time" value="${this._escape(t)}" />
                  <select class="mode">
                    ${MODES.map(
                      (m) =>
                        `<option value="${m.value}" ${
                          e.mode === m.value ? "selected" : ""
                        }>${m.label}</option>`
                    ).join("")}
                  </select>
                  <input class="setpoint" type="number" step="0.5" min="4" max="35"
                    value="${e.setpoint ?? 20}" ${e.mode === "off" ? "disabled" : ""} />
                  <button class="remove" type="button" title="Remove">×</button>
                </div>`;
                })
                .join("")}
            </div>
            <div class="row actions">
              <button id="add-entry" type="button">Add entry</button>
              <button id="save" type="button" class="primary" ${
                this._dirty ? "" : "disabled"
              }>Save</button>
              <button id="delete" type="button" class="danger">Delete schedule</button>
            </div>
            `
                : `<p class="hint">No schedules yet. Add one to control this room through the day.</p>`
            }
            `
            }
          </div>
        </ha-card>
      `;
      this._bind();
      this._style();
    }

    _bind() {
      this.querySelector("#room")?.addEventListener("change", (ev) => {
        const room = this._rooms().find((r) => r.area_id === ev.target.value);
        if (room) this._selectRoom(room);
      });
      this.querySelector("#schedule")?.addEventListener("change", (ev) => {
        if (this._dirty && !window.confirm("Discard unsaved schedule edits?")) {
          this._render();
          return;
        }
        this._selectedScheduleId = ev.target.value;
        this._syncDraftFromHass();
        this._render();
      });
      this.querySelector("#add-schedule")?.addEventListener("click", () =>
        this._createSchedule()
      );
      this.querySelector("#manual")?.addEventListener("click", () => this._setActive(""));
      this.querySelector("#add-entry")?.addEventListener("click", () => this._addEntry());
      this.querySelector("#save")?.addEventListener("click", () => this._saveDraft());
      this.querySelector("#delete")?.addEventListener("click", () => this._deleteSchedule());
      this.querySelector("#name")?.addEventListener("change", (ev) => {
        this._mutateDraft((d) => {
          d.name = ev.target.value;
        });
      });
      this.querySelector("#active")?.addEventListener("change", async (ev) => {
        if (!this._draft) return;
        this._draft.active = ev.target.checked;
        this._dirty = true;
        if (ev.target.checked) {
          await this._setActive(this._draft.id);
        } else {
          await this._setActive("");
        }
        await this._saveDraft();
      });
      this.querySelectorAll(".entry").forEach((row) => {
        const i = Number(row.dataset.i);
        row.querySelector(".time")?.addEventListener("change", (ev) => {
          const t = padTime(ev.target.value);
          if (!t) {
            this._error = `Invalid time on entry ${i + 1}`;
            this._render();
            return;
          }
          this._mutateDraft((d) => {
            d.entries[i].time = t;
            d.entries = sortEntries(d.entries);
          });
        });
        row.querySelector(".mode")?.addEventListener("change", (ev) => {
          this._mutateDraft((d) => {
            d.entries[i].mode = ev.target.value;
            if (d.entries[i].mode === "off") delete d.entries[i].setpoint;
            else if (d.entries[i].setpoint == null) d.entries[i].setpoint = 20;
          });
        });
        row.querySelector(".setpoint")?.addEventListener("change", (ev) => {
          this._mutateDraft((d) => {
            d.entries[i].setpoint = Number(ev.target.value);
          });
        });
        row.querySelector(".remove")?.addEventListener("click", () =>
          this._removeEntry(i)
        );
      });
    }

    _style() {
      if (this.querySelector("style[data-at-sched]")) return;
      const style = document.createElement("style");
      style.setAttribute("data-at-sched", "1");
      style.textContent = `
        .pad { padding: 0 16px 16px; }
        .row { display: flex; gap: 8px; align-items: center; margin: 8px 0; flex-wrap: wrap; }
        .row select, .row input[type=text] { flex: 1; min-width: 8rem; }
        .check { justify-content: flex-start; }
        .hint { opacity: 0.7; font-size: 0.9rem; }
        .error { color: var(--error-color, #b00020); font-size: 0.9rem; }
        .warn { color: var(--warning-color, #f57c00); font-size: 0.9rem; }
        .bar { display: flex; height: 52px; border-radius: 8px; overflow: hidden; border: 1px solid var(--divider-color); margin: 12px 0; }
        .bar.empty { align-items: center; justify-content: center; opacity: 0.6; }
        .slot { display: flex; flex-direction: column; justify-content: center; padding: 4px 6px; min-width: 0; overflow: hidden; color: var(--text-primary-color, #fff); }
        .slot span { font-size: 0.75rem; font-weight: 600; }
        .slot small { font-size: 0.7rem; opacity: 0.9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .mode-heat { background: #c45c26; }
        .mode-cool { background: #2a6f97; }
        .mode-heat_cool { background: #6a4c93; }
        .mode-off { background: #5c5c5c; }
        .entries { display: flex; flex-direction: column; gap: 8px; }
        .entry { display: grid; grid-template-columns: 7rem 8rem 5rem 2rem; gap: 8px; align-items: center; }
        button { cursor: pointer; }
        button.primary { font-weight: 600; }
        button.danger { color: var(--error-color, #b00020); }
        button:disabled { opacity: 0.5; cursor: default; }
      `;
      this.querySelector("ha-card")?.prepend(style);
    }
  }

  if (!customElements.get(CARD_TYPE)) {
    customElements.define(CARD_TYPE, AbstractThermostatsScheduleCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === CARD_TYPE)) {
    window.customCards.push({
      type: CARD_TYPE,
      name: "Abstract Thermostats Schedule Card",
      description: "Edit free-form daily temperature schedules per room.",
    });
  }
})();
