package org.sd2sneslink.bridge;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.Context;
import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;
import android.os.Build;

import java.util.Arrays;

/** Minimal CDC-ACM USB serial bridge exposed to Python through Chaquopy. */
public final class UsbSerialBridge {
    private static final Object LOCK = new Object();
    private static Context appContext;
    private static UsbDeviceConnection connection;
    private static UsbInterface usbInterface;
    private static UsbEndpoint endpointIn;
    private static UsbEndpoint endpointOut;

    private UsbSerialBridge() {}

    public static void init(Context context) {
        appContext = context.getApplicationContext();
    }

    public static String getNativeLibraryDir() {
        if (appContext == null) return "";
        return appContext.getApplicationInfo().nativeLibraryDir;
    }

    private static UsbDevice findSerialDevice(UsbManager manager) {
        UsbDevice fallback = null;
        for (UsbDevice device : manager.getDeviceList().values()) {
            boolean hasBulk = false;
            for (int i = 0; i < device.getInterfaceCount(); i++) {
                UsbInterface iface = device.getInterface(i);
                if (iface.getInterfaceClass() == UsbConstants.USB_CLASS_COMM) {
                    return device;
                }
                boolean in = false, out = false;
                for (int j = 0; j < iface.getEndpointCount(); j++) {
                    UsbEndpoint ep = iface.getEndpoint(j);
                    if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                        if (ep.getDirection() == UsbConstants.USB_DIR_IN) in = true;
                        else out = true;
                    }
                }
                if (in && out) hasBulk = true;
            }
            if (fallback == null && hasBulk) fallback = device;
        }
        return fallback;
    }

    public static boolean hasDevice() {
        if (appContext == null) return false;
        UsbManager manager = (UsbManager) appContext.getSystemService(Context.USB_SERVICE);
        return manager != null && findSerialDevice(manager) != null;
    }

    public static boolean hasPermission() {
        if (appContext == null) return false;
        UsbManager manager = (UsbManager) appContext.getSystemService(Context.USB_SERVICE);
        if (manager == null) return false;
        UsbDevice device = findSerialDevice(manager);
        return device != null && manager.hasPermission(device);
    }

    public static void requestPermission(Activity activity, PendingIntent intent) {
        UsbManager manager = (UsbManager) activity.getSystemService(Context.USB_SERVICE);
        if (manager == null) return;
        UsbDevice device = findSerialDevice(manager);
        if (device != null) manager.requestPermission(device, intent);
    }

    public static void openDevice() {
        synchronized (LOCK) {
            if (connection != null) return;
            if (appContext == null) throw new IllegalStateException("Contexto Android indisponível");
            UsbManager manager = (UsbManager) appContext.getSystemService(Context.USB_SERVICE);
            if (manager == null) throw new IllegalStateException("USB Manager indisponível");
            UsbDevice device = findSerialDevice(manager);
            if (device == null) {
                throw new IllegalStateException("SD2SNES não encontrado no USB OTG. Conecte o cartucho.");
            }
            if (!manager.hasPermission(device)) {
                throw new IllegalStateException("Permissão de acesso ao USB não concedida.");
            }
            UsbInterface chosen = null;
            UsbEndpoint in = null, out = null;
            for (int i = 0; i < device.getInterfaceCount() && chosen == null; i++) {
                UsbInterface iface = device.getInterface(i);
                UsbEndpoint ti = null, to = null;
                for (int j = 0; j < iface.getEndpointCount(); j++) {
                    UsbEndpoint ep = iface.getEndpoint(j);
                    if (ep.getType() != UsbConstants.USB_ENDPOINT_XFER_BULK) continue;
                    if (ep.getDirection() == UsbConstants.USB_DIR_IN) ti = ep;
                    else to = ep;
                }
                if (ti != null && to != null) {
                    chosen = iface;
                    in = ti;
                    out = to;
                }
            }
            if (chosen == null) throw new IllegalStateException("Nenhuma interface serial USB compatível encontrada.");
            UsbDeviceConnection conn = manager.openDevice(device);
            if (conn == null) throw new IllegalStateException("Não foi possível abrir o dispositivo USB.");
            if (!conn.claimInterface(chosen, true)) {
                conn.close();
                throw new IllegalStateException("Não foi possível reservar a interface serial USB.");
            }
            // CDC ACM: 115200 8N1 and DTR/RTS asserted.
            byte[] lineCoding = new byte[7];
            int baud = 115200;
            lineCoding[0] = (byte) (baud & 0xFF);
            lineCoding[1] = (byte) ((baud >> 8) & 0xFF);
            lineCoding[2] = (byte) ((baud >> 16) & 0xFF);
            lineCoding[3] = (byte) ((baud >> 24) & 0xFF);
            lineCoding[4] = 0; // 1 stop bit
            lineCoding[5] = 0; // no parity
            lineCoding[6] = 8; // 8 data bits
            conn.controlTransfer(0x21, 0x20, 0, chosen.getId(), lineCoding, 7, 1000);
            conn.controlTransfer(0x21, 0x22, 0x03, chosen.getId(), null, 0, 1000);
            connection = conn;
            usbInterface = chosen;
            endpointIn = in;
            endpointOut = out;
        }
    }

    public static void write(byte[] data) {
        synchronized (LOCK) {
            if (connection == null) throw new IllegalStateException("Porta serial USB fechada");
            int offset = 0;
            while (offset < data.length) {
                int sent = connection.bulkTransfer(endpointOut, data, offset, data.length - offset, 5000);
                if (sent <= 0) throw new IllegalStateException("Falha ao escrever na porta serial USB");
                offset += sent;
            }
        }
    }

    public static byte[] read(int maxBytes, int timeoutMs) {
        synchronized (LOCK) {
            if (connection == null) throw new IllegalStateException("Porta serial USB fechada");
            if (maxBytes <= 0) return new byte[0];
            byte[] buffer = new byte[maxBytes];
            int received = connection.bulkTransfer(endpointIn, buffer, maxBytes, timeoutMs);
            if (received <= 0) return new byte[0];
            return Arrays.copyOf(buffer, received);
        }
    }

    public static void closeDevice() {
        synchronized (LOCK) {
            if (connection != null) {
                try {
                    if (usbInterface != null) connection.releaseInterface(usbInterface);
                } catch (Exception ignored) {}
                try {
                    connection.close();
                } catch (Exception ignored) {}
            }
            connection = null;
            usbInterface = null;
            endpointIn = null;
            endpointOut = null;
        }
    }
}
