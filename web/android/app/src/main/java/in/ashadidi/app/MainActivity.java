package in.ashadidi.app;

import android.os.Bundle;
import android.view.View;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(OfflineSpeechPlugin.class);
        registerPlugin(NoticePlugin.class);
        super.onCreate(savedInstanceState);

        // Android 15+ draws apps under the status bar. Keep every screen below it, on an ink band with white icons.
        View content = findViewById(android.R.id.content);
        content.setBackgroundColor(0xFF12161C); // --ink-stage
        WindowCompat.getInsetsController(getWindow(), content).setAppearanceLightStatusBars(false);
        ViewCompat.setOnApplyWindowInsetsListener(content, (view, insets) -> {
            int top = insets.getInsets(WindowInsetsCompat.Type.statusBars() | WindowInsetsCompat.Type.displayCutout()).top;
            view.setPadding(0, top, 0, 0);
            return insets.inset(0, top, 0, 0); // so the page's env(safe-area-inset-top) is 0, not counted twice
        });
    }
}
