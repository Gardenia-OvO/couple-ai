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

export function routeUrl({ lat, lng, coordType }) {
  if (!Number.isFinite(lat) || !Number.isFinite(lng) ||
      Math.abs(lat) > 90 || Math.abs(lng) > 180 || (!lat && !lng) ||
      !["gcj02", "bd09ll"].includes(coordType)) return null;
  const params = new URLSearchParams({
    origin: "我的位置", destination: [lat, lng].join(","), coord_type: coordType,
    mode: "driving", output: "html", src: "webapp.coupleai.chat",
  });
  return "https://api.map.baidu.com/direction?" + params.toString();
}
