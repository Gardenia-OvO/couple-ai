package ai.couple.app;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "MapRoutes")
public class MapRoutesPlugin extends Plugin {
    @PluginMethod
    public void open(PluginCall call) {
        String uri = call.getString("uri", "");
        String app;
        String download;
        if (uri.startsWith("amapuri://route/plan/?")) {
            app = "com.autonavi.minimap";
            download = "https://mobile.amap.com/cn/download.html";
        } else if (uri.startsWith("baidumap://map/direction?")) {
            app = "com.baidu.BaiduMap";
            download = "https://map.baidu.com/zt/client/index/";
        } else if (uri.startsWith("qqmap://map/routeplan?")) {
            app = "com.tencent.map";
            download = "https://sj.qq.com/appdetail/com.tencent.map";
        } else {
            call.reject("不支持的地图路线");
            return;
        }

        Intent intent;
        try {
            getContext().getPackageManager().getApplicationInfo(app, 0);
            intent = new Intent(Intent.ACTION_VIEW, Uri.parse(uri)).setPackage(app);
        } catch (PackageManager.NameNotFoundException absent) {
            // 下载页固定，不传目的地，也不采用地图结果中的外部链接。
            intent = new Intent(Intent.ACTION_VIEW, Uri.parse(download));
        }
        try {
            getActivity().startActivity(intent);
            call.resolve();
        } catch (ActivityNotFoundException | SecurityException error) {
            call.reject("打开失败，请检查地图或浏览器是否可用");
        }
    }
}
