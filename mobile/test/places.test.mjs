import test from "node:test";
import assert from "node:assert/strict";
import { mergePlaces, routeUrl, routeChoices } from "../src/places.js";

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

test("Android 驾车路线只带目标地点，百度保留原坐标，高德腾讯使用转换坐标", () => {
  const place = { lat: 39.921336, lng: 116.410369, coordType: "bd09ll", name: "A & B?x=1", uri: "file://test" };
  const [a, b, t] = routeChoices(place).map(route => new URL(route.uri));
  assert.equal(a.protocol + "//" + a.host + a.pathname, "amapuri://route/plan/");
  assert.equal(b.protocol + "//" + b.host + b.pathname, "baidumap://map/direction");
  assert.equal(t.protocol + "//" + t.host + t.pathname, "qqmap://map/routeplan");
  assert.equal(a.searchParams.get("t"), "0");
  assert.equal(a.searchParams.get("sourceApplication"), "InSync");
  assert.equal(t.searchParams.get("referer"), "InSync");
  assert.equal(a.searchParams.get("dname"), place.name);
  assert.equal(b.searchParams.get("mode"), "driving");
  assert.equal(b.searchParams.get("coord_type"), "bd09ll");
  assert.equal(b.searchParams.get("destination"), "39.921336,116.410369");
  assert.equal(t.searchParams.get("type"), "drive");
  assert.equal(t.searchParams.get("fromcoord"), "CurrentLocation");
  assert.equal(t.searchParams.get("tocoord"), [a.searchParams.get("dlat"), a.searchParams.get("dlon")].join(","));
  assert.ok(Math.abs(+a.searchParams.get("dlat") - 39.915) < 0.0001);
});
