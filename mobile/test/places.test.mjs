import test from "node:test";
import assert from "node:assert/strict";
import { mergePlaces, routeUrl } from "../src/places.js";

test("只传目的地坐标，忽略返回的外部链接，保留坐标系", () => {
  for (const coordType of ["gcj02", "bd09ll"]) {
    const url = new URL(routeUrl({ lat: 24.5, lng: 118.1, coordType, url: "https://example.org" }));
    assert.equal(url.origin, "https://api.map.baidu.com");
    assert.equal(url.searchParams.get("destination"), "24.5,118.1");
    assert.equal(url.searchParams.get("coord_type"), coordType);
    assert.equal(url.searchParams.get("origin"), "我的位置");
  }
  for (const pair of [[null, 30], [0, 0], [91, 1], [12, Infinity]]) {
    assert.equal(routeUrl({ lat: pair[0], lng: pair[1], coordType: "gcj02" }), null);
  }
});

test("多轮工具调用去重，保留同名分店，限制列表长度", () => {
  const first = { name: "茶馆", address: "甲" };
  assert.equal(mergePlaces([first], [null, first, { ...first, address: "乙" }]).length, 2);
  assert.equal(mergePlaces([], Array.from({ length: 20 }, (_, i) => ({ name: String(i) }))).length, 12);
});
