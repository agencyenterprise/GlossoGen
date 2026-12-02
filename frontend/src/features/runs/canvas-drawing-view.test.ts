// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { CanvasDrawingView } from "./canvas-drawing-view";
import { mergeEntries } from "./display-entry";

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

const DRAWING = {
  width: 4,
  height: 3,
  pixels: [
    { x: 0, y: 0 },
    { x: 3, y: 2 },
  ],
  canvas_charge: "painted_pixels" as const,
};

const BOX_DRAWING = {
  width: 16,
  height: 16,
  pixels: [
    { x: 2, y: 1 },
    { x: 4, y: 3 },
    { x: 3, y: 2 },
  ],
  canvas_charge: "bounding_box" as const,
};

it("paints one black square per pixel at the pixel's column and row", async () => {
  await act(async () => root.render(createElement(CanvasDrawingView, { drawing: DRAWING })));

  const painted = [...container.querySelectorAll('rect[fill="#000000"]')].map(rect => [
    rect.getAttribute("x"),
    rect.getAttribute("y"),
  ]);
  expect(painted).toEqual([
    ["0", "0"],
    ["3", "2"],
  ]);
  expect(container.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 4 3");
  expect(container.textContent).toContain("2 pixels · 4x3 canvas");
});

it("leaves out the grid on a canvas too large for it, so the pixels stay visible", async () => {
  const large = {
    width: 256,
    height: 256,
    pixels: [{ x: 255, y: 0 }],
    canvas_charge: "painted_pixels" as const,
  };

  await act(async () => root.render(createElement(CanvasDrawingView, { drawing: large })));

  expect(container.querySelectorAll("line")).toHaveLength(0);
  expect(container.querySelectorAll('rect[fill="#000000"]')).toHaveLength(1);
  expect(container.querySelector("svg")?.getAttribute("width")).toBe("512");
});

it("draws the grid under the pixels on a small canvas", async () => {
  await act(async () => root.render(createElement(CanvasDrawingView, { drawing: DRAWING })));

  const shapes = [...container.querySelectorAll("svg > *")].map(shape => shape.tagName);
  expect(shapes.lastIndexOf("line")).toBeLessThan(shapes.indexOf("rect", 1));
  expect(container.querySelectorAll("line")).toHaveLength(5 + 4);
});

it("shows no bounding box for a drawing charged its painted pixels", async () => {
  await act(async () => root.render(createElement(CanvasDrawingView, { drawing: DRAWING })));

  expect(container.querySelector('[data-role="bounding-box-outline"]')).toBeNull();
});

it("outlines the bounding box and captions its area for a drawing charged by it", async () => {
  await act(async () => root.render(createElement(CanvasDrawingView, { drawing: BOX_DRAWING })));

  const outline = container.querySelector('[data-role="bounding-box-outline"]');
  expect(["x", "y", "width", "height"].map(attribute => outline?.getAttribute(attribute))).toEqual([
    "2",
    "1",
    "3",
    "3",
  ]);
  expect(container.querySelector('[data-role="bounding-box-fill"]')).not.toBeNull();
  expect(container.textContent).toContain("bounding box 3x3 = 9 pixels · 3 painted · 16x16 canvas");
});

it("carries a drawing message's pixels into its chat entry", () => {
  const entries = mergeEntries(
    [
      {
        message_id: "m1",
        channel_id: "link_a",
        sender_agent_id: "viewer_a_1",
        sender_display_name: "Viewer 1",
        text: "",
        timestamp: "2026-11-27T10:00:00.000Z",
        round_number: 1,
        token_count: 0,
        drawing: DRAWING,
      },
    ],
    [],
    [],
    [],
    [],
    {},
    {},
    {},
    {}
  );

  expect(entries.map(entry => entry.drawing)).toEqual([DRAWING]);
});
