package org.sd2sneslink.bridge;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final String ACTION_USB_PERMISSION = "org.sd2sneslink.bridge.USB_PERMISSION";

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ExecutorService executor = Executors.newSingleThreadExecutor();

    private PyObject bridge;
    private EditText networkField;
    private TextView statusView;
    private TextView logView;
    private Button startButton;
    private Button stopButton;
    private String pendingStartSsid;
    private boolean permissionReceiverRegistered = false;

    private final BroadcastReceiver usbReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (!ACTION_USB_PERMISSION.equals(intent.getAction())) return;
            boolean granted = intent.getBooleanExtra(android.hardware.usb.UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    || intent.getBooleanExtra("android.hardware.usb.extra.PERMISSION_GRANTED", false);
            if (granted && pendingStartSsid != null) {
                String ssid = pendingStartSsid;
                pendingStartSsid = null;
                launchPythonStart(ssid);
            } else {
                statusView.setText("Permissão USB recusada.");
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        UsbSerialBridge.init(this);
        copyAsset("cacert.pem");
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(this));
        }
        bridge = Python.getInstance().getModule("android_bridge");
        buildUi();
        registerUsbReceiver();
        loadInitialName();
        handler.postDelayed(this::pollOnce, 400);
    }

    private void copyAsset(String name) {
        File target = new File(getFilesDir(), name);
        if (target.exists()) return;
        try (InputStream in = getAssets().open(name);
             FileOutputStream out = new FileOutputStream(target)) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = in.read(buffer)) > 0) out.write(buffer, 0, count);
        } catch (Exception ignored) {}
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), dp(16), dp(16), dp(16));

        TextView title = new TextView(this);
        title.setText("sd2snes+ Link — Android");
        title.setTextSize(22);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title);

        TextView description = new TextView(this);
        description.setText("QUsb2Snes local sobre USB OTG: rede virtual, RetroAchievements, Satellaview, nuvem, patches e firmware. Use somente com o SNES no menu.");
        description.setPadding(0, dp(6), 0, dp(12));
        root.addView(description);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        TextView label = new TextView(this);
        label.setText("Nome da rede:");
        row.addView(label);
        networkField = new EditText(this);
        networkField.setSingleLine(true);
        networkField.setInputType(InputType.TYPE_CLASS_TEXT);
        networkField.setHint("sd2snes-link");
        row.addView(networkField, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        root.addView(row);

        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.HORIZONTAL);
        buttons.setPadding(0, dp(10), 0, dp(10));
        startButton = new Button(this);
        startButton.setText("Iniciar ponte");
        startButton.setOnClickListener(v -> onStartClicked());
        buttons.addView(startButton);
        stopButton = new Button(this);
        stopButton.setText("Parar");
        stopButton.setEnabled(false);
        stopButton.setOnClickListener(v -> onStopClicked());
        buttons.addView(stopButton);
        root.addView(buttons);

        statusView = new TextView(this);
        statusView.setText("Parado — nada foi enviado ao cartucho.");
        statusView.setPadding(0, dp(4), 0, dp(8));
        root.addView(statusView);

        ScrollView scroll = new ScrollView(this);
        logView = new TextView(this);
        logView.setTypeface(Typeface.MONOSPACE);
        logView.setTextSize(12);
        scroll.addView(logView);
        root.addView(scroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void registerUsbReceiver() {
        IntentFilter filter = new IntentFilter(ACTION_USB_PERMISSION);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(usbReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(usbReceiver, filter);
        }
        permissionReceiverRegistered = true;
    }

    private void loadInitialName() {
        executor.execute(() -> {
            try {
                String name = bridge.callAttr("initial_name", getFilesDir().getAbsolutePath()).toString();
                runOnUiThread(() -> networkField.setText(name));
            } catch (Exception ignored) {}
        });
    }

    private void onStartClicked() {
        String ssid = networkField.getText().toString().trim();
        if (ssid.isEmpty()) {
            statusView.setText("Informe o nome da rede virtual.");
            return;
        }
        if (!UsbSerialBridge.hasDevice()) {
            statusView.setText("SD2SNES não encontrado. Conecte o cartucho via USB OTG.");
            return;
        }
        if (!UsbSerialBridge.hasPermission()) {
            pendingStartSsid = ssid;
            statusView.setText("Autorize o acesso ao SD2SNES na janela do Android...");
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_IMMUTABLE;
            PendingIntent intent = PendingIntent.getBroadcast(
                    this, 0, new Intent(ACTION_USB_PERMISSION).setPackage(getPackageName()), flags);
            UsbSerialBridge.requestPermission(this, intent);
            return;
        }
        launchPythonStart(ssid);
    }

    private void launchPythonStart(String ssid) {
        startButton.setEnabled(false);
        stopButton.setEnabled(true);
        statusView.setText("Iniciando ponte USB...");
        executor.execute(() -> {
            try {
                String error = bridge.callAttr(
                        "start", getFilesDir().getAbsolutePath(), ssid).toString();
                if (error != null && !error.isEmpty()) {
                    runOnUiThread(() -> statusView.setText(error));
                }
            } catch (Exception exc) {
                runOnUiThread(() -> {
                    statusView.setText("Falha: " + exc.getMessage());
                    startButton.setEnabled(true);
                    stopButton.setEnabled(false);
                });
            }
        });
    }

    private void onStopClicked() {
        stopButton.setEnabled(false);
        statusView.setText("Parando...");
        executor.execute(() -> {
            try {
                bridge.callAttr("stop");
            } catch (Exception ignored) {}
        });
    }

    private void pollOnce() {
        executor.execute(() -> {
            try {
                String json = bridge.callAttr("poll").toString();
                JSONObject obj = new JSONObject(json);
                JSONArray lines = obj.optJSONArray("lines");
                final StringBuilder incoming = new StringBuilder();
                if (lines != null) {
                    for (int i = 0; i < lines.length(); i++) {
                        incoming.append(lines.optString(i)).append("\n");
                    }
                }
                final boolean running = obj.optBoolean("running", false);
                final String status = obj.optString("status", "Parado");
                runOnUiThread(() -> {
                    if (incoming.length() > 0) {
                        logView.append(incoming.toString());
                        int scrollAmount = logView.getLayout() == null ? 0
                                : logView.getLayout().getLineTop(logView.getLineCount()) - logView.getHeight();
                        if (scrollAmount > 0) logView.scrollTo(0, scrollAmount);
                    }
                    if (!status.startsWith("Parando") || !running) statusView.setText(status);
                    startButton.setEnabled(!running);
                    stopButton.setEnabled(running);
                });
            } catch (Exception exc) {
                runOnUiThread(() -> statusView.setText("Erro: " + exc.getMessage()));
            }
            handler.postDelayed(this::pollOnce, 400);
        });
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (permissionReceiverRegistered) {
            try {
                unregisterReceiver(usbReceiver);
            } catch (Exception ignored) {}
        }
        try {
            if (bridge != null) bridge.callAttr("stop");
        } catch (Exception ignored) {}
        UsbSerialBridge.closeDevice();
        executor.shutdownNow();
        super.onDestroy();
    }
}
