import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { chromium } from "playwright";

const component = new URL("../../custom_components/rainradar/", import.meta.url);
const bundle = await readFile(new URL("frontend/dist/rainradar-card.js", component));
const bands = JSON.parse(await readFile(new URL("radar_bands.json", component), "utf8"));
const image = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==", "base64");

for (const type of ["text/javascript", "module"]) {
  test("Dashboard card via " + type, async (t) => {
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    // Exercise the shipped IIFE without depending on a tile server or DWD.
    await page.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: "<!doctype html><body></body>" });
      if (url.pathname.endsWith(".js")) return route.fulfill({ contentType: "text/javascript", body: bundle });
      return route.fulfill({ contentType: "image/png", body: image });
    });
    await page.goto("http://rainradar.test/");
    await page.addScriptTag({ url: "/rainradar-card.js", type });
    // Stale and current resource URLs can both execute on a dashboard reload.
    await page.addScriptTag({ url: "/rainradar-card.js?duplicate", type });
    assert.deepEqual(await page.evaluate(() => window.customCards.map((card) => card.type)),
      ["rainradar-card", "rainradar-legend-card"]);
    await page.evaluate(async () => {
      const picker = document.createElement("hui-card-picker");
      document.body.append(picker);
      const preview = picker.attachShadow({ mode: "open" });
      for (const { type } of window.customCards) {
        const card = document.createElement(type);
        card.setConfig(card.constructor.getStubConfig());
        preview.append(card);
        await card.updateComplete;
        if (card.shadowRoot.querySelector("#map, .band")) throw new Error("Live card in the picker");
      }
      const card = preview.querySelector("rainradar-card");
      if (card.constructor.getConfigElement().localName !== "rainradar-card-editor") throw new Error("Missing editor");
      card.style.cssText = "display:block;width:600px;height:380px";
      const attrs = { frames: { past: [{ ts: new Date().toISOString(), url: "/observed.png" }], nowcast: [] } };
      card.hass = { states: { "zone.home": {attributes:{ latitude: 52, longitude: 10 }},
        "sensor.rainradar_radar_frames": { attributes: attrs } } };
      document.body.append(card, preview.querySelector("rainradar-legend-card"));
    });
    const card = page.locator("rainradar-card").last();
    await card.locator(".leaflet-image-layer[src$='observed.png']").waitFor();
    assert.equal(await card.locator(".leaflet-marker-icon").count(), 1);
    assert.equal(await card.getByRole("link", { name: "OpenStreetMap contributors" }).count(), 1);
    assert.deepEqual(await page.locator("rainradar-legend-card .swatch").evaluateAll((swatches) =>
      swatches.map((swatch) => getComputedStyle(swatch).backgroundColor)), bands.map(({ color }) =>
      "rgb(" + color.slice(1).match(/../g).map((channel) => parseInt(channel, 16)).join(", ") + ")"));
    await card.getByTitle("Play", { exact: true }).click();
    await card.getByTitle("Pause", { exact: true }).waitFor();
    // Reinsert while hidden. ResizeObserver must restart the map once measurable.
    await card.evaluate((element) => {
      element.remove();
      element.style.display = "none";
      document.body.append(element);
    });
    await card.evaluate(async (element) => {
      await element.updateComplete;
      element.style.display = "block";
    });
    await card.locator(".leaflet-image-layer").waitFor();
    await card.getByTitle("Play", { exact: true }).waitFor();
    assert.equal(await card.locator(".leaflet-marker-icon").count(), 1);
    // DWD can revise the same valid time without changing the frame count.
    await card.evaluate((element) => {
      const id = "sensor.rainradar_radar_frames";
      const frame = element.hass.states[id].attributes.frames.past[0];
      const revised = { frames: { past: [{ ...frame, url: "/replacement.png" }], nowcast: [] } };
      element.hass = { states: { ...element.hass.states, [id]: { attributes: revised } } };
    });
    await card.locator(".leaflet-image-layer[src$='replacement.png']").waitFor();
    await card.evaluate((element) => element.setConfig({ frames_entity: "sensor.my_frames" }));
    await card.locator(".leaflet-image-layer").waitFor({ state: "detached" });
    await card.evaluate((element) => {
      const state = element.hass.states["sensor.rainradar_radar_frames"];
      element.hass = { states: { ...element.hass.states, "sensor.my_frames": state } };
    });
    await card.locator(".leaflet-image-layer[src$='replacement.png']").waitFor();
    assert.deepEqual(errors, []);
  });
}
