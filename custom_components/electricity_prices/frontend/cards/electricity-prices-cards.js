/**
 * Dashboard cards shipped with the Electricity Prices integration: the entry module, which registers
 * the cards and the tile feature (the editors register themselves when the first one is asked
 * for, see loadEditors in base.js).
 *
 * Loaded into every frontend by the integration itself (frontend/__init__.py), so there is
 * nothing to install. Plain web components without dependencies or a build step: the only
 * interface to Home Assistant is the `hass` object, which keeps the cards independent of
 * frontend internals. The modules import each other by relative path; the integration serves
 * them under a URL with its version, so an update never mixes old and new modules.
 *
 * Each module imports only from those before it: util → time → data → ui → config → strings,
 * styles → reload → base → battery (the energy card's) → the cards (forecast → now, chart → energy) → this entry; the tile
 * feature (outlook-feature) needs only util to config, strings and reload. The editors
 * (editors.js) come after the cards and are loaded on demand only, by import() from base.js.
 */

import { CARD_TEXTS, FEATURE_NAMES, languageStrings } from "./strings.js";
import { ElectricityPricesCardWindow, ElectricityPricesEditorUnavailable } from "./base.js";
import { ElectricityPricesForecastCard } from "./forecast-card.js";
import { ElectricityPricesNowCard } from "./now-card.js";
import { ElectricityPricesChartCard } from "./chart-card.js";
import { ElectricityPricesEnergyCard } from "./energy-card.js";
import { ElectricityPricesOutlookFeature } from "./outlook-feature.js";

// Named so the browser fetches every module right after this one, not one level deeper at a time
import "./util.js";
import "./time.js";
import "./data.js";
import "./ui.js";
import "./config.js";
import "./styles.js";
import "./reload.js";
import "./battery.js";

// Read when asked: Home Assistant sets the page's language after this module has loaded, and the
// card picker reads the names when it opens
const named = (kind, entry) =>
  Object.defineProperties(entry, {
    name: { get: () => languageStrings(CARD_TEXTS)[kind][0], enumerable: true },
    description: { get: () => languageStrings(CARD_TEXTS)[kind][1], enumerable: true },
  });

/**
 * Registering the elements. This script is loaded by the integration while Home Assistant's
 * frontend starts, and the frontend swaps window.customElements for a scoped registry early on.
 * A definition made before the swap stays in the old registry, which HA no longer asks: the card
 * would show as an error until the page is loaded again. So register now, and again until the
 * registry in use also holds HA's own ha-card: then it's the final one, and ours are in it.
 */
function registerElements() {
  if (!customElements.get("electricity-prices-forecast-card")) {
    customElements.define("electricity-prices-forecast-card", ElectricityPricesForecastCard);
  }
  if (!customElements.get("electricity-prices-now-card")) {
    customElements.define("electricity-prices-now-card", ElectricityPricesNowCard);
  }
  if (!customElements.get("electricity-prices-chart-card")) {
    customElements.define("electricity-prices-chart-card", ElectricityPricesChartCard);
  }
  if (!customElements.get("electricity-prices-energy-card")) {
    customElements.define("electricity-prices-energy-card", ElectricityPricesEnergyCard);
  }
  if (!customElements.get("electricity-prices-editor-unavailable")) {
    customElements.define("electricity-prices-editor-unavailable", ElectricityPricesEditorUnavailable);
  }
  if (!customElements.get("electricity-prices-card-window")) {
    customElements.define("electricity-prices-card-window", ElectricityPricesCardWindow);
  }
  if (!customElements.get("electricity-prices-outlook-feature")) {
    customElements.define("electricity-prices-outlook-feature", ElectricityPricesOutlookFeature);
  }
  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === "electricity-prices-forecast-card")) {
    window.customCards.push(
      named("forecast", {
      type: "electricity-prices-forecast-card",
      preview: true,
      documentationURL: "https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-cards#forecast-card",
      })
    );
  }
  if (!window.customCards.some((card) => card.type === "electricity-prices-now-card")) {
    window.customCards.push(
      named("now", {
      type: "electricity-prices-now-card",
      preview: true,
      documentationURL: "https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-cards#now-card",
      })
    );
  }
  if (!window.customCards.some((card) => card.type === "electricity-prices-chart-card")) {
    window.customCards.push(
      named("chart", {
      type: "electricity-prices-chart-card",
      preview: true,
      documentationURL: "https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-cards#chart-card",
      })
    );
  }
  if (!window.customCards.some((card) => card.type === "electricity-prices-energy-card")) {
    window.customCards.push(
      named("energy", {
      type: "electricity-prices-energy-card",
      preview: true,
      documentationURL: "https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-cards#energy-card",
      })
    );
  }
  window.customCardFeatures = window.customCardFeatures || [];
  if (!window.customCardFeatures.some((feature) => feature.type === "electricity-prices-outlook-feature")) {
    window.customCardFeatures.push({
      type: "electricity-prices-outlook-feature",
      get name() {
        return languageStrings(FEATURE_NAMES);
      },
      // Offered only for sensors that carry the outlook: the Current Electricity Price sensor
      isSupported: (hass, context) => {
        const stateObj = context && context.entity_id && hass.states[context.entity_id];
        return Boolean(stateObj && stateObj.attributes.outlook_hours);
      },
      configurable: false,
    });
  }
}

// Checks stop after a minute, for pages that never load HA's cards (e.g. a cast receiver)
const REGISTER_UNTIL = Date.now() + 60000;
(function registerWhenReady() {
  registerElements();
  if (!customElements.get("ha-card") && Date.now() < REGISTER_UNTIL) setTimeout(registerWhenReady, 50);
})();
