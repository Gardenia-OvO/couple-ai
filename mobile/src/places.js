export function mergePlaces(previous = [], incoming = []) {
  const unique = new Map();
  for (const place of [...previous, ...incoming]) {
    if (typeof place?.name !== "string" || !place.name.trim()) continue;
    const key = JSON.stringify([place.name, place.address || [place.lat, place.lng]]);
    if (!unique.has(key)) unique.set(key, place);
    if (unique.size === 12) break;
  }
  return [...unique.values()];
}

export function routeUrl(place) {
  const { lat, lng, coordType } = place ?? {};
  if (!Number.isFinite(lat) || !Number.isFinite(lng) ||
      Math.abs(lat) > 90 || Math.abs(lng) > 180 || (!lat && !lng) ||
      !["gcj02", "bd09ll"].includes(coordType)) return null;
  const params = new URLSearchParams({
    origin: "我的位置", destination: [lat, lng].join(","), coord_type: coordType,
    mode: "driving", output: "html", src: "webapp.coupleai.chat",
  });
  return "https://api.map.baidu.com/direction?" + params.toString();
}

// 高德、腾讯使用 GCJ-02。按城市检索的百度结果为 BD-09。
export function routeChoices(place) {
  const baidu = routeUrl(place);
  if (!baidu) return [];
  let { lat, lng, name } = place;
  if (place.coordType === "bd09ll") {
    const x = lng - 0.0065, y = lat - 0.006;
    const scale = Math.PI * 3000 / 180;
    const r = Math.hypot(x, y) - 0.00002 * Math.sin(y * scale);
    const angle = Math.atan2(y, x) - 0.000003 * Math.cos(x * scale);
    lng = r * Math.cos(angle);
    lat = r * Math.sin(angle);
  }
  if (Math.abs(lat) > 90 || Math.abs(lng) > 180) return [];
  // 高德的 to 使用逗号分隔，避免店名被解释成额外参数。
  name = String(name || "目的地").replaceAll(",", "，");
  const amap = new URLSearchParams({ to: [lng, lat, name].join(","), mode: "car", coordinate: "gaode", callnative: "1", src: "InSync" });
  const qq = new URLSearchParams({ type: "drive", to: name, tocoord: [lat, lng].join(","), referer: "InSync" });
  const amapNative = new URLSearchParams({
    sourceApplication: "InSync", dlat: lat, dlon: lng, dname: name, dev: "0", t: "0",
  });
  const baiduNative = new URLSearchParams({
    origin: "我的位置", destination: [place.lat, place.lng].join(","),
    coord_type: place.coordType, mode: "driving", src: "andr.ai.couple.app",
  });
  const qqNative = new URLSearchParams(qq);
  qqNative.set("fromcoord", "CurrentLocation");
  return [
    { label: "高德地图", url: "https://uri.amap.com/navigation?" + amap, uri: "amapuri://route/plan/?" + amapNative },
    { label: "百度地图", url: baidu, uri: "baidumap://map/direction?" + baiduNative },
    { label: "腾讯地图", url: "https://apis.map.qq.com/uri/v1/routeplan?" + qq, uri: "qqmap://map/routeplan?" + qqNative },
  ];
}
