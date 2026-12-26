import android.content.ClipData;
import android.os.IBinder;
import java.lang.reflect.Method;
import java.util.Locale;

/** Read only player tags from this Android device, never forwarding unrelated clipboard text. */
final class PlayerClipboard {
    private static ClipData primaryClip() throws Exception {
        IBinder binder = (IBinder) Class.forName("android.os.ServiceManager")
            .getMethod("getService", String.class).invoke(null, "clipboard");
        Object service = Class.forName("android.content.IClipboard$Stub")
            .getMethod("asInterface", IBinder.class).invoke(null, binder);
        // Android added the user ID, attribution tag and virtual device ID over time.
        for (Method method : Class.forName("android.content.IClipboard").getMethods()) {
            if (!method.getName().equals("getPrimaryClip")) continue;
            Class<?>[] types = method.getParameterTypes();
            Object[] args = new Object[types.length];
            args[0] = "com.android.shell";
            for (int i = 1; i < types.length; i++) {
                if (types[i] == int.class) args[i] = 0;
                else if (types[i] != String.class) throw new IllegalStateException("Unknown clipboard API");
            }
            return (ClipData) method.invoke(service, args);
        }
        throw new IllegalStateException("Clipboard unavailable");
    }

    static String read() throws Exception {
        ClipData clip = primaryClip();
        if (clip == null || clip.getItemCount() == 0) return "CLIP 0 -";
        CharSequence text = clip.getItemAt(0).getText();
        String value = text == null ? "" : text.toString().trim().toUpperCase(Locale.US);
        String tag = value.matches("#?[0289PYLQGRJCUV]{3,16}") ? value : "-";
        return "CLIP " + clip.getDescription().getTimestamp() + " " + tag;
    }
}
