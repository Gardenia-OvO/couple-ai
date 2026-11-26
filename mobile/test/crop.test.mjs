// 头像裁剪的几何：方向、边界、出图取哪一块。
//
// 这些数在浏览器里靠肉眼很难看准（拖动方向反了也「像是对的」），
// 所以单独抽成 crop.js 在这里钉住。

import assert from "node:assert/strict";
import test from "node:test";

import {
  MAX_ZOOM,
  MIN_ZOOM,
  clampOffset,
  clampZoom,
  coverSide,
  cropRect,
  displaySize,
  travelLimit,
  zoomFromPinch,
  zoomFromWheel,
} from "../src/crop.js";

const STAGE = 280;
const portrait = { width: 900, height: 1200 }; // 手机竖拍
const landscape = { width: 1600, height: 900 }; // 横拍 / 截图
const square = { width: 500, height: 500 };

/** 浮点比较：几何算出来的都是除不尽的小数 */
function near(actual, expected, tolerance = 1e-9) {
  assert.ok(
    Math.abs(actual - expected) <= tolerance,
    `期望 ${expected}，实际 ${actual}`,
  );
}

test("coverSide：盖满方框靠短边", () => {
  assert.equal(coverSide(portrait), 900);
  assert.equal(coverSide(landscape), 900);
  assert.equal(coverSide(square), 500);
  assert.equal(coverSide({ width: 0, height: 0 }), 1); // 图还没加载时不除零
});

test("displaySize：1 倍时短边正好等于舞台，长边等比超出", () => {
  const one = displaySize(portrait, STAGE, 1);
  near(one.width, 280);
  near(one.height, (280 * 1200) / 900);

  const two = displaySize(portrait, STAGE, 2);
  near(two.width, one.width * 2);
  near(two.height, one.height * 2);
});

test("travelLimit：短边方向不能挪（挪了就露白边），长边方向按超出量给", () => {
  const tall = travelLimit(portrait, STAGE, 1);
  near(tall.x, 0);
  near(tall.y, ((280 * 1200) / 900 - 280) / 2);

  const wide = travelLimit(landscape, STAGE, 1);
  near(wide.x, ((280 * 1600) / 900 - 280) / 2);
  near(wide.y, 0);

  const noRoom = travelLimit(square, STAGE, 1);
  assert.deepEqual(noRoom, { x: 0, y: 0 });
});

test("clampOffset：越界就压回边界，方向不变", () => {
  const clamped = clampOffset(portrait, STAGE, 1, { x: 50, y: -100 });
  assert.equal(clamped.x, 0); // 竖图横向没余量
  assert.ok(clamped.y < 0); // 往上拖仍然是往上

  const limit = travelLimit(portrait, STAGE, 1);
  near(clamped.y, -limit.y);
  near(clampOffset(portrait, STAGE, 1, { x: 0, y: 0 }).y, 0);
});

test("cropRect：1 倍、没拖动时取原图正中间那块正方形", () => {
  const tall = cropRect(portrait, STAGE, 1, { x: 0, y: 0 });
  near(tall.size, 900);
  near(tall.x, 0);
  near(tall.y, (1200 - 900) / 2);

  const wide = cropRect(landscape, STAGE, 1, { x: 0, y: 0 });
  near(wide.size, 900);
  near(wide.x, (1600 - 900) / 2);
  near(wide.y, 0);
});

test("cropRect：放大以后取的块变小、仍然居中", () => {
  const zoomed = cropRect(portrait, STAGE, 2, { x: 0, y: 0 });
  near(zoomed.size, 450);
  near(zoomed.x, (900 - 450) / 2);
  near(zoomed.y, (1200 - 450) / 2);
});

test("cropRect：图往右拖，看到的是原图更靠左的内容", () => {
  const middle = cropRect(landscape, STAGE, 1, { x: 0, y: 0 });
  const draggedRight = cropRect(landscape, STAGE, 1, { x: 40, y: 0 });
  assert.ok(draggedRight.x < middle.x, "向右拖之后起点应该往左移");

  const draggedLeft = cropRect(landscape, STAGE, 1, { x: -40, y: 0 });
  assert.ok(draggedLeft.x > middle.x);
});

test("cropRect：任意缩放 + 越界的拖动，取块都落在这张图里", () => {
  const zooms = [1, 1.25, 1.6, 2, 3.3, 4];
  const offsets = [-1000, -300, 0, 300, 1000];
  for (const zoom of zooms) {
    for (const x of offsets) {
      for (const y of offsets) {
        for (const image of [portrait, landscape, square]) {
          const safe = clampOffset(image, STAGE, zoom, { x, y });
          const rect = cropRect(image, STAGE, zoom, safe);
          const label = `${image.width}x${image.height} zoom=${zoom} offset=${x},${y}`;
          assert.ok(rect.x >= -1e-9, `左边越界：${label} → ${rect.x}`);
          assert.ok(rect.y >= -1e-9, `上边越界：${label} → ${rect.y}`);
          assert.ok(rect.x + rect.size <= image.width + 1e-9, `右边越界：${label}`);
          assert.ok(rect.y + rect.size <= image.height + 1e-9, `下边越界：${label}`);
        }
      }
    }
  }
});

test("clampZoom：只在 1–4 之间，坏值当 1", () => {
  assert.equal(clampZoom(0.4), MIN_ZOOM);
  assert.equal(clampZoom(9), MAX_ZOOM);
  assert.equal(clampZoom(2.5), 2.5);
  assert.equal(clampZoom(Number.NaN), MIN_ZOOM);
});

test("zoomFromPinch：手指张开变大、捏合变小，并且封顶", () => {
  assert.equal(zoomFromPinch(1, 100, 200), 2);
  assert.equal(zoomFromPinch(2, 200, 100), 1);
  assert.equal(zoomFromPinch(1, 100, 1000), MAX_ZOOM);
  assert.equal(zoomFromPinch(3, 100, 10), MIN_ZOOM);
  assert.equal(zoomFromPinch(1, 0, 200), MIN_ZOOM); // 起点距离为 0 不炸
});

test("zoomFromWheel：往上滚放大，往下滚缩小", () => {
  assert.ok(zoomFromWheel(2, -100) > 2);
  assert.ok(zoomFromWheel(2, 100) < 2);
  assert.equal(zoomFromWheel(3.9, -5000), MAX_ZOOM);
  assert.equal(zoomFromWheel(1.1, 5000), MIN_ZOOM);
});
