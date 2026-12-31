package ai.couple.app;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(MapRoutesPlugin.class);
        super.onCreate(savedInstanceState);
    }
}
