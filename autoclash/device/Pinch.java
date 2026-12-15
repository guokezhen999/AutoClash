import android.os.SystemClock;
import android.view.InputDevice;
import android.view.InputEvent;
import android.view.MotionEvent;
import java.lang.reflect.Method;

public final class Pinch {
    private final MotionEvent.PointerProperties[] fingers = new MotionEvent.PointerProperties[2];
    private final MotionEvent.PointerCoords[] points = new MotionEvent.PointerCoords[2];
    private final Object manager;
    private final Method inject;
    private final long downTime;

    private Pinch(float centerY) throws Exception {
        Class<?> type = Class.forName("android.hardware.input.InputManager");
        manager = type.getMethod("getInstance").invoke(null);
        inject = type.getMethod("injectInputEvent", InputEvent.class, int.class);
        for (int index = 0; index < 2; index++) {
            fingers[index] = new MotionEvent.PointerProperties();
            fingers[index].id = index;
            fingers[index].toolType = MotionEvent.TOOL_TYPE_FINGER;
            points[index] = new MotionEvent.PointerCoords();
            points[index].y = centerY;
            points[index].pressure = 1;
            points[index].size = 1;
        }
        downTime = SystemClock.uptimeMillis();
    }

    private void send(int action, int count) throws Exception {
        MotionEvent event = MotionEvent.obtain(downTime, SystemClock.uptimeMillis(), action,
                count, fingers, points, 0, 0, 1, 1, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
        try {
            if (!(Boolean) inject.invoke(manager, event, 1)) {
                throw new IllegalStateException("Touch rejected: " + action);
            }
        } finally {
            event.recycle();
        }
    }

    private void spread(float centerX, float radius) {
        points[0].x = centerX - radius;
        points[1].x = centerX + radius;
    }

    private void run(float centerX, float start, float end, int duration) throws Exception {
        int second = 1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT;
        spread(centerX, start);
        send(MotionEvent.ACTION_DOWN, 1);
        int active = 1;
        try {
            send(MotionEvent.ACTION_POINTER_DOWN | second, 2);
            active = 2;
            int steps = Math.max(2, duration / 16);
            long begin = SystemClock.uptimeMillis();
            for (int step = 1; step <= steps; step++) {
                long target = begin + duration * step / steps;
                SystemClock.sleep(Math.max(0, target - SystemClock.uptimeMillis()));
                spread(centerX, start + (end - start) * step / steps);
                send(MotionEvent.ACTION_MOVE, 2);
            }
            send(MotionEvent.ACTION_POINTER_UP | second, 2);
            active = 1;
            send(MotionEvent.ACTION_UP, 1);
            active = 0;
        } finally {
            if (active != 0) send(MotionEvent.ACTION_CANCEL, active);
        }
    }

    public static void main(String[] args) throws Exception {
        Pinch gesture = new Pinch(Float.parseFloat(args[1]));
        gesture.run(Float.parseFloat(args[0]), Float.parseFloat(args[2]),
                Float.parseFloat(args[3]), Integer.parseInt(args[4]));
    }
}
