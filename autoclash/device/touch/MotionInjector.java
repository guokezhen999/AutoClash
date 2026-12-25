import android.os.SystemClock;
import android.view.InputDevice;
import android.view.InputEvent;
import android.view.MotionEvent;
import java.lang.reflect.Method;

/**
 * Wraps Android InputManager reflection and builds realistic PointerCoords metadata envelopes.
 */
final class MotionInjector {
    private static final int INJECT_WAIT_FOR_RESULT = 1;

    private final Object manager;
    private final Method inject;
    private final GestureSampler sampler;

    static final class FingerProfile {
        final float peakPressure;
        final float baseSize;
        final float baseMajor;
        final float baseMinor;
        final float baseOrientation;

        FingerProfile(float peakPressure, float baseSize, float baseMajor,
                      float baseMinor, float baseOrientation) {
            this.peakPressure = peakPressure;
            this.baseSize = baseSize;
            this.baseMajor = baseMajor;
            this.baseMinor = baseMinor;
            this.baseOrientation = baseOrientation;
        }
    }

    MotionInjector(GestureSampler sampler) throws Exception {
        this.sampler = sampler;
        Object foundManager = null;
        Method foundInject = null;
        String[] candidates = new String[] {
            "android.hardware.input.InputManagerGlobal",
            "android.hardware.input.InputManager",
        };
        Exception lastError = null;
        for (String className : candidates) {
            try {
                Class<?> type = Class.forName(className);
                Object instance = type.getMethod("getInstance").invoke(null);
                if (instance != null) {
                    foundManager = instance;
                    foundInject = type.getMethod("injectInputEvent", InputEvent.class, int.class);
                    break;
                }
            } catch (Exception error) {
                lastError = error;
            }
        }
        if (foundManager == null || foundInject == null) {
            throw new IllegalStateException("Unable to access Android InputManager", lastError);
        }
        this.manager = foundManager;
        this.inject = foundInject;
    }

    FingerProfile newFingerProfile() {
        float peakPressure = sampler.gaussClamped(0.58f, 0.12f, 0.30f, 0.88f);
        float baseMajor = sampler.gaussClamped(14.5f, 3.0f, 8.0f, 24.0f);
        float aspect = sampler.gaussClamped(0.82f, 0.08f, 0.64f, 0.98f);
        float baseMinor = baseMajor * aspect;
        float baseSize = sampler.gaussClamped(0.18f, 0.05f, 0.08f, 0.36f);
        float baseOrientation = sampler.gaussClamped(0.12f, 0.28f, -0.70f, 0.70f);
        return new FingerProfile(peakPressure, baseSize, baseMajor, baseMinor, baseOrientation);
    }

    MotionEvent.PointerProperties makeProp(int id) {
        MotionEvent.PointerProperties prop = new MotionEvent.PointerProperties();
        prop.id = id;
        prop.toolType = MotionEvent.TOOL_TYPE_FINGER;
        return prop;
    }

    private float pressureEnvelope(float progress) {
        float p = GestureSampler.clamp(progress, 0.0f, 1.0f);
        float base;
        if (p < 0.16f) {
            base = 0.52f + 0.48f * (p / 0.16f);
        } else if (p > 0.84f) {
            base = 0.45f + 0.55f * ((1.0f - p) / 0.16f);
        } else {
            base = 1.0f;
        }
        float noise = sampler.gaussClamped(0.0f, 0.03f, -0.08f, 0.08f);
        return GestureSampler.clamp(base + noise, 0.25f, 1.10f);
    }

    void applyCoords(MotionEvent.PointerCoords coords, float x, float y,
                     FingerProfile profile, float progress, float orientationDrift) {
        float env = pressureEnvelope(progress);
        float areaScale = 0.75f + 0.25f * env;
        coords.x = x;
        coords.y = y;
        coords.pressure = GestureSampler.clamp(profile.peakPressure * env, 0.12f, 1.0f);
        coords.size = GestureSampler.clamp(profile.baseSize * areaScale, 0.04f, 1.0f);
        coords.touchMajor = Math.max(4.0f, profile.baseMajor * areaScale);
        coords.touchMinor = Math.max(3.0f, profile.baseMinor * areaScale);
        coords.toolMajor = coords.touchMajor;
        coords.toolMinor = coords.touchMinor;
        coords.orientation = profile.baseOrientation + orientationDrift;
    }

    void send(long downTime, int action, int count,
              MotionEvent.PointerProperties[] props,
              MotionEvent.PointerCoords[] coords) throws Exception {
        MotionEvent event = MotionEvent.obtain(
            downTime,
            SystemClock.uptimeMillis(),
            action,
            count,
            props,
            coords,
            0,
            0,
            1.0f,
            1.0f,
            0,
            0,
            InputDevice.SOURCE_TOUCHSCREEN,
            0
        );
        try {
            if (!(Boolean) inject.invoke(manager, event, INJECT_WAIT_FOR_RESULT)) {
                throw new IllegalStateException("Touch rejected: " + action);
            }
        } finally {
            event.recycle();
        }
    }
}
