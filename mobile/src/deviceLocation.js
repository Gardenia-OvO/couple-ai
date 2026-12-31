import { androidLocation } from "./location.js";
import { Capacitor } from "@capacitor/core";
import { Geolocation } from "@capacitor/geolocation";

// Web 的 requestPermissions 未实现。直接读位置，让浏览器自己处理首次授权和撤销。
export const deviceLocation = Capacitor.isNativePlatform()
  ? (Capacitor.getPlatform() === "android" ? androidLocation(Geolocation, window.localStorage) : Geolocation)
  : { getCurrentPosition: options => Geolocation.getCurrentPosition(options) };
