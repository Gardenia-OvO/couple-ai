// 头像裁剪的几何计算。
//
// 抽成纯函数是为了能直接用 `node --test` 跑（test/crop.test.mjs）：
// 「拖动方向对不对、会不会露出白边、出图取的是哪一块」，全靠这几个数，
// 而这些东西在浏览器里靠肉眼很难看准。组件只负责手势和 DOM。

export const MIN_ZOOM = 1; // 1 = 图刚好盖满方框
export const MAX_ZOOM = 4;

export function clampZoom(value) {
  if (!Number.isFinite(value)) return MIN_ZOOM;
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value));
}

/** 盖满方框时用到的正方形边长：短边决定「最小能显示下多少」 */
export function coverSide(image) {
  return Math.min(image.width || 1, image.height || 1);
}

/** 图在舞台上的显示尺寸（zoom 放大的就是这个盒子） */
export function displaySize(image, stage, zoom) {
  const side = coverSide(image);
  return {
    width: ((image.width || 1) * stage * zoom) / side,
    height: ((image.height || 1) * stage * zoom) / side,
  };
}

/**
 * 能挪多远：图比舞台大出来的那部分的一半。
 * 图的一边刚好等于舞台时，那个方向就不能挪——挪了就会露白边。
 */
export function travelLimit(image, stage, zoom) {
  const size = displaySize(image, stage, zoom);
  return {
    x: Math.max(0, (size.width - stage) / 2),
    y: Math.max(0, (size.height - stage) / 2),
  };
}

export function clampOffset(image, stage, zoom, offset) {
  const limit = travelLimit(image, stage, zoom);
  const x = Number.isFinite(offset?.x) ? offset.x : 0;
  const y = Number.isFinite(offset?.y) ? offset.y : 0;
  return {
    x: Math.min(limit.x, Math.max(-limit.x, x)),
    y: Math.min(limit.y, Math.max(-limit.y, y)),
  };
}

/**
 * 方框里取的是原图的哪一块：`{ x, y, size }`，单位是原图像素。
 *
 * offset 的符号别弄反：offset.x > 0 表示「图被往右拖」，那么看到的是
 * 原图偏左的那块，所以中心要往左移 —— 减去 offset。
 */
export function cropRect(image, stage, zoom, offset) {
  const size = coverSide(image) / zoom;
  const ratio = size / stage; // 舞台 1px 对应原图多少 px
  const centerX = (image.width || 1) / 2 - (offset?.x || 0) * ratio;
  const centerY = (image.height || 1) / 2 - (offset?.y || 0) * ratio;
  return { x: centerX - size / 2, y: centerY - size / 2, size };
}

/**
 * 从舞台手势换算成新的缩放：双指间距离放大几倍，图就放大几倍。
 * 分开写是为了让测试能直接验证「手指张开 → 图变大」这个方向。
 */
export function zoomFromPinch(startZoom, startDistance, currentDistance) {
  if (!startDistance) return clampZoom(startZoom);
  return clampZoom(startZoom * ((currentDistance || 0) / startDistance));
}

/** 滚轮 / 触控板：deltaY < 0（往上）放大，> 0 缩小 */
export function zoomFromWheel(startZoom, deltaY) {
  return clampZoom(startZoom * Math.exp(-deltaY * 0.0015));
}
