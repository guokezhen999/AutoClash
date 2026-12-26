import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * CLI and persistent line-protocol entrypoint (`--daemon`) for Android touch injection.
 */
public final class Touch {
    private final Gestures gestures;

    private Touch(Gestures gestures) {
        this.gestures = gestures;
    }

    private boolean dispatch(String[] tokens) throws Exception {
        if (tokens.length == 0 || tokens[0].isEmpty()) {
            return true;
        }
        String cmd = tokens[0].toLowerCase(Locale.US);
        if ("quit".equals(cmd) || "exit".equals(cmd)) {
            return false;
        }
        if ("tap".equals(cmd)) {
            if (tokens.length < 5) {
                throw new IllegalArgumentException("Usage: tap <x> <y> <width> <height> [dwell_ms]");
            }
            gestures.tap(
                Float.parseFloat(tokens[1]),
                Float.parseFloat(tokens[2]),
                Integer.parseInt(tokens[3]),
                Integer.parseInt(tokens[4]),
                tokens.length >= 6 ? Integer.parseInt(tokens[5]) : 0
            );
            return true;
        }
        if ("swipe".equals(cmd)) {
            if (tokens.length < 8) {
                throw new IllegalArgumentException("Usage: swipe <x1> <y1> <x2> <y2> <duration_ms> <width> <height>");
            }
            gestures.swipe(
                Float.parseFloat(tokens[1]),
                Float.parseFloat(tokens[2]),
                Float.parseFloat(tokens[3]),
                Float.parseFloat(tokens[4]),
                Integer.parseInt(tokens[5]),
                Integer.parseInt(tokens[6]),
                Integer.parseInt(tokens[7])
            );
            return true;
        }
        if ("pinch".equals(cmd)) {
            if (tokens.length < 8) {
                throw new IllegalArgumentException("Usage: pinch <cx> <cy> <start_r> <end_r> <duration_ms> <width> <height>");
            }
            gestures.pinch(
                Float.parseFloat(tokens[1]),
                Float.parseFloat(tokens[2]),
                Float.parseFloat(tokens[3]),
                Float.parseFloat(tokens[4]),
                Integer.parseInt(tokens[5]),
                Integer.parseInt(tokens[6]),
                Integer.parseInt(tokens[7])
            );
            return true;
        }
        throw new IllegalArgumentException("Unknown command: " + cmd);
    }

    private void runDaemon() throws Exception {
        System.out.println("READY");
        System.out.flush();
        BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String line;
        while ((line = reader.readLine()) != null) {
            String trimmed = line.trim();
            if (trimmed.isEmpty()) {
                continue;
            }
            String[] tokens = trimmed.split("\\s+");
            try {
                if ("clipboard-tag".equals(trimmed)) {
                    System.out.println(PlayerClipboard.read());
                    System.out.flush();
                    continue;
                }
                boolean keepRunning = dispatch(tokens);
                System.out.println("OK");
                System.out.flush();
                if (!keepRunning) {
                    break;
                }
            } catch (Exception error) {
                String message = error.getMessage();
                if (message == null || message.isEmpty()) {
                    message = error.getClass().getSimpleName();
                }
                System.out.println("ERR " + message.replace('\n', ' ').replace('\r', ' '));
                System.out.flush();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        GestureSampler sampler = new GestureSampler();
        MotionInjector injector = new MotionInjector(sampler);
        Touch touch = new Touch(new Gestures(sampler, injector));
        if (args.length == 1 && "--daemon".equals(args[0])) {
            touch.runDaemon();
            return;
        }
        if (args.length == 0) {
            throw new IllegalArgumentException("Expected --daemon or <tap|swipe|pinch> ...");
        }
        touch.dispatch(args);
    }
}
